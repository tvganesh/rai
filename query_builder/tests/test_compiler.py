"""Unit tests for the compiler: SQL shape, rules and error messages. No data needed."""
import pytest
from compiler import SpecError
from conftest import spec


def where_of(sql):
    return sql.split("WHERE", 1)[1] if "WHERE" in sql else ""


# ------------------------------------------------------------ table routing
@pytest.mark.parametrize("show,by,filters,table", [
    (["unemployment_rate"], [], {}, "plfs_india"),
    (["unemployment_rate"], ["education"], {}, "plfs_india_education"),
    (["unemployment_rate"], ["state"], {}, "plfs_state"),
    (["unemployment_rate"], [], {"state": ["Kerala"]}, "plfs_state"),
    (["unemployment_rate"], ["state"], {"education": ["Middle"]}, "plfs_state_education"),
    (["enrolment"], ["management"], {}, "udise_state"),
])
def test_smallest_table_is_chosen(comp, show, by, filters, table):
    out = comp.compile(spec(show=show, by=by, filters=filters))
    assert out["sources"][0]["table"] == table
    assert f"FROM {table}" in out["sql"]


# ------------------------------------------------------------ totals and defaults
def test_unused_categories_use_their_total(comp):
    out = comp.compile(spec(show=["unemployment_rate"], by=["state"]))
    w = where_of(out["sql"])
    for clause in ["state_code <> 0", "sector = 'All'", "sex = 'All'", "social_group = 'All'"]:
        assert clause in w
    assert "Not split, totals used: Area, Sex, Social group." in out["notes"]


def test_defaults_for_year_and_age(comp):
    out = comp.compile(spec(show=["lfpr"]))
    w = where_of(out["sql"])
    assert "year = '2023-24'" in w and "age_group = '15+'" in w
    assert "Year: 2023-24 (latest available)." in out["notes"]
    assert "Age group: 15 and over (default)." in out["notes"]
    assert "Figures are for all of India." not in out["notes"]  # national table has no state column


def test_breakdown_excludes_the_total(comp):
    w = where_of(comp.compile(spec(show=["lfpr"], by=["sex"]))["sql"])
    assert "sex <> 'All'" in w


def test_breakdown_restricted_to_picked_values(comp):
    w = where_of(comp.compile(spec(show=["lfpr"], by=["state"], filters={"state": ["Kerala", "Goa"]}))["sql"])
    assert "state_name IN ('Kerala', 'Goa')" in w
    assert "state_code <> 0" not in w


def test_single_filter_value(comp):
    assert "sex = 'Female'" in comp.compile(spec(show=["lfpr"], filters={"sex": ["Female"]}))["sql"]


def test_several_values_are_combined_from_counts(comp):
    out = comp.compile(spec(show=["unemployment_rate"], filters={"social_group": ["SC", "ST"]}))
    assert "social_group IN ('SC', 'ST')" in out["sql"]
    assert "sum(unemployed) / nullif(sum(labour_force), 0)" in out["sql"]
    assert any("SC + ST combined" in n for n in out["notes"])


def test_picking_every_value_uses_the_total_row(comp):
    w = where_of(comp.compile(spec(show=["lfpr"], filters={"sex": ["Female", "Male"]}))["sql"])
    assert "sex = 'All'" in w and "IN (" not in w


@pytest.mark.parametrize("dim,vals", [("year", ["2017-18", "2023-24"]), ("age_group", ["15+", "15-29"])])
def test_single_value_categories_move_to_breakdown(comp, dim, vals):
    out = comp.compile(spec(show=["lfpr"], filters={dim: vals}))
    assert out["columns"][0]["id"] == dim
    assert f"GROUP BY {comp.dims[dim]['column']}" in out["sql"]
    assert any("added to the breakdown" in n for n in out["notes"])


# ------------------------------------------------------------ conditions, sorting, limits, rounding
def test_condition_becomes_having(comp):
    out = comp.compile(spec(show=["unemployment_rate"], by=["state"],
                            conditions=[{"measure": "unemployment_rate", "op": ">", "value": "10"}]))
    assert "HAVING 100.0 * sum(unemployed) / nullif(sum(labour_force), 0) > 10" in out["sql"]


def test_sort_and_top(comp):
    out = comp.compile(spec(show=["lfpr"], by=["state"], sort={"field": "lfpr", "dir": "desc"}, top=5))
    assert 'ORDER BY "Labour force participation (%)" DESC NULLS LAST' in out["sql"]
    assert out["sql"].rstrip().endswith("LIMIT 5")


def test_years_sort_first_by_default(comp):
    sql = comp.compile(spec(show=["unemployment_rate"], by=["year", "sex"]))["sql"]
    assert "ORDER BY year, list_position(['Female', 'Male'], sex)" in sql


def test_rounding_comes_from_the_model(comp):
    sql = comp.compile(spec(show=["pupil_teacher_ratio", "enrolment"]))["sql"]
    assert "round(sum(enrolment_total) / nullif(sum(teachers_total), 0), 1)" in sql
    assert "round(sum(enrolment_total), 0)" in sql


# ------------------------------------------------------------ labour + school data
def test_cross_source_joins_on_state(comp):
    out = comp.compile(spec(show=["unemployment_rate", "pupil_teacher_ratio"], by=["state"],
                            filters={"age_group": ["15-29"], "year": ["2022-23"]}))
    sql = out["sql"]
    plfs_part, udise_part = sql.split("udise AS (", 1)
    assert "WITH plfs AS (" in plfs_part and "FROM plfs_state" in plfs_part
    assert "year = '2022-23'" in plfs_part and "age_group = '15-29'" in plfs_part
    assert "year = '2024-25'" in udise_part and "age_group" not in udise_part.split(")\nSELECT")[0]
    assert "FULL JOIN udise USING (state_code)" in sql
    assert "JOIN dim_state lk_state USING (state_code)" in sql
    assert any("Year filter skipped" in n for n in out["notes"])
    assert any("no year in common" in n for n in out["notes"])


def test_cross_source_without_breakdown(comp):
    assert "FROM plfs CROSS JOIN udise" in comp.compile(spec(show=["lfpr", "teachers"]))["sql"]


# ------------------------------------------------------------ errors in plain language
@pytest.mark.parametrize("s,message", [
    (spec(by=["state"]), "Drag a number into Show"),
    (spec(show=["enrolment"], by=["sex"]), "Sex isn't available for schools data"),
    (spec(show=["lfpr", "teachers"], by=["education"]), "Education isn't available for schools data"),
    (spec(show=["lfpr", "teachers"], by=["year"]), "can only be compared by State, Area or Region, not Year"),
    (spec(show=["no_such_number"]), "Unknown number"),
    (spec(show=["lfpr"], by=["colour"]), "Unknown category"),
    (spec(show=["lfpr"], filters={"sex": ["X"]}), "Unknown Sex value"),
    (spec(show=["lfpr"], filters={"sex": ["Female' OR 1=1 --"]}), "Unknown Sex value"),
    (spec(show=["lfpr"], by=["state", "sex", "social_group", "age_group"]), "at most 3"),
    (spec(show=["lfpr"], conditions=[{"measure": "ur", "op": ">", "value": 1}]), "isn't in Show"),
    (spec(show=["lfpr"], conditions=[{"measure": "lfpr", "op": "!=", "value": 1}]), "Unknown comparison"),
    (spec(show=["lfpr"], conditions=[{"measure": "lfpr", "op": ">", "value": "ten"}]), "needs a number"),
    (spec(show=["enrolment"], filters={"sex": ["Female"]}), "doesn't apply"),
    (spec(show=["lfpr", "teachers"], filters={"age_group": ["15+", "15-29"]}), "Pick one age group"),
])
def test_errors(comp, s, message):
    with pytest.raises(SpecError, match=message):
        comp.compile(s)


# ------------------------------------------------------------ availability (what the UI greys out)
def test_everything_available_on_an_empty_question(comp):
    a = comp.availability(spec())
    assert all(v is None for v in a["show"].values())
    assert all(v is None for v in a["by"].values())


def test_school_numbers_unavailable_when_split_by_sex(comp):
    a = comp.availability(spec(show=["unemployment_rate"], by=["sex"]))
    assert "Sex isn't available" in a["show"]["enrolment"]
    assert a["show"]["lfpr"] is None


def test_cross_source_availability(comp):
    a = comp.availability(spec(show=["unemployment_rate", "pupil_teacher_ratio"]))
    assert "isn't available for schools data" in a["by"]["education"]
    assert "can only be compared by State, Area or Region" in a["by"]["year"]
    assert a["by"]["state"] is None and a["by"]["sector"] is None
    assert a["for"]["education"] is None  # a filter can apply to the labour side only


def test_breakdown_limit_in_availability(comp):
    a = comp.availability(spec(show=["lfpr"], by=["state", "sex", "social_group"]))
    assert "at most 3" in a["by"]["education"]
    assert a["by"]["state"] is None  # already in 'by'


def test_availability_never_raises(comp):
    for field in list(comp.meas) + list(comp.dims):
        s = spec(show=[field]) if field in comp.meas else spec(by=[field])
        comp.availability(s)


# ------------------------------------------------------------ behaviour is driven by the model
def test_max_by_from_model(make_compiler):
    c = make_compiler(lambda m: m["rules"].update(max_by=1))
    with pytest.raises(SpecError, match="at most 1"):
        c.compile(spec(show=["lfpr"], by=["state", "sex"]))


def test_condition_ops_from_model(make_compiler):
    c = make_compiler(lambda m: m["rules"]["condition_ops"].pop("="))
    with pytest.raises(SpecError, match="Unknown comparison"):
        c.compile(spec(show=["lfpr"], conditions=[{"measure": "lfpr", "op": "=", "value": 5}]))


def test_cross_source_dimensions_from_model(make_compiler):
    c = make_compiler(lambda m: m["rules"]["cross_source"]["dimensions"].pop("sector"))
    with pytest.raises(SpecError, match="only be compared by State or Region, not Area"):
        c.compile(spec(show=["lfpr", "teachers"], by=["sector"]))


# ------------------------------------------------------------ region (a lookup category joined from dim_state)
LOOKUP_JOIN = "JOIN (SELECT state_code, region FROM dim_state) lk_region USING (state_code)"


def test_region_joins_the_state_table_and_sums_states(comp):
    out = comp.compile(spec(show=["unemployment_rate"], by=["region"]))
    sql = out["sql"]
    assert out["sources"][0]["table"] == "plfs_state"
    assert LOOKUP_JOIN in sql
    assert "state_code <> 0" in sql and "state_code = 0" not in sql
    assert "GROUP BY region" in sql
    assert any("added up across its states" in n for n in out["notes"])
    assert "Figures are for all of India." not in out["notes"]


def test_region_filter(comp):
    sql = comp.compile(spec(show=["enrolment"], filters={"region": ["South"]}))["sql"]
    assert "FROM udise_state" in sql and LOOKUP_JOIN in sql
    assert "region = 'South'" in sql and "state_code <> 0" in sql


def test_region_with_state_and_education(comp):
    out = comp.compile(spec(show=["lfpr"], by=["region", "state"], filters={"education": ["Middle"]}))
    assert out["sources"][0]["table"] == "plfs_state_education"
    assert "GROUP BY region, state_name" in out["sql"]


def test_cross_source_by_region(comp):
    sql = comp.compile(spec(show=["unemployment_rate", "pupil_teacher_ratio"], by=["region"]))["sql"]
    plfs_part, udise_part = sql.split("udise AS (", 1)
    assert LOOKUP_JOIN in plfs_part and LOOKUP_JOIN in udise_part
    assert "FROM plfs FULL JOIN udise USING (region)" in sql


def test_region_is_available_for_both_sources(comp):
    a = comp.availability(spec(show=["unemployment_rate", "pupil_teacher_ratio"]))
    assert a["by"]["region"] is None and a["for"]["region"] is None
