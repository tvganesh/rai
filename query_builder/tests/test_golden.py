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
