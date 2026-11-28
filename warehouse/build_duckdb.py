#!/usr/bin/env python3
"""Clean the CSVs in ../processed and load them into one DuckDB file.

Usage (from RAI/):  .venv/bin/python warehouse/build_duckdb.py
Output:             warehouse/rai.duckdb   (rebuilt from scratch every run)
                    warehouse/ref/state_name_map.csv

What "clean" means here:
  * every table and column name is lowercase snake_case
  * one name per measure across files (e.g. 'Casual Worers' / 'Casual Worker' / 'Casual Workers' -> casual_workers)
  * the pandas index column and the constant geo_id / ISO_Alpha3_code / Country columns are dropped
  * national rows get state_code 0 / state_name 'India' (instead of a blank code and 'All' / 'All India')
  * every "total" category value is spelled 'All' (Total, Persons, All Ages, All Management, All Types)
  * state names come from one reference table (dim_state), fixing spelling drift
"""
import csv, os, sys
import duckdb

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "..", "processed")
DB = os.path.join(HERE, "rai.duckdb")
REF = os.path.join(HERE, "ref")

# ---------------------------------------------------------------- state reference
UNION_TERRITORIES = {1, 4, 7, 25, 31, 34, 35, 37}   # status as of 2024 (J&K and Ladakh became UTs in 2019)

# Regions follow India's Zonal Councils (States Reorganisation Act, 1956, as amended). Sikkim is in the
# North Eastern Council; Andaman & Nicobar and Lakshadweep are special invitees of the Southern Council.
REGIONS = {
    "North": [1, 2, 3, 4, 6, 7, 8, 37],          # J&K, HP, Punjab, Chandigarh, Haryana, Delhi, Rajasthan, Ladakh
    "Central": [5, 9, 22, 23],                   # Uttarakhand, UP, Chhattisgarh, MP
    "East": [10, 19, 20, 21],                    # Bihar, West Bengal, Jharkhand, Odisha
    "North East": [11, 12, 13, 14, 15, 16, 17, 18],
    "West": [24, 25, 27, 30],                    # Gujarat, DNH & DD, Maharashtra, Goa
    "South": [28, 29, 31, 32, 33, 34, 35, 36],   # AP, Karnataka, Lakshadweep, Kerala, TN, Puducherry, A&N, Telangana
}
REGION_OF = {code: region for region, codes in REGIONS.items() for code in codes}
CANONICAL_FIX = {"Puducherry": "Puducherry", "Delhi": "Delhi"}
PLFS_SPLIT_25 = {"D&D": "Daman & Diu", "D&N": "Dadra & Nagar Haveli"}  # separate in PLFS, merged UT in UDISE


def title(s):
    t = s.title().replace(" And ", " and ")
    return CANONICAL_FIX.get(t, t)


def read_state_names():
    """Collect (state_code, source name) pairs from the source files."""
    pairs = {"PLFS": set(), "UDISE": set()}
    for fn, src in [("PLFSData_State.csv", "PLFS"), ("PLFSData_State_Education.csv", "PLFS"),
                    ("schoolstatemanagfementtype.csv", "UDISE")]:
        with open(os.path.join(SRC, fn), newline="", encoding="utf-8-sig") as fh:
            for r in csv.DictReader(fh):
                pairs[src].add((int(r["State_Code"]) if r["State_Code"] else 0, r["State"]))
    return pairs


def build_state_tables():
    pairs = read_state_names()
    udise = {code: name for code, name in pairs["UDISE"]}
    dim, name_map = {}, []
    for code, raw in sorted(udise.items()):
        name = "India" if code == 0 else title(raw)
        dim[code] = dict(state_code=code, state_name=name, udise_state_name=raw, plfs_state_names=[],
                         is_union_territory=code in UNION_TERRITORIES, in_udise=True, in_plfs=False)
        name_map.append(("UDISE", raw, code, name))
    for code, raw in sorted(pairs["PLFS"]):
        d = dim[code]  # every PLFS code exists in UDISE (checked: 35 of 36)
        d["in_plfs"] = True
        d["plfs_state_names"].append(raw)
        name = "India" if code == 0 else PLFS_SPLIT_25.get(raw, d["state_name"])
        name_map.append(("PLFS", raw, code, name))
    os.makedirs(REF, exist_ok=True)
    with open(os.path.join(REF, "state_name_map.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["source", "source_state_name", "state_code", "state_name"])
        w.writerows(sorted(name_map, key=lambda r: (r[2], r[0], r[1])))
    return list(dim.values()), name_map


# ---------------------------------------------------------------- column mapping
PLFS_MEASURES = [  # (target, [possible source names])
    ("total_population", ["Total Population"]),
    ("labour_force", ["Labour Force"]),
    ("work_force", ["Work Force"]),
    ("self_employed", ["Self Employed"]),
    ("regular_workers", ["Regular Worker"]),
    ("casual_workers", ["Casual Worers", "Casual Worker", "Casual Workers"]),
    ("unemployed", ["Unemployed"]),
    ("non_workers", ["Non Worker"]),
    ("lfpr", ["Labour Force Participation Rate (LFPR)"]),
    ("wpr", ["Workforce Particpation Rate (WPR)"]),
    ("ur", ["Unemployment Rate (UR)"]),
    ("self_employed_pct", ["Self Employed  (%)"]),
    ("regular_workers_pct", ["Regular Worker (%)"]),
    ("casual_workers_pct", ["Casual Workers  (%)"]),
]
UDISE_LEVELS = [("primary", "Primary School"), ("upper_primary", "Upper primary School"),
                ("secondary", "Secondary School"), ("higher_secondary", "Higher Secondary School")]

LABELS = {  # source total labels -> 'All'; a few tidy-ups
    "sector": "CASE {c} WHEN 'Total' THEN 'All' ELSE {c} END",
    "sex": "CASE {c} WHEN 'Persons' THEN 'All' ELSE {c} END",
    "social_group": "{c}",
    "age_group": "CASE {c} WHEN 'All Ages' THEN 'All' WHEN '15 Plus' THEN '15+' "
                 "ELSE replace({c}, ' to ', '-') END",
    "education_level": "{c}",
    "management": "CASE {c} WHEN 'All Management' THEN 'All' WHEN 'Govt. Aided' THEN 'Government Aided' ELSE {c} END",
    "school_type": "CASE {c} WHEN 'All Types' THEN 'All' ELSE {c} END",
}

PLFS_TABLES = [
    # (table, file, has_state, has_education)
    ("plfs_state_education", "PLFSData_State_Education.csv", True, True),
    ("plfs_state", "PLFSData_State.csv", True, False),
    ("plfs_india_education", "PLFS_Education.csv", False, True),
    ("plfs_india", "EUS_PLFS_Labour_Market_Indicators.csv", False, False),
]
UDISE_TABLES = [
    ("udise_enrolment", "Enrollmentstatemanagfementtype.csv", "enrolment", "Total_Enrollment"),
    ("udise_teachers", "Teachersstatemanagfementtype.csv", "teachers", "Total_Teachers"),
    ("udise_schools", "schoolstatemanagfementtype.csv", "schools", "Total_Schools"),
]


def q(name):
    return '"' + name.replace('"', '""') + '"'


def header(fn):
    with open(os.path.join(SRC, fn), newline="", encoding="utf-8-sig") as fh:
        return next(csv.reader(fh))


def src(fn):
    path = os.path.join(SRC, fn).replace("'", "''")
    return f"read_csv('{path}', all_varchar = true, header = true)"


def num(col, typ="DOUBLE"):
    return f"TRY_CAST(NULLIF(trim({q(col)}), '') AS {typ})"


def lab(kind, col):
    return LABELS[kind].format(c=q(col))


def year_cols():
    return f"{q('Year')} AS year, CAST(left({q('Year')}, 4) AS SMALLINT) AS year_start"


def state_cols(has_state, source):
    if not has_state:
        return "0::SMALLINT AS state_code, 'India' AS state_name"
    return ("COALESCE(TRY_CAST(NULLIF(trim(s.\"State_Code\"), '') AS SMALLINT), 0) AS state_code, "
            f"m.state_name AS state_name")


def state_join(has_state, source):
    if not has_state:
        return ""
    return f" LEFT JOIN state_name_map m ON m.source = '{source}' AND m.source_state_name = s.\"State\""


def load(con):
    dims, name_map = build_state_tables()
    con.execute("""CREATE TABLE dim_state (
        state_code SMALLINT PRIMARY KEY, state_name VARCHAR NOT NULL, plfs_state_names VARCHAR,
        udise_state_name VARCHAR, is_union_territory BOOLEAN, in_plfs BOOLEAN, in_udise BOOLEAN, region VARCHAR,
        state_status VARCHAR)""")
    con.executemany("INSERT INTO dim_state VALUES (?,?,?,?,?,?,?,?,?)",
                    [(d["state_code"], d["state_name"], "; ".join(d["plfs_state_names"]) or None, d["udise_state_name"],
                      d["is_union_territory"], d["in_plfs"], d["in_udise"], REGION_OF.get(d["state_code"]),
                      None if d["state_code"] == 0 else ("Union territory" if d["is_union_territory"] else "State"))
                     for d in dims])
    con.execute("CREATE TABLE state_name_map (source VARCHAR, source_state_name VARCHAR, state_code SMALLINT, state_name VARCHAR)")
    con.executemany("INSERT INTO state_name_map VALUES (?,?,?,?)", name_map)

    for table, fn, has_state, has_edu in PLFS_TABLES:
        h = set(header(fn))
        measures = []
        for target, names in PLFS_MEASURES:
            col = next(n for n in names if n in h)
            measures.append(f"{num(col)} AS {target}")
        cols = [state_cols(has_state, "PLFS"), year_cols(),
                f"{lab('sector', 'sector')} AS sector", f"{lab('sex', 'sex')} AS sex",
                f"{lab('social_group', 'social_group')} AS social_group", f"{lab('age_group', 'Age_Group')} AS age_group"]
        if has_edu:
            cols.append(f"{lab('education_level', 'general_education_level')} AS education_level")
        sql = f"CREATE TABLE {table} AS SELECT {', '.join(cols + measures)} FROM {src(fn)} s{state_join(has_state, 'PLFS')}"
        con.execute(sql)

    for table, fn, prefix, total_col in UDISE_TABLES:
        measures = [f"{num(c, 'BIGINT')} AS {prefix}_{t}" for t, c in UDISE_LEVELS] + [f"{num(total_col, 'BIGINT')} AS {prefix}_total"]
        cols = [state_cols(True, "UDISE"), year_cols(), f"{lab('sector', 'sector')} AS sector",
                f"{lab('management', 'management_label')} AS management", f"{lab('school_type', 'school_type_label')} AS school_type"]
        con.execute(f"CREATE TABLE {table} AS SELECT {', '.join(cols + measures)} FROM {src(fn)} s{state_join(True, 'UDISE')}")


# ---------------------------------------------------------------- views
VIEWS = {
"v_plfs_state_leaf": """
-- PLFS by state with every total row removed (state, sector, sex, social group).
-- Rows can be summed across state / sector / sex / social_group, but never across age_group:
-- the age bands overlap (15+, 15-29, 15-59, 15-64).
SELECT * FROM plfs_state
WHERE state_code <> 0 AND sector <> 'All' AND sex <> 'All' AND social_group <> 'All'""",

"v_plfs_state_education_leaf": """
-- Same as v_plfs_state_leaf for the education table, also excluding education_level = 'All'.
SELECT * FROM plfs_state_education
WHERE state_code <> 0 AND sector <> 'All' AND sex <> 'All' AND social_group <> 'All' AND education_level <> 'All'""",

"v_plfs_state_headline": """
-- One row per state x year x sector x age group: all persons, all social groups.
SELECT state_code, state_name, year, year_start, sector, age_group,
       total_population, labour_force, work_force, unemployed, lfpr, wpr, ur
FROM plfs_state
WHERE sex = 'All' AND social_group = 'All'""",

"v_plfs_by_state_code": """
-- PLFS aggregated to state_code, the key shared with UDISE. Merges Daman & Diu and
-- Dadra & Nagar Haveli (both code 25) and recomputes the rates from the counts.
SELECT p.state_code, d.state_name, year, year_start, sector, sex, social_group, age_group,
       sum(total_population) AS total_population, sum(labour_force) AS labour_force,
       sum(work_force) AS work_force, sum(unemployed) AS unemployed,
       sum(self_employed) AS self_employed, sum(regular_workers) AS regular_workers,
       sum(casual_workers) AS casual_workers, sum(non_workers) AS non_workers,
       round(100 * sum(labour_force) / nullif(sum(total_population), 0), 2) AS lfpr,
       round(100 * sum(work_force) / nullif(sum(total_population), 0), 2) AS wpr,
       round(100 * sum(unemployed) / nullif(sum(labour_force), 0), 2) AS ur
FROM plfs_state p JOIN dim_state d USING (state_code)
GROUP BY ALL""",

"v_udise_state": """
-- The three UDISE tables joined on their shared key, with derived ratios.
SELECT e.state_code, e.state_name, e.year, e.year_start, e.sector, e.management, e.school_type,
       e.* EXCLUDE (state_code, state_name, year, year_start, sector, management, school_type),
       t.* EXCLUDE (state_code, state_name, year, year_start, sector, management, school_type),
       s.* EXCLUDE (state_code, state_name, year, year_start, sector, management, school_type),
       round(e.enrolment_total / nullif(t.teachers_total, 0), 1) AS pupil_teacher_ratio,
       round(e.enrolment_total / nullif(s.schools_total, 0), 1) AS students_per_school
FROM udise_enrolment e
JOIN udise_teachers t USING (state_code, year, sector, management, school_type)
JOIN udise_schools  s USING (state_code, year, sector, management, school_type)""",

"v_udise_state_by_level": """
-- v_udise_state in long form: one row per school level (the school's category, by the highest class
-- it teaches - not the pupils' grade), plus school_level = 'All' for the totals. The levels add up to 'All'.
SELECT state_code, state_name, year, year_start, sector, management, school_type, school_level,
       enrolment, teachers, schools
FROM v_udise_state
CROSS JOIN LATERAL (VALUES
  ('Primary',          enrolment_primary,          teachers_primary,          schools_primary),
  ('Upper Primary',    enrolment_upper_primary,    teachers_upper_primary,    schools_upper_primary),
  ('Secondary',        enrolment_secondary,        teachers_secondary,        schools_secondary),
  ('Higher Secondary', enrolment_higher_secondary, teachers_higher_secondary, schools_higher_secondary),
  ('All',              enrolment_total,            teachers_total,            schools_total)
) AS lv(school_level, enrolment, teachers, schools)""",

"v_udise_state_leaf": """
-- UDISE with every total row removed; safe to sum in any direction.
SELECT * FROM v_udise_state
WHERE state_code <> 0 AND sector <> 'All' AND management <> 'All' AND school_type <> 'All'""",

"v_state_labour_and_schools": """
-- Cross-source example: latest PLFS round (15+, all persons) next to UDISE 2024-25 totals,
-- per state and sector. The two sources cover different years; plfs_year / udise_year say which.
WITH plfs AS (
  SELECT * FROM v_plfs_by_state_code
  WHERE age_group = '15+' AND sex = 'All' AND social_group = 'All'
    AND year_start = (SELECT max(year_start) FROM plfs_state)
), udise AS (
  SELECT * FROM v_udise_state WHERE management = 'All' AND school_type = 'All'
)
SELECT d.state_code, d.state_name, d.is_union_territory, u.sector,
       p.year AS plfs_year, p.total_population, p.lfpr, p.wpr, p.ur,
       u.year AS udise_year, u.enrolment_total, u.teachers_total, u.schools_total,
       u.pupil_teacher_ratio, u.students_per_school
FROM udise u
JOIN dim_state d USING (state_code)
LEFT JOIN plfs p ON p.state_code = u.state_code AND p.sector = u.sector
ORDER BY d.state_code, u.sector""",
}


# ---------------------------------------------------------------- checks
def checks(con):
    results = []

    def check(name, ok, detail=""):
        results.append((ok, name, detail))

    expected_rows = {"plfs_state_education": 460724, "plfs_state": 79832, "plfs_india_education": 13500,
                     "plfs_india": 2250, "udise_enrolment": 2050, "udise_teachers": 2050, "udise_schools": 2050}
    for t, n in expected_rows.items():
        got = con.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
        check(f"{t}: row count matches source", got == n, f"{got:,} rows")

    keys = {
        "plfs_state_education": "state_code, state_name, year, sector, sex, social_group, age_group, education_level",
        "plfs_state": "state_code, state_name, year, sector, sex, social_group, age_group",
        "plfs_india_education": "year, sector, sex, social_group, age_group, education_level",
        "plfs_india": "year, sector, sex, social_group, age_group",
        "udise_enrolment": "state_code, sector, management, school_type",
        "udise_teachers": "state_code, sector, management, school_type",
        "udise_schools": "state_code, sector, management, school_type",
    }
    for t, k in keys.items():
        dup = con.execute(f"SELECT count(*) FROM (SELECT {k} FROM {t} GROUP BY ALL HAVING count(*) > 1)").fetchone()[0]
        check(f"{t}: key is unique", dup == 0, k)
        unmapped = con.execute(f"SELECT count(*) FROM {t} WHERE state_name IS NULL").fetchone()[0]
        check(f"{t}: every row has a state_name", unmapped == 0, f"{unmapped} unmapped")
        orphan = con.execute(f"SELECT count(*) FROM {t} WHERE state_code NOT IN (SELECT state_code FROM dim_state)").fetchone()[0]
        check(f"{t}: every state_code exists in dim_state", orphan == 0)

    missing = con.execute("SELECT string_agg(state_name, ', ') FROM dim_state WHERE state_code <> 0 AND region IS NULL").fetchone()[0]
    check("every state has a region", missing is None, missing or "6 regions")
    missing = con.execute("SELECT string_agg(state_name, ', ') FROM dim_state WHERE state_code <> 0 AND state_status IS NULL").fetchone()[0]
    check("every state is marked State or Union territory", missing is None, missing or "")

    cols = con.execute("""SELECT table_name, column_name FROM information_schema.columns
                          WHERE column_name <> lower(column_name) OR regexp_matches(column_name, '[^a-z0-9_]')""").fetchall()
    check("all column names are lowercase snake_case", not cols, str(cols[:5]))

    # leaf rows of the state table add up to the national total (same lineage)
    bad = con.execute("""
      WITH leaf AS (SELECT year, age_group, sum(total_population) s FROM v_plfs_state_leaf GROUP BY ALL),
           nat AS (SELECT year, age_group, total_population t FROM plfs_state
                   WHERE state_code = 0 AND sector = 'All' AND sex = 'All' AND social_group = 'All')
      SELECT count(*), max(abs(s - t) / t) FROM leaf JOIN nat USING (year, age_group)
      WHERE abs(s - t) / t > 0.005""").fetchone()
    check("PLFS state leaf rows sum to the national total (within 0.5%)", bad[0] == 0, f"{bad[0]} year/age combos off")

    # rates recomputed from counts match the published rates
    worst = con.execute("""SELECT max(abs(100 * labour_force / total_population - lfpr)),
                                  max(abs(100 * unemployed / labour_force - ur))
                           FROM plfs_state WHERE total_population > 0 AND labour_force > 0""").fetchone()
    check("published LFPR and UR equal the counts' ratio (±0.01)", worst[0] < 0.011 and worst[1] < 0.011,
          f"max diff LFPR {worst[0]:.4f}, UR {worst[1]:.4f}")

    bad = con.execute("""SELECT count(*) FROM v_udise_state WHERE
        enrolment_total <> enrolment_primary + enrolment_upper_primary + enrolment_secondary + enrolment_higher_secondary
     OR teachers_total <> teachers_primary + teachers_upper_primary + teachers_secondary + teachers_higher_secondary
     OR schools_total <> schools_primary + schools_upper_primary + schools_secondary + schools_higher_secondary""").fetchone()[0]
    check("UDISE level columns add up to the total (enrolment, teachers, schools)", bad == 0, f"{bad} rows off")
    n, off = con.execute("""SELECT count(*), count(*) FILTER (WHERE s <> t) FROM (
        SELECT sum(enrolment) FILTER (WHERE school_level <> 'All') s, sum(enrolment) FILTER (WHERE school_level = 'All') t
        FROM v_udise_state_by_level GROUP BY state_code, sector, management, school_type)""").fetchone()
    check("UDISE by-level view: 5 rows per key, levels add up to 'All'", n == 2050 and off == 0, f"{n:,} keys, {off} off")
    n = con.execute("SELECT count(*) FROM v_udise_state").fetchone()[0]
    check("UDISE tables join 1:1", n == 2050, f"{n:,} joined rows")
    miss = con.execute("SELECT string_agg(state_name, ', ') FROM v_state_labour_and_schools WHERE lfpr IS NULL AND sector = 'All'").fetchone()[0]
    check("cross-source view built", True, f"states without PLFS data: {miss}")
    return results


def main():
    if os.path.exists(DB):
        os.remove(DB)
    con = duckdb.connect(DB)
    load(con)
    for name, sql in VIEWS.items():
        con.execute(f"CREATE VIEW {name} AS {sql.strip()}")
    results = checks(con)
    for ok, name, detail in results:
        print(f"  [{'ok' if ok else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    con.close()
    failed = [r for r in results if not r[0]]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed -> {DB}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
