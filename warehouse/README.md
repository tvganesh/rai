# RAI DuckDB warehouse

`rai.duckdb` holds the seven CSVs from `../processed`, cleaned, plus a state reference table and views.
Every table and column name is **lowercase snake_case**.

## Rebuild

```sh
cd RAI
python3 -m venv .venv && .venv/bin/pip install duckdb     # once
.venv/bin/python warehouse/build_duckdb.py                # ~3 s; rebuilds rai.duckdb and runs 37 checks
```

The build fails (exit code 1) if any check fails: row counts, unique keys, unmapped states,
naming rules, totals adding up, and the UDISE tables joining 1:1.

## Query it

```python
import duckdb
con = duckdb.connect("warehouse/rai.duckdb", read_only=True)
con.sql("SELECT * FROM v_state_labour_and_schools WHERE sector = 'All' ORDER BY ur DESC").show()
```

Or with the DuckDB CLI: `duckdb warehouse/rai.duckdb`.

To see what is in every column (each text or code column's values with row counts; each number
column's range), run `.venv/bin/python warehouse/show_values.py`, or name tables:
`.venv/bin/python warehouse/show_values.py plfs_india plfs_state`.

## Conventions

| Rule | Detail |
|---|---|
| Names | lowercase snake_case for every table and column |
| National rows | `state_code = 0`, `state_name = 'India'` (was a blank code with `'All'` / `'All India'`) |
| Totals | every total category is `'All'`: sector `Total`, sex `Persons`, age `All Ages`, management `All Management`, school type `All Types` |
| Age groups | `'15+'`, `'15-29'`, `'15-59'`, `'15-64'`, `'All'`. They **overlap**, so never sum across `age_group` |
| Year | `year` keeps the survey label (`'2023-24'`); `year_start` (2023) is for sorting and filtering |
| State names | `state_name` comes from `dim_state`; source spellings are kept in `state_name_map` |
| Dropped | the pandas index column and the constant `geo_id` (356), `ISO_Alpha3_code` (IND), `Country` (India) |

## Tables

| Table | From | Rows | Key |
|---|---|--:|---|
| `dim_state` | built | 37 | `state_code` |
| `state_name_map` | built | 74 | `source`, `source_state_name` |
| `plfs_state_education` | PLFSData_State_Education.csv | 460,724 | state, year, sector, sex, social_group, age_group, education_level |
| `plfs_state` | PLFSData_State.csv | 79,832 | state, year, sector, sex, social_group, age_group |
| `plfs_india_education` | PLFS_Education.csv | 13,500 | year, sector, sex, social_group, age_group, education_level |
| `plfs_india` | EUS_PLFS_Labour_Market_Indicators.csv | 2,250 | year, sector, sex, social_group, age_group |
| `udise_enrolment` | Enrollmentstatemanagfementtype.csv | 2,050 | state_code, sector, management, school_type |
| `udise_teachers` | Teachersstatemanagfementtype.csv | 2,050 | same |
| `udise_schools` | schoolstatemanagfementtype.csv | 2,050 | same |

For PLFS state tables the key uses `state_code` **and** `state_name`, because code 25 covers two PLFS
territories (Daman & Diu, Dadra & Nagar Haveli). UDISE reports them as one merged UT.

### `dim_state`

`state_code`, `state_name`, `plfs_state_names`, `udise_state_name`, `is_union_territory` (2024 status),
`in_plfs`, `in_udise`, `region`, `state_status` (`State` or `Union territory`, from the UT flag; the
question builder's State / UT category). Code 0 is India (no region or status). Ladakh (37) is UDISE only. Code 26 does not exist.

`region` follows India's Zonal Councils: North (J&K, Himachal Pradesh, Punjab, Chandigarh, Haryana, Delhi,
Rajasthan, Ladakh), Central (Uttarakhand, Uttar Pradesh, Chhattisgarh, Madhya Pradesh), East (Bihar,
West Bengal, Jharkhand, Odisha), North East (the eight north-eastern states, including Sikkim), West (Gujarat,
Dadra & Nagar Haveli and Daman & Diu, Maharashtra, Goa) and South (Andhra Pradesh, Karnataka, Kerala,
Tamil Nadu, Telangana, Puducherry, plus Andaman & Nicobar and Lakshadweep, which are special invitees of
the Southern Council). To add up by region, join on `state_code` and sum the counts of rows with `state_code <> 0`.

### Column renames

| New name | Source column(s) |
|---|---|
| `state_code` | `State_Code` (blank → 0) |
| `state_name` | `State`, mapped through `state_name_map` |
| `year`, `year_start` | `Year` |
| `sector`, `sex`, `social_group` | same names |
| `age_group` | `Age_Group` |
| `education_level` | `general_education_level` |
| `management` | `management_label` (`Govt. Aided` → `Government Aided`) |
| `school_type` | `school_type_label` |
| `total_population` | `Total Population` |
| `labour_force` | `Labour Force` |
| `work_force` | `Work Force` |
| `self_employed` | `Self Employed` |
| `regular_workers` | `Regular Worker` |
| `casual_workers` | `Casual Worers` / `Casual Worker` / `Casual Workers` |
| `unemployed` | `Unemployed` |
| `non_workers` | `Non Worker` |
| `lfpr` | `Labour Force Participation Rate (LFPR)`: labour_force / total_population × 100 |
| `wpr` | `Workforce Particpation Rate (WPR)`: work_force / total_population × 100 |
| `ur` | `Unemployment Rate (UR)`: unemployed / labour_force × 100 |
| `self_employed_pct`, `regular_workers_pct`, `casual_workers_pct` | `Self Employed  (%)`, `Regular Worker (%)`, `Casual Workers  (%)` (share of work_force) |
| `enrolment_*`, `teachers_*`, `schools_*` | `Primary School` → `_primary`, `Upper primary School` → `_upper_primary`, `Secondary School` → `_secondary`, `Higher Secondary School` → `_higher_secondary`, `Total_*` → `_total` |

In UDISE the level suffix is the **school category** (a school's highest level), not the grade.
For example, `enrolment_primary` counts students in primary-only schools.

## Views

| View | Use it for |
|---|---|
| `v_plfs_state_leaf` | PLFS by state with all total rows removed (state, sector, sex, social group). Sum within one `age_group` and `year` |
| `v_plfs_state_education_leaf` | Same, also without `education_level = 'All'` |
| `v_plfs_state_headline` | State × year × sector × age group for all persons and all social groups: counts plus LFPR, WPR, UR |
| `v_plfs_by_state_code` | PLFS aggregated to `state_code` (merges code 25), with rates recomputed from counts. Use it to join to UDISE |
| `v_udise_state` | The three UDISE tables joined 1:1, plus `pupil_teacher_ratio` and `students_per_school` |
| `v_udise_state_by_level` | `v_udise_state` in long form: one row per `school_level` (Primary, Upper Primary, Secondary, Higher Secondary, plus `'All'` for the total) with `enrolment`, `teachers`, `schools`. The levels add up to `'All'` (checked) |
| `v_udise_state_leaf` | `v_udise_state` without total rows; safe to sum in any direction |
| `v_state_labour_and_schools` | Cross-source: latest PLFS round (age 15+, all persons) next to UDISE 2024-25 totals per state and sector. Ladakh has no PLFS values |

## Caveats

- PLFS and UDISE cover **different years** (PLFS up to 2023-24, UDISE 2024-25). Cross-source views show both years.
- The two PLFS lineages differ slightly: `plfs_state` vs `plfs_state_education` with `education_level = 'All'`
  differ in 2011-12, 2017-18, 2018-19 and 2019-20 (median 0.08%). Use one lineage per analysis.
- Rate and % columns are blank where the denominator is zero (small cells in the state tables).
- Counts are survey-weighted estimates, so they are not whole numbers in the state files.
