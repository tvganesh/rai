"""Plain-English questions (ask.py) with a stand-in for the Claude API: no network, no API key, no data."""
import json
from types import SimpleNamespace
import pytest
from ask import AskError, Asker, build_schema, build_system_prompt, to_spec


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
        return Asker(model, fixture_values["values"], fixture_values["latest_year"], comp, client=fake), fake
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
