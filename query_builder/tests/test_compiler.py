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
    assert "round(sum(enrolment) / nullif(sum(teachers), 0), 1)" in sql
    assert "round(sum(enrolment), 0)" in sql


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
    (spec(show=["lfpr", "teachers"], by=["year"]), "can only be compared by State, Area, Region or State / UT, not Year"),
    (spec(show=["no_such_number"]), "Unknown number"),
    (spec(show=["lfpr"], by=["colour"]), "Unknown category"),
    (spec(show=["lfpr"], filters={"sex": ["X"]}), "Unknown Sex value"),
    (spec(show=["lfpr"], filters={"sex": ["Female' OR 1=1 --"]}), "Unknown Sex value"),
    (spec(show=["lfpr"], by=["state", "sex", "social_group", "age_group", "sector"]), "at most 4"),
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
    assert "can only be compared by State, Area, Region or State / UT" in a["by"]["year"]
    assert a["by"]["state"] is None and a["by"]["sector"] is None
    assert a["for"]["education"] is None  # a filter can apply to the labour side only


def test_breakdown_limit_in_availability(comp):
    a = comp.availability(spec(show=["lfpr"], by=["state", "sex", "social_group", "sector"]))
    assert "at most 4" in a["by"]["education"]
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
    with pytest.raises(SpecError, match="only be compared by State, Region or State / UT, not Area"):
        c.compile(spec(show=["lfpr", "teachers"], by=["sector"]))


# ------------------------------------------------------------ State / UT (a lookup category, like region)
def test_state_status_groups_states_and_union_territories(comp):
    out = comp.compile(spec(show=["unemployment_rate", "teachers"], by=["state_status"]))
    assert "JOIN (SELECT state_code, state_status FROM dim_state) lk_state_status USING (state_code)" in out["sql"]
    one = comp.compile(spec(show=["lfpr"], by=["state_status"], filters={"state_status": ["Union territory"]}))
    assert "state_status IN ('Union territory')" in one["sql"]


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


# ------------------------------------------------------------ calculations: change between years
CHANGE = {"type": "change", "from": "2017-18", "to": "2023-24"}


def test_change_pivots_two_years_and_subtracts(comp):
    out = comp.compile(spec(show=["lfpr"], by=["state"], calc=CHANGE))
    sql = out["sql"]
    assert "year IN ('2017-18', '2023-24')" in sql
    assert """FILTER (WHERE "Year" = '2017-18')""" in sql and """FILTER (WHERE "Year" = '2023-24')""" in sql
    assert '"Labour force participation (%) 2023-24" - "Labour force participation (%) 2017-18"' in sql
    assert [(c["id"], c.get("role")) for c in out["columns"]] == [
        ("state", None), ("lfpr@from", "from"), ("lfpr@to", "to"), ("lfpr", "change")]
    assert out["columns"][-1]["unit"] == "points"
    assert out["calc"] == CHANGE
    assert out["sources"][0]["year"] == "2017-18 and 2023-24"


def test_change_of_a_count_is_a_percent(comp):
    out = comp.compile(spec(show=["population"], calc=CHANGE))
    assert "100.0 * (" in out["sql"] and "nullif(" in out["sql"]
    col = out["columns"][-1]
    assert col["label"] == "Population: change (%)" and col["unit"] == "%" and col["format"] == "pct"
    assert "Change: 2023-24 compared with 2017-18 (counts in %)." in out["notes"]


def test_change_defaults_and_order_of_years(comp):
    assert comp.compile(spec(show=["lfpr"], calc={"type": "change"}))["calc"] == CHANGE
    swapped = comp.compile(spec(show=["lfpr"], calc={"type": "change", "from": "2023-24", "to": "2017-18"}))
    assert swapped["calc"] == CHANGE
    with pytest.raises(SpecError, match="two different years"):
        comp.compile(spec(show=["lfpr"], calc={"type": "change", "from": "2023-24", "to": "2023-24"}))
    with pytest.raises(SpecError, match="Unknown year"):
        comp.compile(spec(show=["lfpr"], calc={"type": "change", "from": "1990-91"}))


def test_change_rules(comp):
    assert "only one year" in comp.check(spec(show=["enrolment"], calc=CHANGE))
    assert "can't also be in 'by' or 'for'" in comp.check(spec(show=["lfpr"], by=["year"], calc=CHANGE))
    assert "can't also be in 'by' or 'for'" in comp.check(spec(show=["lfpr"], filters={"year": ["2019-20"]}, calc=CHANGE))
    avail = comp.availability(spec(show=["lfpr"], by=["state"], calc=CHANGE))
    assert avail["by"]["year"] and avail["for"]["year"]
    assert avail["show"]["enrolment"]          # school data has one year
    assert avail["show"]["unemployment_rate"] is None


def test_change_warns_about_older_surveys_and_state_boundaries(comp):
    notes = comp.compile(spec(show=["lfpr"], by=["state"], calc={"type": "change", "from": "1999-00"}))["notes"]
    assert any("Employment-Unemployment Survey" in n for n in notes)
    assert any("Telangana" in n for n in notes) and any("Jharkhand" in n for n in notes)
    national = comp.compile(spec(show=["lfpr"], calc={"type": "change", "from": "2011-12"}))["notes"]
    assert any("Employment-Unemployment Survey" in n for n in national)
    assert not any("Telangana" in n for n in national)      # state notes only when states are used
    recent = comp.compile(spec(show=["lfpr"], by=["state"], calc=CHANGE))["notes"]
    assert not any("Employment-Unemployment" in n or "Telangana" in n for n in recent)


def test_conditions_and_sort_use_the_change(comp):
    out = comp.compile(spec(show=["lfpr"], by=["state"], calc=CHANGE, top=5,
                            conditions=[{"measure": "lfpr", "op": "<", "value": 0}],
                            sort={"field": "lfpr", "dir": "asc"}))
    tail = out["sql"].split("FROM calc", 1)[1]
    assert '"Labour force participation: change (points)" < 0' in tail
    assert 'ORDER BY "Labour force participation: change (points)" ASC NULLS LAST' in tail
    assert tail.rstrip().endswith("LIMIT 5")
    assert "HAVING" not in out["sql"]


# ------------------------------------------------------------ calculations: share of total
SHARE = {"type": "share", "across": "management"}


def test_share_is_a_window_over_the_other_categories(comp):
    out = comp.compile(spec(show=["enrolment"], by=["state", "management"], calc=SHARE))
    assert 'sum("Students enrolled") OVER (PARTITION BY "State")' in out["sql"]
    assert [(c["id"], c.get("role")) for c in out["columns"]] == [
        ("state", None), ("management", None), ("enrolment@value", "value"), ("enrolment", "share")]
    assert ("Share: each school management's % of the total for all managements (each number's own total: all "
            "school managements added up), within each state.") in out["notes"]
    assert out["columns"][-1]["label"] == "Students enrolled: % of the total for all managements"
    alone = comp.compile(spec(show=["enrolment"], by=["management"], calc=SHARE))
    assert "OVER ()" in alone["sql"]


def test_share_across_defaults_to_the_first_category_that_adds_up(comp):
    out = comp.compile(spec(show=["population"], by=["age_group", "sex"], calc={"type": "share"}))
    assert out["calc"]["across"] == "sex"     # age bands overlap, so not age group
    assert comp.compile(spec(show=["population"], by=["state", "sex"], calc={"type": "share"}))["calc"]["across"] == "state"


def test_share_rules(comp):
    assert "counts only" in comp.check(spec(show=["lfpr"], by=["state"], calc=SHARE))
    assert "counts only" in comp.check(spec(show=["pupil_teacher_ratio"], by=["state"], calc=SHARE))
    assert "overlap" in comp.check(spec(show=["population"], by=["age_group"], calc={"type": "share"}))
    assert "overlap" in comp.check(spec(show=["population"], by=["age_group", "sex"], calc={"type": "share", "across": "age_group"}))
    assert comp.check(spec(show=["population"], calc={"type": "share"})) is None   # incomplete, not wrong
    with pytest.raises(SpecError, match="needs a category in 'by'"):
        comp.compile(spec(show=["population"], calc={"type": "share"}))
    avail = comp.availability(spec(show=["population"], calc={"type": "share"}))
    assert avail["show"]["lfpr"] and avail["show"]["workers"] is None
    assert avail["by"]["age_group"] and avail["by"]["state"] is None


def test_picked_share_values_choose_rows_not_the_total(comp):
    out = comp.compile(spec(show=["enrolment"], by=["state", "management"], calc=SHARE,
                            filters={"management": ["Private Unaided"]}))
    base = out["sql"].split("calc AS", 1)[0]
    assert "Private Unaided" not in base and "management <> 'All'" in base
    assert """WHERE "School management" IN ('Private Unaided')""" in out["sql"]
    assert any("only the ones picked are shown" in n for n in out["notes"])


def test_share_across_sources(comp):
    out = comp.compile(spec(show=["enrolment", "population"], by=["region"], calc={"type": "share"}))
    assert "FULL JOIN" in out["sql"] and out["sql"].count("OVER ()") == 2


def test_calculation_availability(comp):
    a = comp.availability(spec(show=["enrolment"], by=["management"]))["calc"]
    assert a["change"] and a["share"] is None
    a = comp.availability(spec(show=["unemployment_rate"], by=["year"]))["calc"]
    assert a["change"] and a["share"]
    with pytest.raises(SpecError, match="Unknown calculation"):
        comp.compile(spec(show=["lfpr"], calc={"type": "average"}))
    a = comp.availability(spec(show=["casual_workers"], by=["state"]))["calc"]
    assert "needs two numbers" in a["ratio"]
    assert comp.availability(spec(show=["casual_workers", "lfpr"], by=["state"]))["calc"]["ratio"] is None


# ------------------------------------------------------------ ratio
def test_ratio_divides_the_sums_in_the_same_select(comp):
    out = comp.compile(spec(show=["casual_workers", "regular_workers"], by=["state"], calc={"type": "ratio"}))
    assert 'round(sum(casual_workers) / nullif(sum(regular_workers), 0), 2) AS "Casual workers ÷ Regular wage workers (same state)"' in out["sql"]
    assert "WITH" not in out["sql"] and "FROM plfs_state" in out["sql"]
    assert [(c["id"], c.get("role")) for c in out["columns"]] == [
        ("state", None), ("casual_workers@value", "value"), ("regular_workers", "value"), ("casual_workers", "ratio")]
    assert out["calc"] == {"type": "ratio", "of": "casual_workers", "to": "regular_workers", "as": "ratio"}
    assert any(n.startswith("Ratio: Casual workers ÷ Regular wage workers, both for the same state") for n in out["notes"])
    # the default order is the ratio, highest first
    assert 'ORDER BY "Casual workers ÷ Regular wage workers (same state)" DESC' in out["sql"]


def test_ratio_of_rates_as_a_percent_and_picked_numbers(comp):
    out = comp.compile(spec(show=["population", "lfpr", "wpr"], calc={"type": "ratio", "of": "wpr", "to": "lfpr", "as": "percent"}))
    assert ("round(100.0 * (100.0 * sum(work_force) / nullif(sum(total_population), 0)) / "
            "nullif(100.0 * sum(labour_force) / nullif(sum(total_population), 0), 0), 2) "
            'AS "Worker population ratio as % of Labour force participation"') in out["sql"]
    ratio = out["columns"][-1]
    assert ratio["unit"] == "%" and ratio["format"] == "pct" and ratio["id"] == "wpr"
    assert [c["id"] for c in out["columns"]][:3] == ["population", "lfpr", "wpr@value"]


def test_conditions_and_sort_use_the_ratio(comp):
    out = comp.compile(spec(show=["casual_workers", "regular_workers"], by=["state"], calc={"type": "ratio"},
                            conditions=[{"measure": "casual_workers", "op": ">", "value": 1},
                                        {"measure": "regular_workers", "op": ">=", "value": 100000}],
                            sort={"field": "casual_workers", "dir": "asc"}, top=5))
    assert "HAVING sum(casual_workers) / nullif(sum(regular_workers), 0) > 1\n   AND sum(regular_workers) >= 100000" in out["sql"]
    assert out["sql"].endswith('ORDER BY "Casual workers ÷ Regular wage workers (same state)" ASC NULLS LAST, state_name\nLIMIT 5')


def test_ratio_rules(comp):
    assert "needs two numbers" in comp.check(spec(show=["lfpr"], calc={"type": "ratio"}))
    assert "isn't in Show" in comp.check(spec(show=["lfpr", "wpr"], calc={"type": "ratio", "of": "population"}))
    assert "two different" in comp.check(spec(show=["lfpr", "wpr"], calc={"type": "ratio", "of": "lfpr", "to": "lfpr"}))


def test_ratio_across_sources(comp):
    out = comp.compile(spec(show=["enrolment", "population"], by=["state"], calc={"type": "ratio", "as": "percent"},
                            conditions=[{"measure": "enrolment", "op": ">", "value": 100}]))
    assert 'round(100.0 * enrolment / nullif(population, 0), 2) AS "Students enrolled as % of Population (same state)"' in out["sql"]
    assert "WHERE 100.0 * enrolment / nullif(population, 0) > 100" in out["sql"]


# ------------------------------------------------------------ school level
def test_school_level_uses_the_long_table_only_when_needed(comp):
    assert comp.compile(spec(show=["enrolment"]))["sources"][0]["table"] == "udise_state"
    out = comp.compile(spec(show=["pupil_teacher_ratio"], by=["school_level"]))
    assert out["sources"][0]["table"] == "udise_state_level"
    assert "school_level <> 'All'" in out["sql"] and "sum(enrolment) / nullif(sum(teachers), 0)" in out["sql"]
    filt = comp.compile(spec(show=["teachers"], by=["management"], filters={"school_level": ["Secondary"]}))
    assert "school_level = 'Secondary'" in filt["sql"]


def test_school_level_rules(comp):
    assert "isn't available for labour market data" in comp.check(spec(show=["lfpr"], by=["school_level"]))
    assert comp.compile(spec(show=["enrolment"], by=["school_level"], calc={"type": "share"}))["calc"]["across"] == "school_level"


def test_share_and_ratio_labels_say_what_they_divide_by(comp):
    # "17.39" has to say whose total it is: UP's self-employed as a % of India's self-employed
    out = comp.compile(spec(show=["self_employed", "population"], by=["state"], calc={"type": "share"}))
    assert [c["label"] for c in out["columns"] if c.get("role") == "share"] == [
        "Self-employed people: % of the India total", "Population: % of the India total"]
    assert any(n.startswith("Share: each state's % of the India total (each number's own total: all states")
               for n in out["notes"])
    # a ratio divides two figures of the same row: UP's self-employed by UP's population
    out = comp.compile(spec(show=["self_employed", "population"], by=["state", "sex"],
                            calc={"type": "ratio", "as": "percent"}))
    assert out["columns"][-1]["label"] == "Self-employed people as % of Population (same state and sex)"
    alone = comp.compile(spec(show=["self_employed", "population"], calc={"type": "ratio", "as": "percent"}))
    assert alone["columns"][-1]["label"] == "Self-employed people as % of Population"   # one row: nothing to say


# ------------------------------------------------------------ the How to tab's recipes
def test_how_to_recipes_compile(comp):
    # every "Try it" button in static/index.html carries a question; each one must compile, with a chart type the app has
    import html, json, os, re
    page = open(os.path.join(os.path.dirname(__file__), "..", "static", "index.html"), encoding="utf-8").read()
    buttons = re.findall(r'data-try="([^"]*)" data-display="([^"]*)"', page)
    assert len(buttons) >= 10
    for raw, display in buttons:
        s = json.loads(html.unescape(raw))
        out = comp.compile(s)
        assert out["sql"], s
        assert display in ("auto", "bar", "line", "scatter", "map"), display
