"""The startup check passes on the real model and catches broken ones. Needs the data."""
import copy
import pytest
from model_check import check_model


def test_model_has_no_errors_or_warnings(model, con):
    errors, warnings = check_model(model, con)
    assert errors == []
    assert warnings == []


def _set(path, value):
    def mutate(m):
        node = m
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] = value
    return mutate


def _drop_example_measure(m):
    m["examples"][0]["spec"]["show"] = ["lfpr", "teachers"]
    m["examples"][0]["spec"]["by"] = ["sex"]


@pytest.mark.parametrize("mutate,expected", [
    (_set(["measures", "lfpr", "sql"], "sum(no_such_column)"), "measure lfpr: formula fails"),
    (_set(["measures", "lfpr", "format"], "percent"), "measure lfpr: format 'percent'"),
    (_set(["dimensions", "sex", "column"], "gender"), "column gender (for sex) not found"),
    (_set(["dimensions", "sex", "total"], {"value": "Persons"}), "total value 'Persons' not found"),
    (_set(["dimensions", "age_group", "default"], "16+"), "default '16+' not found"),
    (_set(["dimensions", "education", "order"], ["Not Literate", "PhD"]), "order lists values that aren't in the data"),
    (_set(["dimensions", "sex", "phrases"], {"Female": "women", "Other": "others"}), "phrases lists values"),
    (_set(["rules", "cross_source", "dimensions", "state", "key"], "state_id"), "key state_id not found"),
    (_set(["rules", "condition_ops"], {"!=": "not equal to"}), "unsupported operators"),
    (_drop_example_measure, "fails"),
    (_set(["rules", "calculations", "change", "default_from"], "1990-91"), "default_from '1990-91' is not a year"),
    (_set(["rules", "calculations", "change", "notes"], [{"before": "2014", "text": "x"}]), "note 'before' '2014'"),
    (_set(["rules", "calculations", "share", "label_template"], "Share"), "label_template needs {label}"),
    (_set(["rules", "calculations", "average"], {"label": "Average", "description": "x"}), "unknown calculation 'average'"),
    (_set(["rules", "calculations", "ratio", "label_template"], "{a} per"), "ratio: label_template needs {a} and {b}"),
    (_set(["rules", "calculations", "ratio", "decimals"], 1.5), "ratio: decimals must be a whole number"),
    (_set(["measures", "lfpr", "additive"], True), "measure lfpr: marked additive"),
    (_set(["map", "file"], "geo/missing.json"), "map: file geo/missing.json not found"),
    (_set(["map", "object"], "districts"), "map: object 'districts' not found"),
    (_set(["map", "max_maps"], 1), "map: max_maps must be a whole number"),
    (_set(["map", "no_data_notes"], [{"state_code": 99, "text": "x"}]), "map: no_data_notes[0] has unknown state_code 99"),
    (_set(["map", "no_data_notes"], [{"state_code": 37, "sources": ["nss"], "text": "x"}]), "unknown source 'nss'"),
    (_set(["map", "no_data_notes"], [{"state_code": 37}]), "map: no_data_notes[0] needs a text"),
])
def test_broken_models_are_caught(model, con, mutate, expected):
    m = copy.deepcopy(model)
    mutate(m)
    errors, _ = check_model(m, con)
    assert any(expected in e for e in errors), errors
