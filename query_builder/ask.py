"""Turn a plain-English question into a question spec, using Claude.

Claude never writes SQL. It fills in the same slots as the drag-and-drop (Show, by, filters, conditions,
sort, top, calculation, chart), constrained by a JSON schema built from semantic_model.json, so it can only
pick fields and values that exist. The spec then goes through the same Compiler.check() as everything else;
if the compiler rejects it, Claude gets the reason and one chance to fix it.

What is sent to the Anthropic API: the question typed, plus the field list (names, descriptions, allowed
values) and the example questions from semantic_model.json. No data rows are sent.

Needs the Anthropic SDK (requirements-ai.txt) and credentials: ANTHROPIC_API_KEY, or a profile from
`ant auth login`. Settings: RAI_ASK_MODEL (default claude-opus-5-5), RAI_ASK_EFFORT (default low).
"""
import json, os

from compiler import SpecError

MODEL = os.environ.get("RAI_ASK_MODEL", "claude-opus-5-5")
EFFORT = os.environ.get("RAI_ASK_EFFORT", "low")
MAX_QUESTION = 500
DISPLAYS = ["auto", "bar", "line", "scatter", "map"]
SETUP = ("Claude isn't set up on this server. Set ANTHROPIC_API_KEY (or run `ant auth login`) "
         "and restart the server.")


class AskError(Exception):
    pass


def sdk_status():
    """None if the Anthropic SDK is installed, else how to install it."""
    try:
        import anthropic  # noqa: F401
        return None
    except ImportError:
        return "Install the Anthropic SDK to type questions: .venv/bin/pip install -r requirements-ai.txt"


# ------------------------------------------------------------ what Claude may answer with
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
        "group or year). With a calculation, conditions and sorting apply to the calculated number.",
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
    """Claude's structured answer -> the spec the compiler takes, plus the chart type and note."""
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
    display = out.get("chart") if out.get("chart") in DISPLAYS else "auto"
    return spec, display, (out.get("note") or "").strip()


# ------------------------------------------------------------ the call
class Asker:
    def __init__(self, model, values, latest, compiler, client=None):
        self.compiler = compiler
        self.schema = build_schema(model)
        self.system = build_system_prompt(model, values, latest)   # stable text, so it caches across questions
        self._client = client

    def client(self):
        if self._client is None:
            import anthropic
            self._client = anthropic.Anthropic()
        return self._client

    def problem(self, spec):
        try:
            self.compiler.compile(spec)
            return None
        except SpecError as e:
            return str(e)

    def _call(self, messages):
        req = dict(
            model=MODEL,
            max_tokens=4096,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",           # a declined request is retried server-side on the recommended model
            system=[{"type": "text", "text": self.system, "cache_control": {"type": "ephemeral"}}],
            output_config={"effort": EFFORT, "format": {"type": "json_schema", "schema": self.schema}},
            messages=messages,
        )
        try:
            import anthropic
        except ImportError:   # only a stand-in client (the tests) gets here; the server checks sdk_status() first
            return self.client().beta.messages.create(**req)
        try:
            return self.client().beta.messages.create(**req)
        except anthropic.AuthenticationError:
            raise AskError(SETUP)
        except anthropic.PermissionDeniedError as e:
            raise AskError(f"The API key can't use {MODEL}: {e.message}")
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

    def ask(self, text):
        text = " ".join(str(text or "").split())
        if not text:
            raise AskError("Type a question first.")
        if len(text) > MAX_QUESTION:
            raise AskError(f"Keep the question under {MAX_QUESTION} characters.")
        messages = [{"role": "user", "content": text}]
        for attempt in range(2):
            resp = self._call(messages)
            if resp.stop_reason == "refusal":
                raise AskError("Claude declined to answer that question.")
            if resp.stop_reason == "max_tokens":
                raise AskError("Claude's answer was cut off. Try a shorter question.")
            block = next((b for b in resp.content if b.type == "text"), None)
            if block is None:
                raise AskError("Claude didn't return a question. Try rephrasing.")
            spec, display, note = to_spec(json.loads(block.text))
            if not spec["show"]:
                return dict(spec=None, display="auto", note=note or "That can't be answered with these fields.", problem=None)
            reason = self.problem(spec)
            if reason is None or attempt == 1:
                return dict(spec=spec, display=display, note=note, problem=reason)
            # one repair round: tell Claude what the compiler said
            messages += [{"role": "assistant", "content": resp.content},
                         {"role": "user", "content": f"The query builder can't run that: {reason} "
                                                     "Change the question so it runs, keeping as close as possible to what was asked."}]
