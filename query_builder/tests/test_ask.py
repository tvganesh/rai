"""Plain-English questions (ask.py) with stand-ins for Claude and Ollama: no network, no API key, no data."""
import io, json, urllib.error
from types import SimpleNamespace
import pytest
import ask
from ask import (AskError, Asker, ClaudeBackend, OllamaBackend, build_schema, build_system_prompt, make_backend,
                 provider_status, to_spec)


def answer(**kw):
    base = dict(show=[], by=[], filters=[], conditions=[], sort_by="none", sort_direction="desc", top=0,
                calculation=dict(type="none", from_year="", to_year="", across=""), chart="auto", note="")
    base.update(kw)
    return base


class FakeClaude:
    """Records each request and replies with the next canned answer."""
    def __init__(self, *answers, stop_reason="end_turn"):
        self.answers, self.stop_reason, self.requests = list(answers), stop_reason, []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **req):
        self.requests.append(req)
        text = json.dumps(self.answers.pop(0))
        return SimpleNamespace(stop_reason=self.stop_reason, content=[SimpleNamespace(type="thinking", thinking=""),
                                                                     SimpleNamespace(type="text", text=text)])


@pytest.fixture
def asker(model, fixture_values, comp):
    def build(*answers, **kw):
        fake = FakeClaude(*answers, **kw)
        return Asker(model, fixture_values["values"], fixture_values["latest_year"], comp,
                     backend=ClaudeBackend(client=fake)), fake
    return build


def test_question_becomes_a_spec(asker):
    a, fake = asker(answer(show=["unemployment_rate"], by=["region", "sex"],
                           filters=[{"category": "age_group", "values": ["15-29"]}], chart="map",
                           note="Took 'youth' to mean age 15-29."))
    out = a.ask("youth unemployment by region, women vs men")
    assert out["spec"]["show"] == ["unemployment_rate"] and out["spec"]["by"] == ["region", "sex"]
    assert out["spec"]["filters"] == {"age_group": ["15-29"]}
    assert out["display"] == "map" and out["problem"] is None and "youth" in out["note"]
    req = fake.requests[0]
    assert req["model"] == "claude-opus-5-5"
    assert req["output_config"]["format"]["type"] == "json_schema"
    assert req["fallbacks"] == "default" and req["betas"] == ["server-side-fallback-2026-07-01"]
    assert req["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert req["messages"] == [{"role": "user", "content": "youth unemployment by region, women vs men"}]


def test_a_rejected_spec_gets_one_repair_round(asker):
    a, fake = asker(answer(show=["lfpr"], by=["management"]),          # labour number by a school category
                    answer(show=["lfpr"], by=["state"]))
    out = a.ask("participation by school management")
    assert len(fake.requests) == 2
    retry = fake.requests[1]["messages"]
    assert retry[1]["role"] == "assistant" and retry[2]["role"] == "user"
    assert "can't run that" in retry[2]["content"] and "School management" in retry[2]["content"]
    assert out["spec"]["by"] == ["state"] and out["problem"] is None


def test_still_wrong_after_the_repair_is_returned_with_the_problem(asker):
    bad = answer(show=["lfpr"], filters=[{"category": "sex", "values": ["Nonbinary"]}])
    a, fake = asker(bad, bad)
    out = a.ask("participation of nonbinary people")
    assert len(fake.requests) == 2 and out["spec"] and "Unknown Sex value" in out["problem"]


def test_unanswerable_question(asker):
    a, _ = asker(answer(note="There is no data on wages."))
    out = a.ask("average wages by state")
    assert out["spec"] is None and "wages" in out["note"]


def test_refusal_and_empty_input(asker):
    a, _ = asker(answer(), stop_reason="refusal")
    with pytest.raises(AskError, match="declined"):
        a.ask("something")
    with pytest.raises(AskError, match="Type a question"):
        a.ask("   ")
    with pytest.raises(AskError, match="under 500"):
        a.ask("x" * 501)


def test_calculations_sort_and_conditions_map_across(asker):
    a, _ = asker(answer(show=["lfpr"], by=["state"], filters=[{"category": "sex", "values": ["Female"]}],
                        calculation=dict(type="change", from_year="2017-18", to_year="", across=""),
                        conditions=[{"number": "lfpr", "op": ">", "value": 20}], sort_by="lfpr", top=5))
    s = a.ask("where did women's participation rise by more than 20 points since 2017-18")["spec"]
    assert s["calc"] == {"type": "change", "from": "2017-18"}
    assert s["conditions"] == [{"measure": "lfpr", "op": ">", "value": 20}]
    assert s["sort"] == {"field": "lfpr", "dir": "desc"} and s["top"] == 5


def test_schema_and_prompt_come_from_the_model(model, fixture_values):
    schema = build_schema(model)
    assert set(schema["properties"]["show"]["items"]["enum"]) == set(model["measures"])
    assert set(schema["properties"]["by"]["items"]["enum"]) == set(model["dimensions"])
    assert schema["additionalProperties"] is False and set(schema["required"]) == set(schema["properties"])
    for sub in ("filters", "conditions"):
        assert schema["properties"][sub]["items"]["additionalProperties"] is False
    prompt = build_system_prompt(model, fixture_values["values"], fixture_values["latest_year"])
    assert '"15-29"' in prompt and '"Higher Secondary"' in prompt and "pupil_teacher_ratio" in prompt
    assert "never write SQL" in prompt
    assert prompt == build_system_prompt(model, fixture_values["values"], fixture_values["latest_year"])  # stable for caching


def test_to_spec_merges_repeated_filters():
    spec, display, note = to_spec(answer(show=["lfpr"], filters=[{"category": "sex", "values": ["Female"]},
                                                                 {"category": "sex", "values": ["Female", "Male"]},
                                                                 {"category": "state", "values": []}], chart="pie"))
    assert spec["filters"] == {"sex": ["Female", "Male"]} and display == "auto" and note == ""


def test_share_across_a_filtered_category_puts_it_in_by():
    # "share of private schools in each state": management only as a filter would make the compiler share
    # across State instead, which is a different question
    spec, _, _ = to_spec(answer(show=["enrolment"], by=["state"],
                                filters=[{"category": "management", "values": ["Private Unaided"]}],
                                calculation=dict(type="share", from_year="", to_year="", across="management")))
    assert spec["by"] == ["state", "management"] and spec["calc"] == {"type": "share", "across": "management"}
    assert spec["filters"] == {"management": ["Private Unaided"]}


# ------------------------------------------------------------ Ollama (local models)
class FakeOllama:
    """Stands in for Ollama's /api/chat: records each body and replies with the next canned answer or error."""
    def __init__(self, *replies, done_reason="stop"):
        self.replies, self.done_reason, self.bodies = list(replies), done_reason, []

    def __call__(self, path, body):
        assert path == "/api/chat"
        self.bodies.append(body)
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        content = r if isinstance(r, str) else json.dumps(r)
        return {"message": {"role": "assistant", "content": content}, "done": True, "done_reason": self.done_reason}


@pytest.fixture
def local(model, fixture_values, comp):
    def build(*replies, **kw):
        fake = FakeOllama(*replies, **kw)
        backend = OllamaBackend("gemma4:26b", url="http://ollama.test", post=fake)
        return Asker(model, fixture_values["values"], fixture_values["latest_year"], comp, backend=backend), fake
    return build


def test_ollama_request_is_constrained_to_the_schema(local):
    a, fake = local(answer(show=["unemployment_rate"], by=["region"], chart="map"))
    out = a.ask("unemployment by region")
    assert out["spec"]["by"] == ["region"] and out["display"] == "map" and out["problem"] is None
    body = fake.bodies[0]
    assert body["model"] == "gemma4:26b" and body["stream"] is False and body["think"] is False
    assert body["format"] == a.schema and body["options"]["temperature"] == 0
    assert body["messages"][0] == {"role": "system", "content": a.system}
    assert body["messages"][1] == {"role": "user", "content": "unemployment by region"}
    assert a.name == "Gemma"


def test_ollama_repair_round_sends_its_own_answer_back(local):
    first = answer(show=["lfpr"], by=["management"])
    a, fake = local(first, answer(show=["lfpr"], by=["state"]))
    out = a.ask("participation by school management")
    msgs = fake.bodies[1]["messages"]
    assert msgs[2] == {"role": "assistant", "content": json.dumps(first)}
    assert "can't run that" in msgs[3]["content"] and out["spec"]["by"] == ["state"]


def test_ollama_errors_say_what_to_do(local):
    a, _ = local(urllib.error.URLError(ConnectionRefusedError(61, "Connection refused")))
    with pytest.raises(AskError, match="Can't reach Ollama.*ollama serve"):
        a.ask("unemployment by state")
    missing = urllib.error.HTTPError("http://ollama.test/api/chat", 404, "Not Found", {},
                                     io.BytesIO(b'{"error": "model \'gemma4:26b\' not found"}'))
    a, _ = local(missing)
    with pytest.raises(AskError, match="ollama pull gemma4:26b"):
        a.ask("unemployment by state")
    a, _ = local("this is not json")
    with pytest.raises(AskError, match="isn't a question"):
        a.ask("unemployment by state")
    a, _ = local(answer(show=["lfpr"]), done_reason="length")
    with pytest.raises(AskError, match="Gemma's answer was cut off"):
        a.ask("unemployment by state")


def test_provider_choice(monkeypatch):
    assert provider_status("ollama") is None
    assert "Unknown RAI_ASK_PROVIDER" in provider_status("gpt")
    monkeypatch.delenv("RAI_ASK_MODEL", raising=False)
    b = make_backend("ollama")
    assert isinstance(b, OllamaBackend) and b.model == "gemma4:26b"
    assert make_backend("ollama", "qwen3:14b").name == "Qwen"
    c = make_backend("claude")
    assert isinstance(c, ClaudeBackend) and c.model == "claude-opus-5-5" and c.name == "Claude"
    assert ask.PROVIDER in ("ollama", "claude")


def test_share_of_a_rate_is_left_off(asker):
    # "share of women in the labour force, by state": the number picked is already that share
    a, fake = asker(answer(show=["lfpr"], by=["state"], filters=[{"category": "sex", "values": ["Female"]}],
                           calculation=dict(type="share", from_year="", to_year="", across="state")))
    out = a.ask("share of women who are in the labour force, by state")
    assert len(fake.requests) == 1 and out["problem"] is None and "calc" not in out["spec"]
    assert "already a percentage" in out["note"]


def test_dropped_share_takes_its_category_with_it(asker):
    # the model moved to 'by State' but kept a share across School management: to_spec adds management to
    # 'by' for the share, so when the share is dropped (a rate), management must go too, or the spec breaks
    a, fake = asker(answer(show=["wpr"], by=["state"],
                           calculation=dict(type="share", from_year="", to_year="", across="management")))
    out = a.ask("worker population ratio by school management")
    assert out["problem"] is None and out["spec"]["by"] == ["state"] and "calc" not in out["spec"]


def test_trend_wins_over_a_change_with_year_in_by(asker):
    # "how has the employment rate changed in UP over the years": year in 'by' and a change can't run together;
    # the year-by-year breakdown is the trend asked for, so the change is dropped (not the years)
    up = answer(show=["wpr"], by=["year"], filters=[{"category": "state", "values": ["Uttar Pradesh"]}],
                calculation=dict(type="change", from_year="2017-18", to_year="2023-24", across=""))
    a, fake = asker(up, up)   # the second answer: after "all years are shown, is that right?"
    out = a.ask("how has the employment rate changed in UP over the years")
    assert len(fake.requests) == 2 and out["problem"] is None
    assert out["spec"]["by"] == ["year"] and "calc" not in out["spec"] and "year by year" in out["note"]


def test_ratio_puts_both_numbers_in_show():
    spec, _, _ = to_spec(answer(show=["casual_workers"], by=["state"],
                                calculation=dict(type="ratio", from_year="", to_year="", across="",
                                                 ratio_of="casual_workers", ratio_to="regular_workers",
                                                 ratio_as_percent=False)))
    assert spec["show"] == ["casual_workers", "regular_workers"]
    assert spec["calc"] == {"type": "ratio", "of": "casual_workers", "to": "regular_workers"}
    spec, _, _ = to_spec(answer(show=["wpr", "lfpr"], calculation=dict(type="ratio", ratio_of="wpr", ratio_to="lfpr",
                                                                       ratio_as_percent=True)))
    assert spec["calc"]["as"] == "percent"


def test_year_in_by_without_years_gets_a_second_look(asker):
    # "counts of SC, ST, OBC in rural and urban India in 2011-12, 2017-18, 2023-24": models often put Year in 'by'
    # and forget to filter it, which shows every year. The model is asked to look again and adds the years.
    first = answer(show=["population"], by=["year", "social_group", "sector"],
                   filters=[{"category": "social_group", "values": ["SC", "ST", "OBC"]}])
    fixed = dict(first, filters=first["filters"] + [{"category": "year", "values": ["2011-12", "2017-18", "2023-24"]}])
    a, fake = asker(first, fixed)
    out = a.ask("show me the counts of SC, ST, OBC in rural and urban India in the years 2011-12, 2017-18, 2023-24")
    assert len(fake.requests) == 2
    assert "Year is in 'by' with no Year filter" in fake.requests[1]["messages"][-1]["content"]
    assert out["spec"]["filters"]["year"] == ["2011-12", "2017-18", "2023-24"] and out["problem"] is None


def test_years_already_filtered_need_no_second_look(asker):
    a, fake = asker(answer(show=["lfpr"], by=["year"], filters=[{"category": "year", "values": ["2011-12", "2023-24"]}]))
    a.ask("LFPR in 2011-12 and 2023-24")
    assert len(fake.requests) == 1


def test_tested_questions_list_is_well_formed():
    # static/tested_questions.json feeds the Ask box's "tested question" list; written by tools/eval_ask.py --write
    import os
    path = os.path.join(os.path.dirname(os.path.abspath(ask.__file__)), "static", "tested_questions.json")
    with open(path, encoding="utf-8") as fh:
        t = json.load(fh)
    qs = [q for g in t["groups"] for q in g["questions"]]
    assert t["model"] and qs and all(isinstance(q, str) and q.strip() for q in qs)
    assert len(qs) == len(set(qs)) and all(len(q) <= ask.MAX_QUESTION for q in qs)
    assert "Can't be answered or combined" not in [g["group"] for g in t["groups"]]


def test_dropped_change_takes_its_two_years_with_it(asker):
    # "how has India's LFPR changed since 1999-00": a change 1999-00 -> 2023-24, Year in 'by' and a filter to those two
    # years. The trend wins, and the filter (there only for the change) goes, so every year is shown.
    ans = answer(show=["lfpr"], by=["year"], filters=[{"category": "year", "values": ["1999-00", "2023-24"]}],
                 calculation=dict(type="change", from_year="1999-00", to_year="2023-24", across=""))
    a, fake = asker(ans, ans)
    out = a.ask("how has India's labour force participation changed since 1999-00")
    assert "calc" not in out["spec"] and "year" not in out["spec"]["filters"] and out["spec"]["by"] == ["year"]


def test_rejected_key_is_told_apart_from_a_missing_one(monkeypatch):
    # a 401 with a key set means Anthropic rejected the key (mistyped, revoked), not that Claude isn't set up
    anthropic = pytest.importorskip("anthropic")
    import httpx

    class Rejecting:
        def __init__(self):
            self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

        def create(self, **req):
            resp = httpx.Response(401, request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))
            raise anthropic.AuthenticationError("invalid x-api-key", response=resp, body=None)

    b = ClaudeBackend(client=Rejecting())
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-not-a-real-key")
    with pytest.raises(AskError, match="rejected the API key"):
        b.complete("system", {}, [{"role": "user", "content": "hi"}])
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    with pytest.raises(AskError, match="isn't set up"):
        b.complete("system", {}, [{"role": "user", "content": "hi"}])
