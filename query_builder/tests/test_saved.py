"""Saved questions: stored in a JSON file, validated with the compiler. No data needed."""
import json
import pytest
from saved import SavedError, SavedStore
from conftest import spec


@pytest.fixture
def store(comp, tmp_path):
    return SavedStore(comp, path=str(tmp_path / "saved_questions.json"))


def test_save_list_delete(store, tmp_path):
    assert store.list() == []
    item = store.add("  Women's   participation by state ", spec(show=["lfpr"], by=["state"], filters={"sex": ["Female"]}), "map")
    assert item["title"] == "Women's participation by state" and item["display"] == "map"
    assert item["spec"] == {"show": ["lfpr"], "by": ["state"], "filters": {"sex": ["Female"]}}   # empty parts dropped
    on_disk = json.loads((tmp_path / "saved_questions.json").read_text())
    assert on_disk["version"] == 1 and on_disk["questions"][0]["id"] == item["id"]
    assert [q["title"] for q in store.list()] == ["Women's participation by state"]
    assert store.list()[0]["problem"] is None
    store.delete(item["id"])
    assert store.list() == []
    with pytest.raises(SavedError, match="doesn't exist"):
        store.delete(item["id"])


def test_questions_that_cant_run_are_not_saved(store):
    with pytest.raises(SavedError, match="can't be saved yet"):
        store.add("Broken", spec(show=["lfpr"], by=["management"]))
    with pytest.raises(SavedError, match="can't be saved yet"):
        store.add("Empty", spec())
    with pytest.raises(SavedError, match="Give the question a name"):
        store.add("   ", spec(show=["lfpr"]))
    with pytest.raises(SavedError, match="under 120"):
        store.add("x" * 121, spec(show=["lfpr"]))


def test_names_are_unique_ignoring_case(store):
    store.add("Youth unemployment", spec(show=["unemployment_rate"]))
    with pytest.raises(SavedError, match="already called"):
        store.add("youth UNEMPLOYMENT", spec(show=["lfpr"]))


def test_unknown_display_falls_back_to_auto(store):
    assert store.add("x", spec(show=["lfpr"]), "pie")["display"] == "auto"


def test_saved_question_broken_by_a_model_change_is_flagged(comp, make_compiler, tmp_path):
    path = str(tmp_path / "saved_questions.json")
    SavedStore(comp, path).add("By sex", spec(show=["lfpr"], by=["sex"]))
    later = make_compiler(lambda m: m["dimensions"].pop("sex") and [t["dims"].remove("sex") for t in m["sources"]["plfs"]["tables"]])
    (q,) = SavedStore(later, path).list()
    assert q["problem"] and "sex" in q["problem"].lower()
