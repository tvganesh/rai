"""Turn a plain-English question into a question spec, using a language model.

The model never writes SQL. It fills in the same slots as the drag-and-drop (Show, by, filters, conditions,
sort, top, calculation, chart), constrained by a JSON schema built from semantic_model.json, so it can only
pick fields and values that exist. The spec then goes through the same Compiler.check() as everything else;
if the compiler rejects it, the model gets the reason and one chance to fix it.

Two backends, chosen with RAI_ASK_PROVIDER:
  ollama (default)  a local model served by Ollama (https://ollama.com), e.g. Gemma. Free, works offline,
                    and nothing leaves this machine. Needs Ollama running and the model pulled.
  claude            Claude through the Anthropic API. Needs the Anthropic SDK (requirements-ai.txt) and
                    credentials: ANTHROPIC_API_KEY, or a profile from `ant auth login`. The question and the
                    field list (names, descriptions, allowed values, example questions) are sent; no data rows.

Settings: RAI_ASK_PROVIDER, RAI_ASK_MODEL (default gemma4:26b for ollama, claude-opus-5-5 for claude),
RAI_ASK_EFFORT (claude only, default low), RAI_OLLAMA_URL (default http://127.0.0.1:11434).
"""
import json, os, urllib.error, urllib.request

from compiler import SpecError

PROVIDER = os.environ.get("RAI_ASK_PROVIDER", "ollama").strip().lower()
DEFAULT_MODELS = {"ollama": "gemma4:26b", "claude": "claude-opus-5-5"}
EFFORT = os.environ.get("RAI_ASK_EFFORT", "low")
OLLAMA_URL = os.environ.get("RAI_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
MAX_QUESTION = 500
DISPLAYS = ["auto", "bar", "line", "scatter", "map"]
SETUP = ("Claude isn't set up on this server. Set ANTHROPIC_API_KEY (or run `ant auth login`) "
         "and restart the server.")


class AskError(Exception):
    pass


def provider_status(provider=None):
    """None if this provider can be used, else what to do about it. (Ollama itself is checked per question,
    so starting it after the server is fine.)"""
    provider = provider or PROVIDER
    if provider == "ollama":
        return None
    if provider == "claude":
        try:
            import anthropic  # noqa: F401
            return None
        except ImportError:
            return "Install the Anthropic SDK to type questions: .venv/bin/pip install -r requirements-ai.txt"
    return f"Unknown RAI_ASK_PROVIDER {provider!r}: use ollama or claude."


# ------------------------------------------------------------ what the model may answer with
def build_schema(model):
    meas, dims = list(model["measures"]), list(model["dimensions"])
    obj = lambda props: {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}
    return obj({
        "show": {"type": "array", "items": {"type": "string", "enum": meas},
                 "description": "Numbers to show. Empty if the question can't be answered with these fields."},
        "by": {"type": "array", "items": {"type": "string", "enum": dims},
               "description": "Categories to split the results into rows."},
        "filters": {"type": "array", "items": obj({
            "category": {"type": "string", "enum": dims},
            "values": {"type": "array", "items": {"type": "string"}}})},
        "conditions": {"type": "array", "items": obj({
            "number": {"type": "string", "enum": meas},
            "op": {"type": "string", "enum": list(model["rules"]["condition_ops"])},
            "value": {"type": "number"}})},
        "sort_by": {"type": "string", "enum": ["none"] + meas + dims},
        "sort_direction": {"type": "string", "enum": ["asc", "desc"]},
        "top": {"type": "integer", "description": "Show only the first N rows; 0 for all."},
        "calculation": obj({
            "type": {"type": "string", "enum": ["none"] + list(model["rules"].get("calculations", {}))},
            "from_year": {"type": "string", "description": "change only: the earlier year, or empty for the default"},
            "to_year": {"type": "string", "description": "change only: the later year, or empty for the latest"},
            "across": {"type": "string", "description": "share only: the category the total is shared across, or empty"}}),
        "chart": {"type": "string", "enum": DISPLAYS},
        "note": {"type": "string", "description": "One short sentence on any assumption made, or on why the question "
                                                  "can't be answered. Empty if there is nothing to say."},
    })


def build_system_prompt(model, values, latest):
    r = model["rules"]
    lines = [
        "You turn a question about Indian labour-market and school data into a structured question for a "
        "drag-and-drop query builder. You never write SQL: you only choose from the fields and values listed below.",
        "",
        "## How a question is built",
        "- show: the numbers to measure.",
        f"- by: categories that split the results into rows (at most {r['max_by']}). Use 'by' when the question asks "
        "'for each', 'by', 'compare', 'which', 'where' or 'top'.",
        "- filters: narrow down to category values, e.g. Sex = Female for 'women'. Use the exact value strings listed. "
        "Several values in one filter are combined into one figure, unless the category is also in 'by'.",
        "- conditions: keep only rows where a number in 'show' passes a test, e.g. unemployment rate > 10. Percentages "
        "are in percent (10 means 10%). A condition needs a category in 'by', otherwise there is one row.",
        "- sort_by / sort_direction / top: ordering and 'top N'. 'Highest' or 'most' means desc.",
        "- calculation: 'change' compares two years (labour data only; rates change in points, counts in %); "
        "'share' gives each row as a % of the total across one category in 'by' (counts only, not across age "
        "group or year). For 'share of private schools in each state', put both State and School management in "
        "'by', share across School management, and filter School management to the value asked about. With a "
        "calculation, conditions and sorting apply to the calculated number.",
        "- chart: 'map' when the question is about places (by State or Region); 'line' for trends over years; "
        "otherwise 'auto'.",
        "",
        "## Rules",
        f"- Labour-market numbers and school numbers can be shown together only when 'by' uses "
        f"{', '.join(r['cross_source']['dimensions'])} (or nothing). The two sources have different years.",
        "- Leave out anything the question doesn't mention: the builder fills in defaults (latest year "
        f"{', '.join(f'{k}: {v}' for k, v in latest.items())}; age group 15+; totals for every category not used).",
        "- Year: for 'over time' or 'trend' put year in 'by'; for one year use a filter.",
        "- Only use a category with numbers from a source it lists.",
        "- If the question can't be answered with these fields, return an empty 'show' and say why in 'note'.",
        "- Use 'note' for one short sentence on any assumption you made (e.g. how you read 'youth'). No other commentary.",
        "",
        "## Numbers (id: label [source, unit] - description)",
    ]
    src = {k: v["label"] for k, v in model["sources"].items()}
    for mid, m in model["measures"].items():
        lines.append(f"- {mid}: {m['label']} [{src[m['source']]}, {m['unit']}] - {m['description']}")
    lines += ["", "## Categories (id: label [sources] - description; values: exact string = meaning)"]
    for did, d in model["dimensions"].items():
        vals = []
        for s in d["sources"]:
            for v in values.get(did, {}).get(s, []):
                if v not in vals:
                    vals.append(v)
        labels = d.get("value_labels", {})
        shown = ", ".join(f'"{v}"' + (f" = {labels[v]}" if v in labels and labels[v] != v else "") for v in vals)
        lines.append(f"- {did}: {d['label']} [{', '.join(src[s] for s in d['sources'])}] - {d['description']}")
        lines.append(f"  values: {shown}")
    lines += ["", "## Example questions and the question spec they become"]
    for ex in model.get("examples", []):
        lines.append(f"- {ex['title']}: {json.dumps(ex['spec'], ensure_ascii=False)}")
    return "\n".join(lines)


def to_spec(out):
    """The model's structured answer -> the spec the compiler takes, plus the chart type and note."""
    filters = {}
    for f in out.get("filters", []):
        if f.get("values"):
            filters.setdefault(f["category"], [])
            filters[f["category"]] += [v for v in f["values"] if v not in filters[f["category"]]]
    spec = {
        "show": list(dict.fromkeys(out.get("show", []))),
        "by": list(dict.fromkeys(out.get("by", []))),
        "filters": filters,
        "conditions": [{"measure": c["number"], "op": c["op"], "value": c["value"]} for c in out.get("conditions", [])],
        "sort": None if out.get("sort_by", "none") == "none" else {"field": out["sort_by"], "dir": out.get("sort_direction", "desc")},
        "top": out.get("top") or None,
        "calc": None,
    }
    c = out.get("calculation") or {}
    if c.get("type") == "change":
        spec["calc"] = {"type": "change", **({"from": c["from_year"]} if c.get("from_year") else {}),
                        **({"to": c["to_year"]} if c.get("to_year") else {})}
    elif c.get("type") == "share":
        spec["calc"] = {"type": "share", **({"across": c["across"]} if c.get("across") else {})}
        # "share of private schools in each state": the total is shared across management, so management must
        # be in 'by' (a filter on it then picks the rows shown). Left only as a filter, the compiler would
        # quietly share across another category and answer a different question.
        if c.get("across") and c["across"] not in spec["by"]:
            spec["by"].append(c["across"])
    display = out.get("chart") if out.get("chart") in DISPLAYS else "auto"
    return spec, display, (out.get("note") or "").strip()


# ------------------------------------------------------------ backends
# Each backend sends (system prompt, JSON schema, messages) and returns (text, stop, assistant_turn):
# stop is "ok", "refusal" or "max_tokens"; assistant_turn is what to append to the messages for a repair round.

class ClaudeBackend:
    name = "Claude"

    def __init__(self, model=None, client=None):
        self.model = model or DEFAULT_MODELS["claude"]
        self._client = client

    def client(self):
        if self._client is None:
            import anthropic
            self._client = anthropic.Anthropic()
        return self._client

    def complete(self, system, schema, messages):
        req = dict(
            model=self.model,
            max_tokens=4096,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",           # a declined request is retried server-side on the recommended model
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            output_config={"effort": EFFORT, "format": {"type": "json_schema", "schema": schema}},
            messages=messages,
        )
        resp = self._create(req)
        stop = {"refusal": "refusal", "max_tokens": "max_tokens"}.get(resp.stop_reason, "ok")
        block = next((b for b in resp.content if b.type == "text"), None)
        return (block.text if block else None), stop, resp.content

    def _create(self, req):
        try:
            import anthropic
        except ImportError:   # only a stand-in client (the tests) gets here; the server checks provider_status() first
            return self.client().beta.messages.create(**req)
        try:
            return self.client().beta.messages.create(**req)
        except anthropic.AuthenticationError:
            raise AskError(SETUP)
        except anthropic.PermissionDeniedError as e:
            raise AskError(f"The API key can't use {self.model}: {e.message}")
        except anthropic.RateLimitError:
            raise AskError("Claude is busy (rate limit). Try again in a minute.")
        except anthropic.BadRequestError as e:
            raise AskError(f"Claude API rejected the request: {e.message}")
        except anthropic.APIStatusError as e:
            raise AskError(f"Claude API error ({e.status_code}). Try again.")
        except anthropic.APIConnectionError:
            raise AskError("Can't reach the Claude API. Check the internet connection.")
        except TypeError as e:   # the SDK raises this when it finds no credentials at all
            if "authentication" in str(e).lower() or "api_key" in str(e).lower():
                raise AskError(SETUP)
            raise


class OllamaBackend:
    """A local model through Ollama's /api/chat, with the answer constrained to the JSON schema."""

    def __init__(self, model=None, url=OLLAMA_URL, post=None, timeout=300):
        self.model = model or DEFAULT_MODELS["ollama"]
        self.url = url
        self.timeout = timeout          # the first question also loads the model into memory
        self._post = post or self._http_post
        self.name = self.model.split(":")[0].rstrip("0123456789.").capitalize() or "The local model"

    def _http_post(self, path, body):
        req = urllib.request.Request(self.url + path, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return json.load(r)

    def complete(self, system, schema, messages):
        body = dict(
            model=self.model,
            messages=[{"role": "system", "content": system}] + messages,
            format=schema,
            stream=False,
            think=False,                 # filling in slots doesn't need it, and it is several times faster
            keep_alive="30m",            # stay loaded between questions
            options=dict(temperature=0, num_ctx=8192, num_predict=1024),
        )
        try:
            out = self._post("/api/chat", body)
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = json.load(e).get("error", "")
            except Exception:
                pass
            if e.code == 404 or "not found" in detail:
                raise AskError(f"The model {self.model} isn't installed in Ollama. Run: ollama pull {self.model}")
            raise AskError(f"Ollama error ({e.code}): {detail or e.reason}")
        except (urllib.error.URLError, ConnectionError) as e:
            if "timed out" in str(e):
                raise AskError(f"{self.model} took too long to answer. Try again.")
            raise AskError(f"Can't reach Ollama at {self.url}. Start the Ollama app (or run `ollama serve`).")
        except TimeoutError:
            raise AskError(f"{self.model} took too long to answer. Try again.")
        text = (out.get("message") or {}).get("content") or None
        stop = "max_tokens" if out.get("done_reason") == "length" else "ok"
        return text, stop, text


def make_backend(provider=None, model=None):
    provider = provider or PROVIDER
    model = model or os.environ.get("RAI_ASK_MODEL") or None
    return OllamaBackend(model) if provider == "ollama" else ClaudeBackend(model)


# ------------------------------------------------------------ the question
class Asker:
    def __init__(self, model, values, latest, compiler, backend=None):
        self.compiler = compiler
        self.schema = build_schema(model)
        self.system = build_system_prompt(model, values, latest)   # stable text, so it caches across questions
        self.backend = backend or make_backend()

    @property
    def name(self):
        return self.backend.name

    def problem(self, spec):
        try:
            self.compiler.compile(spec)
            return None
        except SpecError as e:
            return str(e)

    def ask(self, text):
        text = " ".join(str(text or "").split())
        if not text:
            raise AskError("Type a question first.")
        if len(text) > MAX_QUESTION:
            raise AskError(f"Keep the question under {MAX_QUESTION} characters.")
        who = self.backend.name
        messages = [{"role": "user", "content": text}]
        for attempt in range(2):
            raw, stop, turn = self.backend.complete(self.system, self.schema, messages)
            if stop == "refusal":
                raise AskError(f"{who} declined to answer that question.")
            if stop == "max_tokens":
                raise AskError(f"{who}'s answer was cut off. Try a shorter question.")
            if not raw:
                raise AskError(f"{who} didn't return a question. Try rephrasing.")
            try:
                spec, display, note = to_spec(json.loads(raw))
            except (ValueError, KeyError, TypeError, AttributeError):
                raise AskError(f"{who} returned something that isn't a question. Try rephrasing.")
            if not spec["show"]:
                return dict(spec=None, display="auto", note=note or "That can't be answered with these fields.", problem=None)
            reason = self.problem(spec)
            if reason is None or attempt == 1:
                return dict(spec=spec, display=display, note=note, problem=reason)
            # one repair round: tell the model what the compiler said
            messages += [{"role": "assistant", "content": turn},
                         {"role": "user", "content": f"The query builder can't run that: {reason} "
                                                     "Change the question so it runs, keeping as close as possible to what was asked."}]
