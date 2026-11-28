"""Compiled questions give the same answers as the published figures and the hand-written
queries in warehouse/sample_queries.sql. Needs the data.

The compiler recalculates rates from counts; the reference queries read the rates published in the
source files, so agreeing within rounding (0.011) checks the formulas as well as the filters.
"""
import pytest
from conftest import spec

TOL = 0.011


def ref(con, sql):
    return con.execute(sql).fetchall()


# sample query 1
def test_national_unemployment_by_sex_matches_published(run, con):
    rows, _ = run(spec(show=["unemployment_rate"], by=["year", "sex"]))
    got = {(r["year"], r["sex"]): r["unemployment_rate"] for r in rows}
    want = {(y, s): ur for y, s, ur in ref(con, """
        SELECT year, sex, ur FROM plfs_india
        WHERE age_group = '15+' AND sector = 'All' AND social_group = 'All' AND sex <> 'All'""")}
    assert got.keys() == want.keys() and len(got) == 20
    for k in want:
        assert got[k] == pytest.approx(want[k], abs=TOL), k


# sample query 2
def test_female_participation_top_states(run, con):
    rows, _ = run(spec(show=["lfpr"], by=["state"], filters={"sex": ["Female"]},
                       sort={"field": "lfpr", "dir": "desc"}, top=10))
    want = ref(con, """
        SELECT state_name, lfpr FROM plfs_state
        WHERE year = '2023-24' AND age_group = '15+' AND sex = 'Female'
          AND sector = 'All' AND social_group = 'All' AND state_code <> 0
        ORDER BY lfpr DESC LIMIT 10""")
    assert [r["state"] for r in rows] == [s for s, _ in want]
    for r, (_, v) in zip(rows, want):
        assert r["lfpr"] == pytest.approx(v, abs=TOL)
    assert rows[0]["state"] == "Meghalaya" and rows[0]["lfpr"] == pytest.approx(71.77, abs=TOL)


# sample query 3
def test_youth_unemployment_by_education(run, con):
    rows, _ = run(spec(show=["unemployment_rate"], by=["education"], filters={"age_group": ["15-29"]}))
    got = {r["education"]: r["unemployment_rate"] for r in rows}
    want = dict(ref(con, """
        SELECT education_level, ur FROM plfs_india_education
        WHERE year = '2023-24' AND age_group = '15-29' AND sex = 'All' AND sector = 'All'
          AND social_group = 'All' AND education_level <> 'All'"""))
    assert got.keys() == want.keys()
    for k in want:
        assert got[k] == pytest.approx(want[k], abs=TOL), k
    assert got["Graduate and Above"] == pytest.approx(26.96, abs=TOL)


# sample query 6
def test_pupil_teacher_ratio_by_management_and_area(run, con):
    rows, _ = run(spec(show=["pupil_teacher_ratio"], by=["management", "sector"]))
    got = {(r["management"], r["sector"]): r["pupil_teacher_ratio"] for r in rows}
    want = {(m, s): v for m, s, v in ref(con, """
        SELECT management, sector, pupil_teacher_ratio FROM udise_state
        WHERE state_code = 0 AND school_type = 'All' AND management <> 'All' AND sector <> 'All'""")}
    assert got == want
    assert got[("Government Aided", "Urban")] == 35.3


# sample query 7 (labour + school data); snapshot from the hand-written query on the warehouse views
def test_youth_unemployment_vs_school_capacity(run):
    rows, out = run(spec(show=["unemployment_rate", "pupil_teacher_ratio"], by=["state"],
                         filters={"age_group": ["15-29"]}, sort={"field": "unemployment_rate", "dir": "desc"}, top=5))
    expected = [("Lakshadweep", 36.2, 16.4), ("Andaman & Nicobar Islands", 33.59, 11.6), ("Kerala", 29.86, 21.1),
                ("Nagaland", 27.35, 12.5), ("Manipur", 22.93, 16.2)]
    assert [(r["state"], r["unemployment_rate"], r["pupil_teacher_ratio"]) for r in rows] == expected
    assert [s["year"] for s in out["sources"]] == ["2023-24", "2024-25"]


def test_state_missing_from_one_source_is_kept(run):
    rows, _ = run(spec(show=["unemployment_rate", "pupil_teacher_ratio"], by=["state"]))
    ladakh = [r for r in rows if r["state"] == "Ladakh"]
    assert len(ladakh) == 1 and ladakh[0]["unemployment_rate"] is None and ladakh[0]["pupil_teacher_ratio"] is not None


# sample query 8
def test_states_add_up_to_india(run):
    by_state, _ = run(spec(show=["population"], by=["state"]))
    india, _ = run(spec(show=["population"]))
    total = sum(r["population"] for r in by_state)
    assert total == pytest.approx(india[0]["population"], rel=0.005)


def test_combined_groups_rate_lies_between_the_groups(run, con):
    rows, _ = run(spec(show=["unemployment_rate"], filters={"social_group": ["SC", "ST"]}))
    combined = rows[0]["unemployment_rate"]
    sc, st = (v for (v,) in ref(con, """
        SELECT ur FROM plfs_india WHERE year = '2023-24' AND age_group = '15+' AND sector = 'All'
          AND sex = 'All' AND social_group IN ('SC', 'ST') ORDER BY social_group"""))
    assert min(sc, st) - TOL <= combined <= max(sc, st) + TOL


def test_condition_keeps_only_matching_rows(run, con):
    rows, _ = run(spec(show=["unemployment_rate"], by=["state"], filters={"education": ["Graduate and Above"]},
                       conditions=[{"measure": "unemployment_rate", "op": ">", "value": 10}]))
    assert rows and all(r["unemployment_rate"] > 10 for r in rows)
    want = {s for (s,) in ref(con, """
        SELECT state_name FROM plfs_state_education
        WHERE year = '2023-24' AND age_group = '15+' AND sex = 'All' AND sector = 'All'
          AND social_group = 'All' AND education_level = 'Graduate and Above' AND state_code <> 0 AND ur > 10""")}
    assert {r["state"] for r in rows} == want


def test_every_example_returns_rows(model, run):
    for ex in model["examples"]:
        rows, _ = run(ex["spec"])
        assert rows, ex["title"]


# ------------------------------------------------------------ region
def test_regions_add_up_to_india(run):
    by_region, _ = run(spec(show=["population"], by=["region"]))
    india, _ = run(spec(show=["population"]))
    assert len(by_region) == 6
    assert sum(r["population"] for r in by_region) == pytest.approx(india[0]["population"], rel=0.005)


def test_region_rate_matches_a_hand_written_join(run, con):
    rows, _ = run(spec(show=["unemployment_rate"], by=["region"], filters={"age_group": ["15-29"]}))
    got = {r["region"]: r["unemployment_rate"] for r in rows}
    want = dict(ref(con, """
        SELECT d.region, round(100.0 * sum(p.unemployed) / sum(p.labour_force), 2)
        FROM plfs_state p JOIN dim_state d ON d.state_code = p.state_code
        WHERE p.state_code <> 0 AND p.year = '2023-24' AND p.age_group = '15-29' AND p.sector = 'All'
          AND p.sex = 'All' AND p.social_group = 'All'
        GROUP BY d.region"""))
    assert got == want
    assert got["South"] == pytest.approx(16.21, abs=TOL)


def test_region_school_totals_match_their_states(run, con):
    rows, _ = run(spec(show=["enrolment", "teachers"], filters={"region": ["South"]}))
    (enrol, teach), = ref(con, """
        SELECT sum(u.enrolment_total), sum(u.teachers_total) FROM udise_state u JOIN dim_state d USING (state_code)
        WHERE d.region = 'South' AND u.state_code <> 0 AND u.sector = 'All' AND u.management = 'All' AND u.school_type = 'All'""")
    assert rows[0]["enrolment"] == enrol and rows[0]["teachers"] == teach


# ------------------------------------------------------------ calculations
def test_change_matches_the_published_rates(run, con):
    rows, _ = run(spec(show=["unemployment_rate"], by=["sex"], calc={"type": "change", "from": "2017-18", "to": "2023-24"}))
    pub = {(y, s): ur for y, s, ur in ref(con, """
        SELECT year, sex, ur FROM plfs_india WHERE age_group = '15+' AND sector = 'All' AND social_group = 'All'
          AND sex <> 'All' AND year IN ('2017-18', '2023-24')""")}
    assert len(rows) == 2
    for r in rows:
        a, b = pub[("2017-18", r["sex"])], pub[("2023-24", r["sex"])]
        assert r["unemployment_rate@from"] == pytest.approx(a, abs=TOL)
        assert r["unemployment_rate@to"] == pytest.approx(b, abs=TOL)
        assert r["unemployment_rate"] == pytest.approx(b - a, abs=2 * TOL)


def test_change_of_a_count_is_percent_growth(run):
    rows, _ = run(spec(show=["population"], calc={"type": "change", "from": "2017-18", "to": "2023-24"}))
    r = rows[0]
    assert r["population"] == pytest.approx(100 * (r["population@to"] - r["population@from"]) / r["population@from"], abs=0.01)


def test_change_condition_keeps_only_falls(run):
    rows, _ = run(spec(show=["unemployment_rate"], by=["state"], calc={"type": "change", "from": "2020-21", "to": "2023-24"},
                       conditions=[{"measure": "unemployment_rate", "op": "<", "value": 0}]))
    assert rows and all(r["unemployment_rate"] < 0 for r in rows)
    assert all(r["unemployment_rate@to"] < r["unemployment_rate@from"] for r in rows)


def test_shares_add_up_to_100(run):
    rows, _ = run(spec(show=["enrolment"], by=["management"], calc={"type": "share"}))
    assert sum(r["enrolment"] for r in rows) == pytest.approx(100, abs=0.05)
    rows, _ = run(spec(show=["enrolment"], by=["state", "management"], calc={"type": "share", "across": "management"}))
    per_state = {}
    for r in rows:
        per_state[r["state"]] = per_state.get(r["state"], 0) + (r["enrolment"] or 0)
    assert len(per_state) == 36 and all(v == pytest.approx(100, abs=0.05) for v in per_state.values())


def test_picked_share_matches_the_full_breakdown(run):
    full, _ = run(spec(show=["enrolment"], by=["state", "management"], calc={"type": "share", "across": "management"}))
    picked, _ = run(spec(show=["enrolment"], by=["state", "management"], calc={"type": "share", "across": "management"},
                         filters={"management": ["Private Unaided"]}))
    want = {r["state"]: r["enrolment"] for r in full if r["management"] == "Private Unaided"}
    assert {r["state"]: r["enrolment"] for r in picked} == want


def test_state_shares_of_india_match_the_counts(run):
    rows, _ = run(spec(show=["population"], by=["state"], calc={"type": "share"}))
    total = sum(r["population@value"] for r in rows)
    for r in rows:
        assert r["population"] == pytest.approx(100 * r["population@value"] / total, abs=0.01)


# ------------------------------------------------------------ map
def test_map_lookup_covers_every_state_and_spelling(model, con):
    from compiler import map_lookup
    states = map_lookup(con, model)
    names = {n for s in states for n in s["names"]}
    assert len(states) == 36
    for (name,) in ref(con, "SELECT DISTINCT state_name FROM plfs_state WHERE state_code <> 0 "
                            "UNION SELECT DISTINCT state_name FROM udise_state WHERE state_code <> 0"):
        assert name in names, name
    assert {"Daman & Diu", "Dadra & Nagar Haveli"} <= set(next(s for s in states if s["code"] == 25)["names"])


# ------------------------------------------------------------ school level
def test_school_levels_add_up_to_the_totals(run, con):
    rows, _ = run(spec(show=["enrolment", "teachers", "schools"], by=["school_level"]))
    (e, t, s), = ref(con, """SELECT enrolment_total, teachers_total, schools_total FROM udise_state
                             WHERE state_code = 0 AND sector = 'All' AND management = 'All' AND school_type = 'All'""")
    assert len(rows) == 4
    assert (sum(r["enrolment"] for r in rows), sum(r["teachers"] for r in rows), sum(r["schools"] for r in rows)) == (e, t, s)


def test_school_level_matches_the_level_columns(run, con):
    rows, _ = run(spec(show=["enrolment", "pupil_teacher_ratio"], by=["state"], filters={"school_level": ["Secondary"]}))
    want = dict(ref(con, """SELECT state_name, enrolment_secondary FROM udise_state
                            WHERE state_code <> 0 AND sector = 'All' AND management = 'All' AND school_type = 'All'"""))
    assert {r["state"]: r["enrolment"] for r in rows} == want


GROUPS = ["non_workers", "self_employed", "regular_workers", "casual_workers", "unemployed"]


def test_groups_as_percent_of_population_add_up_to_100(run, con):
    # non-workers + self-employed + regular + casual + unemployed = the whole population, in every state:
    # each built as Calculate -> Ratio (group / Population, as a %), the way a user drags it
    shares = {}
    for g in GROUPS:
        rows, out = run(spec(show=[g, "population"], by=["state"], filters={"year": ["2023-24"]},
                             calc={"type": "ratio", "of": g, "to": "population", "as": "percent"}))
        shares[g] = {r["state"]: r[g] for r in rows}
    states = shares[GROUPS[0]]
    assert len(states) >= 30
    for st in states:
        assert sum(shares[g][st] for g in GROUPS) == pytest.approx(100, abs=0.05), st   # each rounded to 2 decimals
    rows, _ = run(spec(show=["non_workers", "population", "lfpr"], filters={"year": ["2023-24"]},
                       calc={"type": "ratio", "of": "non_workers", "to": "population", "as": "percent"}))
    raw = con.execute("""select 100 * non_workers / total_population from plfs_india where year = '2023-24'
                         and age_group = '15+' and sex = 'All' and sector = 'All' and social_group = 'All'""").fetchone()
    assert rows[0]["non_workers"] == pytest.approx(raw[0], abs=0.01)
    assert rows[0]["non_workers"] == pytest.approx(100 - rows[0]["lfpr"], abs=0.02)   # outside the labour force


def test_ratio_matches_the_counts(run, con):
    rows, out = run(spec(show=["casual_workers", "regular_workers"], by=["state"], filters={"year": ["2023-24"]},
                         calc={"type": "ratio"}))
    raw = dict(con.execute("""select state_name, casual_workers / regular_workers from plfs_state
                              where year = '2023-24' and age_group = '15+' and sex = 'All' and sector = 'All'
                              and social_group = 'All' and state_code <> 0""").fetchall())
    assert len(rows) == len(raw) >= 30
    for r in rows:
        assert r["casual_workers"] == pytest.approx(raw[r["state"]], abs=0.005), r["state"]
    assert rows[0]["state"] == "Bihar"   # the highest ratio comes first


def test_four_categories_match_the_source_rows(run, con):
    # "SC, ST and OBC men and women, rural and urban, among casual, regular and self-employed workers, in
    # three years": one row per year x group x sex x area, each equal to that row of plfs_india
    years, groups = ["2011-12", "2017-18", "2023-24"], ["SC", "ST", "OBC"]
    rows, out = run(spec(show=["casual_workers", "regular_workers", "self_employed"],
                         by=["year", "social_group", "sex", "sector"],
                         filters={"year": years, "social_group": groups}))
    raw = {r[:4]: r[4:] for r in con.execute("""
        select year, social_group, sex, sector, casual_workers, regular_workers, self_employed from plfs_india
        where age_group = '15+' and sex <> 'All' and sector <> 'All'
        and social_group in ('SC', 'ST', 'OBC') and year in ('2011-12', '2017-18', '2023-24')""").fetchall()}
    assert len(rows) == len(raw) == 3 * 3 * 2 * 2
    for r in rows:
        want = raw[(r["year"], r["social_group"], r["sex"], r["sector"])]
        assert [r["casual_workers"], r["regular_workers"], r["self_employed"]] == pytest.approx(want, abs=0.5)


def test_states_and_union_territories_add_up_to_the_states(run, con):
    rows, out = run(spec(show=["population", "teachers"], by=["state_status"]))
    got = {r["state_status"]: r for r in rows}
    assert set(got) == {"State", "Union territory"}
    plfs = dict(con.execute("""select d.state_status, sum(p.total_population) from plfs_state p join dim_state d using (state_code)
                               where p.year = (select max(year) from plfs_state) and p.age_group = '15+' and p.sex = 'All'
                               and p.sector = 'All' and p.social_group = 'All' and p.state_code <> 0 group by 1""").fetchall())
    for k, v in plfs.items():
        assert got[k]["population"] == pytest.approx(v, abs=1), k   # counts are rounded to whole people
    assert got["Union territory"]["population"] < got["State"]["population"]
