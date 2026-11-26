#!/usr/bin/env python3
"""Build the RAI data catalog page (index.html) from profile.json.

Usage:
    python3 profile_csvs.py ../processed profile.json   # step 1: profile the CSVs
    python3 build_viewer.py profile.json index.html     # step 2: render the viewer

The relationship and data-quality notes in NOTES below were found by
checking the data (see README.md); update them if the CSVs change.
"""
import json, sys, os, datetime

SOURCES = {
    "PLFS": "Periodic Labour Force Survey (MoSPI) – labour-market indicators, 1999-00 to 2023-24",
    "UDISE": "UDISE+ school census (Ministry of Education) – schools, teachers and enrolment, 2024-25",
}

FILES = {
    "PLFSData_State_Education.csv": dict(
        source="PLFS", short="State × Education", scope="State · education level",
        desc="The most detailed labour table: worker counts and LFPR / WPR / UR by state, survey round, age group, rural/urban, sex, social group and education level."),
    "PLFSData_State.csv": dict(
        source="PLFS", short="State", scope="State",
        desc="Same indicators by state, without the education split. Close to the 'All' education slice of the State × Education table."),
    "PLFS_Education.csv": dict(
        source="PLFS", short="India × Education", scope="National · education level",
        desc="National (all-India) indicators by education level. Exactly the State = 'All' rows of the State × Education table."),
    "EUS_PLFS_Labour_Market_Indicators.csv": dict(
        source="PLFS", short="India", scope="National",
        desc="National indicators only (EUS + PLFS rounds), counts rounded to whole persons. Exactly the State = 'All' rows of the State table."),
    "Enrollmentstatemanagfementtype.csv": dict(
        source="UDISE", short="Enrolment", scope="State · management · school type",
        desc="Students enrolled by state, rural/urban, school management and school type (boys/girls/co-ed), split by school level."),
    "Teachersstatemanagfementtype.csv": dict(
        source="UDISE", short="Teachers", scope="State · management · school type",
        desc="Teacher counts at the same grain as Enrolment, split by school level."),
    "schoolstatemanagfementtype.csv": dict(
        source="UDISE", short="Schools", scope="State · management · school type",
        desc="School counts at the same grain as Enrolment, split by school level."),
}

# Verified relationships between files (checked row-by-row on Total Population / key sets)
RELATIONS = [
    dict(a="PLFSData_State_Education.csv", b="PLFS_Education.csv", kind="slice", exact=True,
         label="State = 'All'", note="13,500 of 13,500 rows identical"),
    dict(a="PLFSData_State.csv", b="EUS_PLFS_Labour_Market_Indicators.csv", kind="slice", exact=True,
         label="State = 'All'", note="2,250 of 2,250 rows identical (EUS rounded)"),
    dict(a="PLFSData_State_Education.csv", b="PLFSData_State.csv", kind="slice", exact=False,
         label="education = 'All'", note="Same 79,832 keys; 3,513 rows differ slightly (median 0.08%, max 8.8%) in 2011-12, 2017-18, 2018-19, 2019-20"),
    dict(a="PLFS_Education.csv", b="EUS_PLFS_Labour_Market_Indicators.csv", kind="slice", exact=False,
         label="education = 'All'", note="Same 2,250 keys; 553 rows differ slightly in the same four rounds"),
    dict(a="Enrollmentstatemanagfementtype.csv", b="Teachersstatemanagfementtype.csv", kind="one2one", exact=True,
         label="1 : 1", note="Identical 2,050 keys (State_Code, sector, management, school type)"),
    dict(a="Teachersstatemanagfementtype.csv", b="schoolstatemanagfementtype.csv", kind="one2one", exact=True,
         label="1 : 1", note="Identical 2,050 keys"),
]

ISSUES = [
    dict(sev="high", title="State names never match across sources",
         body="PLFS writes 'Tamilnadu', 'Pondicherry', 'Andaman & N. Island'; UDISE writes 'TAMIL NADU', 'PUDUCHERRY', 'ANDAMAN & NICOBAR ISLANDS'. 0 of 37 names are shared. Join on State_Code instead; it lines up for 35 codes."),
    dict(sev="high", title="Rows are pre-aggregated: 'All' totals sit beside their parts",
         body="Every dimension has a total value (State 'All' / 'All India', sex 'Persons', sector 'Total', social_group 'All', management 'All Management', school type 'All Types'). Summing a column without filtering these out double-counts."),
    dict(sev="high", title="Years do not overlap between PLFS and UDISE",
         body="PLFS covers 10 rounds from 1999-00 to 2023-24; UDISE has only 2024-25. A PLFS–UDISE join on Year returns nothing, so cross-source analysis has to pair different years on purpose."),
    dict(sev="med", title="State_Code edge cases",
         body="Code 25 maps to two PLFS states (D&D and D&N) but one merged UDISE UT. Code 37 (Ladakh) exists only in UDISE. Code 26 is absent everywhere. National rows have a blank State_Code (2,250 / 13,500 / 72 rows per file)."),
    dict(sev="med", title="The two PLFS lineages disagree slightly",
         body="State and State × Education tables (and their national slices) differ in 4 rounds by a median of 0.08%. Pick one lineage per analysis and say which."),
    dict(sev="med", title="Same measure, three different column names",
         body="'Casual Worers' (typo, India file), 'Casual Worker' (state files), 'Casual Workers' (India × Education). The % columns contain double spaces, e.g. 'Self Employed  (%)'."),
    dict(sev="low", title="Spelling drift inside PLFS",
         body="Maharashtra appears as 'Maharahstra' in the State table and 'Maharastra' in State × Education. Filenames spell 'managfement'."),
    dict(sev="low", title="Leftover pandas index and constant columns",
         body="The two state-level PLFS files start with an unnamed 0..n index column. geo_id (356), ISO_Alpha3_code (IND) and Country (India) are constant in every file."),
    dict(sev="low", title="Blank percentage cells",
         body="Unemployment Rate and the worker-share % columns are empty in 903–17,052 rows of the state files, mostly small cells where the labour force is zero."),
]

CONSTANT = {"geo_id", "ISO_Alpha3_code", "Country"}


def slim(p):
    cols = []
    for c in p["columns"]:
        d = {k: c.get(k) for k in ("name", "dtype", "role", "nulls", "null_pct", "distinct", "distinct_capped", "min", "max", "mean")}
        if c.get("top"):
            d["top"] = c["top"][:10]
        if c["role"] == "dimension" and c.get("values") is not None:
            d["n_values"] = len(c["values"])
        cols.append(d)
    years = next((c.get("values") for c in p["columns"] if c["name"] == "Year"), None) or []
    grain = [c for c in p["grain"]["key"] if c not in CONSTANT]
    meta = FILES.get(p["file"], dict(source="Other", short=p["file"], scope="", desc=""))
    return dict(file=p["file"], bytes=p["bytes"], rows=p["rows"], n_cols=p["n_cols"],
                grain=grain, grain_unique=p["grain"]["duplicate_rows"] == 0,
                years=years, columns=cols, **meta)


def shared_matrix(profile):
    out = []
    for s in profile["shared"]:
        pairs = s["pairs"]
        if all(pr["common"] == pr["a_n"] == pr["b_n"] for pr in pairs):
            status = "match"
        elif all(pr["common"] == 0 for pr in pairs if FILES.get(pr["a"], {}).get("source") != FILES.get(pr["b"], {}).get("source")) \
                and any(FILES.get(pr["a"], {}).get("source") != FILES.get(pr["b"], {}).get("source") for pr in pairs):
            status = "split"   # matches within a source, never across
        else:
            status = "partial"
        out.append(dict(column=s["column"], files=s["files"], status=status))
    return out


NOTES_BY_COL = {
    "geo_id": "Constant 356 everywhere; no information",
    "ISO_Alpha3_code": "Constant 'IND' everywhere",
    "Country": "Constant 'India' everywhere",
    "State": "Names differ between PLFS and UDISE (0 of 37 shared); 'Maharashtra' spelt two ways inside PLFS",
    "State_Code": "Best cross-source key: 35 codes shared; Ladakh (37) only in UDISE",
    "Year": "PLFS 1999-00 → 2023-24; UDISE 2024-25 only. No overlap across sources",
    "sector": "Rural / Urban / Total in all 7 files; safe to join",
    "Age_Group": "Same 5 groups in every PLFS file",
    "sex": "Female / Male / Persons in every PLFS file",
    "social_group": "All / General / OBC / SC / ST in every PLFS file",
    "general_education_level": "Same 6 levels in both education files",
    "management_label": "Same 6 management types in all UDISE files",
    "school_type_label": "All Types / Boys / Girls / Co-Ed in all UDISE files",
}


def main(src, out):
    profile = json.load(open(src))
    files = [slim(p) for p in profile["files"]]
    order = list(FILES)
    files.sort(key=lambda f: order.index(f["file"]) if f["file"] in order else 99)
    data = dict(
        generated=datetime.date.today().isoformat(),
        folder="RAI/processed",
        sources=SOURCES, files=files, relations=RELATIONS, issues=ISSUES,
        shared=[dict(**m, note=NOTES_BY_COL.get(m["column"], "")) for m in shared_matrix(profile)],
    )
    here = os.path.dirname(os.path.abspath(__file__))
    tpl = open(os.path.join(here, "template.html"), encoding="utf-8").read()
    html = tpl.replace("/*__DATA__*/null", json.dumps(data, separators=(",", ":")))
    open(out, "w", encoding="utf-8").write(html)
    print(f"wrote {out} ({len(html)//1024} KB)", file=sys.stderr)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
