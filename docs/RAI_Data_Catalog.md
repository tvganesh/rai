# RAI Data Catalog

High-level view of every CSV in `RAI/processed/`: what each file holds, its columns and types, how big it is, and how the tables connect. Profiled 2026-11-26.

**7 CSV files · 562,456 rows · 103.6 MB · 138 columns · 2 sources**

| Source | Description |
|---|---|
| **PLFS** | Periodic Labour Force Survey (MoSPI) – labour-market indicators, 1999-00 to 2023-24 |
| **UDISE** | UDISE+ school census (Ministry of Education) – schools, teachers and enrolment, 2024-25 |

## Contents

1. [Files](#files)
2. [Entity–relationship diagram](#entityrelationship-diagram)
3. [Relationships](#relationships)
4. [Shared keys](#shared-keys)
5. [Data quality notes](#data-quality-notes)
6. [Plan](#plan)
7. [Column profiles](#column-profiles)

## Files

Every file is a pre-aggregated table of counts, not individual records.

| Table | File | Source | Grain (one row per…) | Rows | Cols | Size | Years |
|---|---|---|---|--:|--:|--:|---|
| **State × Education** | `PLFSData_State_Education.csv` | PLFS | State · education level | 460,724 | 26 | 85.3 MB | 1999-00 → 2023-24 (10 rounds) |
| **State** | `PLFSData_State.csv` | PLFS | State | 79,832 | 25 | 14.2 MB | 1999-00 → 2023-24 (10 rounds) |
| **India × Education** | `PLFS_Education.csv` | PLFS | National · education level | 13,500 | 23 | 3.3 MB | 1999-00 → 2023-24 (10 rounds) |
| **India** | `EUS_PLFS_Labour_Market_Indicators.csv` | PLFS | National | 2,250 | 22 | 335 KB | 1999-00 → 2023-24 (10 rounds) |
| **Enrolment** | `Enrollmentstatemanagfementtype.csv` | UDISE | State · management · school type | 2,050 | 14 | 181 KB | 2024-25 |
| **Teachers** | `Teachersstatemanagfementtype.csv` | UDISE | State · management · school type | 2,050 | 14 | 170 KB | 2024-25 |
| **Schools** | `schoolstatemanagfementtype.csv` | UDISE | State · management · school type | 2,050 | 14 | 162 KB | 2024-25 |

## Entity–relationship diagram

No table has a single ID column; each is keyed by a combination of dimensions (PK below marks the composite key). The PLFS tables are slices of one another, the three UDISE tables share an identical key, and the two sources meet only through `State_Code`, so a small State bridge table is proposed.

```mermaid
erDiagram
    STATE_BRIDGE {
        int State_Code PK
        string plfs_state_name
        string udise_state_name
    }
    PLFS_STATE_EDUCATION {
        string State PK
        int State_Code PK, FK
        string Age_Group PK
        string Year PK
        string sector PK
        string sex PK
        string social_group PK
        string general_education_level PK
        float measures "14 measure columns, 460,724 rows"
    }
    PLFS_STATE {
        string State PK
        int State_Code PK, FK
        string Age_Group PK
        string Year PK
        string sector PK
        string sex PK
        string social_group PK
        float measures "14 measure columns, 79,832 rows"
    }
    PLFS_INDIA_EDUCATION {
        string Age_Group PK
        string Year PK
        string sector PK
        string sex PK
        string social_group PK
        string general_education_level PK
        float measures "14 measure columns, 13,500 rows"
    }
    PLFS_INDIA {
        string Age_Group PK
        string Year PK
        string sector PK
        string sex PK
        string social_group PK
        float measures "14 measure columns, 2,250 rows"
    }
    UDISE_ENROLMENT {
        string State PK
        int State_Code PK, FK
        string Year PK
        string sector PK
        string management_label PK
        string school_type_label PK
        float measures "5 measure columns, 2,050 rows"
    }
    UDISE_TEACHERS {
        string State PK
        int State_Code PK, FK
        string Year PK
        string sector PK
        string management_label PK
        string school_type_label PK
        float measures "5 measure columns, 2,050 rows"
    }
    UDISE_SCHOOLS {
        string State PK
        int State_Code PK, FK
        string Year PK
        string sector PK
        string management_label PK
        string school_type_label PK
        float measures "5 measure columns, 2,050 rows"
    }
    PLFS_STATE_EDUCATION ||--o| PLFS_INDIA_EDUCATION : "slice State = 'All'"
    PLFS_STATE ||--o| PLFS_INDIA : "slice State = 'All'"
    PLFS_STATE_EDUCATION ||--o| PLFS_STATE : "slice education = 'All' (approx)"
    PLFS_INDIA_EDUCATION ||--o| PLFS_INDIA : "slice education = 'All' (approx)"
    UDISE_ENROLMENT ||--|| UDISE_TEACHERS : "same key"
    UDISE_TEACHERS ||--|| UDISE_SCHOOLS : "same key"
    STATE_BRIDGE ||--o{ PLFS_STATE_EDUCATION : "State_Code"
    STATE_BRIDGE ||--o{ PLFS_STATE : "State_Code"
    STATE_BRIDGE ||--o{ UDISE_ENROLMENT : "State_Code"
    STATE_BRIDGE ||--o{ UDISE_TEACHERS : "State_Code"
    STATE_BRIDGE ||--o{ UDISE_SCHOOLS : "State_Code"
```

Reading the diagram: `||--o|` means the child is the parent filtered to a total (`State = 'All'` or `education = 'All'`); `||--||` means identical keys; `||--o{` is many-to-one on `State_Code`.

## Relationships

| Relationship | Agreement | Evidence |
|---|---|---|
| India × Education = State × Education where `State = 'All'` | exact | 13,500 of 13,500 rows identical |
| India = State where `State = 'All'` | exact | 2,250 of 2,250 rows identical (EUS rounded) |
| State = State × Education where `education = 'All'` | ≈ close | Same 79,832 keys; 3,513 rows differ slightly (median 0.08%, max 8.8%) in 2011-12, 2017-18, 2018-19, 2019-20 |
| India = India × Education where `education = 'All'` | ≈ close | Same 2,250 keys; 553 rows differ slightly in the same four rounds |
| Enrolment ↔ Teachers (one-to-one) | exact | Identical 2,050 keys (State_Code, sector, management, school type) |
| Teachers ↔ Schools (one-to-one) | exact | Identical 2,050 keys |
| PLFS ↔ UDISE via `State_Code` (+ `sector`) | needs bridge | State names never match and Year has no overlap |

## Shared keys

Columns appearing in more than one file, with distinct values per file. **Match** = same values everywhere; **Split** = values agree within a source but not across PLFS and UDISE; **Partial** = mostly overlapping.

| Column | PLFS State × Education | PLFS State | PLFS India × Education | PLFS India | UDISE Enrolment | UDISE Teachers | UDISE Schools | Status | What it means |
|---|--:|--:|--:|--:|--:|--:|--:|---|---|
| `geo_id` | 1 | 1 | 1 | 1 | 1 | 1 | 1 | Match | Constant 356 everywhere; no information |
| `ISO_Alpha3_code` | 1 | 1 | 1 | 1 | 1 | 1 | 1 | Match | Constant 'IND' everywhere |
| `Country` | 1 | 1 | 1 | 1 | 1 | 1 | 1 | Match | Constant 'India' everywhere |
| `Age_Group` | 5 | 5 | 5 | 5 | · | · | · | Match | Same 5 groups in every PLFS file |
| `Year` | 10 | 10 | 10 | 10 | 1 | 1 | 1 | Split | PLFS 1999-00 → 2023-24; UDISE 2024-25 only. No overlap across sources |
| `sector` | 3 | 3 | 3 | 3 | 3 | 3 | 3 | Match | Rural / Urban / Total in all 7 files; safe to join |
| `sex` | 3 | 3 | 3 | 3 | · | · | · | Match | Female / Male / Persons in every PLFS file |
| `social_group` | 5 | 5 | 5 | 5 | · | · | · | Match | All / General / OBC / SC / ST in every PLFS file |
| `State` | 37 | 37 | · | · | 37 | 37 | 37 | Split | Names differ between PLFS and UDISE (0 of 37 shared); 'Maharashtra' spelt two ways inside PLFS |
| `State_Code` | 35 | 35 | · | · | 36 | 36 | 36 | Partial | Best cross-source key: 35 codes shared; Ladakh (37) only in UDISE |
| `management_label` | · | · | · | · | 6 | 6 | 6 | Match | Same 6 management types in all UDISE files |
| `school_type_label` | · | · | · | · | 4 | 4 | 4 | Match | All Types / Boys / Girls / Co-Ed in all UDISE files |
| `general_education_level` | 6 | · | 6 | · | · | · | · | Match | Same 6 levels in both education files |

## Data quality notes

- **[High] State names never match across sources.** PLFS writes 'Tamilnadu', 'Pondicherry', 'Andaman & N. Island'; UDISE writes 'TAMIL NADU', 'PUDUCHERRY', 'ANDAMAN & NICOBAR ISLANDS'. 0 of 37 names are shared. Join on State_Code instead; it lines up for 35 codes.
- **[High] Rows are pre-aggregated: 'All' totals sit beside their parts.** Every dimension has a total value (State 'All' / 'All India', sex 'Persons', sector 'Total', social_group 'All', management 'All Management', school type 'All Types'). Summing a column without filtering these out double-counts.
- **[High] Years do not overlap between PLFS and UDISE.** PLFS covers 10 rounds from 1999-00 to 2023-24; UDISE has only 2024-25. A PLFS–UDISE join on Year returns nothing, so cross-source analysis has to pair different years on purpose.
- **[Medium] State_Code edge cases.** Code 25 maps to two PLFS states (D&D and D&N) but one merged UDISE UT. Code 37 (Ladakh) exists only in UDISE. Code 26 is absent everywhere. National rows have a blank State_Code (2,250 / 13,500 / 72 rows per file).
- **[Medium] The two PLFS lineages disagree slightly.** State and State × Education tables (and their national slices) differ in 4 rounds by a median of 0.08%. Pick one lineage per analysis and say which.
- **[Medium] Same measure, three different column names.** 'Casual Worers' (typo, India file), 'Casual Worker' (state files), 'Casual Workers' (India × Education). The % columns contain double spaces, e.g. 'Self Employed  (%)'.
- **[Low] Spelling drift inside PLFS.** Maharashtra appears as 'Maharahstra' in the State table and 'Maharastra' in State × Education. Filenames spell 'managfement'.
- **[Low] Leftover pandas index and constant columns.** The two state-level PLFS files start with an unnamed 0..n index column. geo_id (356), ISO_Alpha3_code (IND) and Country (India) are constant in every file.
- **[Low] Blank percentage cells.** Unemployment Rate and the worker-share % columns are empty in 903–17,052 rows of the state files, mostly small cells where the labour force is zero.

## Plan

1. **Profile every CSV** (Done). `profile_csvs.py` streams each file (stdlib only): rows, types, blanks, distinct values, min/max/mean, top values, key uniqueness.
2. **Detect relationships** (Done). Compare value sets of shared columns across files, then check row by row which tables are slices of others.
3. **Render the viewer** (Done). `build_viewer.py` renders the interactive page; `build_docs.py` writes this document and the standalone HTML.
4. **Build the State bridge table** (Done). `dim_state`: one row per state_code (0 = India) with the canonical name and both source spellings. Code 25 stays split into Daman & Diu and Dadra & Nagar Haveli in PLFS; Ladakh (37) is UDISE only.
5. **Clean column names** (Done). Every table and column name is lowercase snake_case, one name per measure (`casual_workers`); pandas index and constant country columns dropped; every total labelled `'All'`.
6. **Load into DuckDB** (Done). `warehouse/rai.duckdb`: 9 tables and 7 views (total-free `_leaf` views and a PLFS × UDISE state view). `warehouse/build_duckdb.py` rebuilds it and runs 34 checks. Schema and column mapping: `warehouse/README.md`.

## Column profiles

*Dimension* = a category the rows are broken down by; *measure* = a number. Type is inferred from every value.

### PLFS · State × Education

`PLFSData_State_Education.csv` · 460,724 rows · 26 columns · 85.3 MB · 1999-00 → 2023-24 (10 rounds)

The most detailed labour table: worker counts and LFPR / WPR / UR by state, survey round, age group, rural/urban, sex, social group and education level.

Row key: `State`, `State_Code`, `Age_Group`, `Year`, `sector`, `sex`, `social_group`, `general_education_level` (unique per row)

| # | Column | Type | Role | Blank | Distinct | Values / range |
|--:|---|---|---|--:|--:|---|
| 1 | `(unnamed index)` | integer | index | 0 | 20K+ | 0 – 470.0K (mean 235.4K) |
| 2 | `geo_id` | integer | dimension | 0 | 1 | `356` |
| 3 | `ISO_Alpha3_code` | string | dimension | 0 | 1 | `IND` |
| 4 | `Country` | string | dimension | 0 | 1 | `India` |
| 5 | `State` | string | dimension | 0 | 37 | `All`, `Maharastra`, `Madhya Pradesh`, `Rajasthan`, `Odisha`, `Gujarat`, `Karnataka`, `West Bengal` +29 more |
| 6 | `State_Code` | integer | dimension | 13,500 | 35 | `25`, `27`, `23`, `8`, `21`, `24`, `29`, `19` +27 more |
| 7 | `Age_Group` | string | dimension | 0 | 5 | `All Ages`, `15 Plus`, `15 to 64`, `15 to 59`, `15 to 29` |
| 8 | `Year` | string | dimension | 0 | 10 | `2019-20`, `2017-18`, `2020-21`, `2018-19`, `2022-23`, `2021-22`, `2023-24`, `2011-12`, `2004-05`, `1999-00` |
| 9 | `sector` | string | dimension | 0 | 3 | `Total`, `Urban`, `Rural` |
| 10 | `sex` | string | dimension | 0 | 3 | `Persons`, `Male`, `Female` |
| 11 | `social_group` | string | dimension | 0 | 5 | `All`, `General`, `OBC`, `ST`, `SC` |
| 12 | `general_education_level` | string | dimension | 0 | 6 | `All`, `Secondary/Higher Secondary`, `Middle`, `Literate up to Primary`, `Graduate and Above`, `Not Literate` |
| 13 | `Casual Worker` | float | measure | 0 | 20K+ | 0 – 125.8M (mean 309.4K) |
| 14 | `Non Worker` | float | measure | 0 | 20K+ | 0 – 679.7M (mean 1.2M) |
| 15 | `Regular Worker` | float | measure | 0 | 20K+ | 0 – 114.3M (mean 257.4K) |
| 16 | `Self Employed` | float | measure | 0 | 20K+ | 0 – 307.2M (mean 660.7K) |
| 17 | `Unemployed` | float | measure | 0 | 20K+ | 0 – 24.1M (mean 56.4K) |
| 18 | `Total Population` | float | measure | 0 | 20K+ | 2.46 – 1.20B (mean 2.5M) |
| 19 | `Labour Force` | float | measure | 0 | 20K+ | 0 – 543.0M (mean 1.3M) |
| 20 | `Work Force` | float | measure | 0 | 20K+ | 0 – 525.8M (mean 1.2M) |
| 21 | `Labour Force Participation Rate (LFPR)` | float | measure | 0 | 9,999 | 0 – 100 (mean 53.91) |
| 22 | `Workforce Particpation Rate (WPR)` | float | measure | 0 | 9,995 | 0 – 100 (mean 49.84) |
| 23 | `Unemployment Rate (UR)` | float | measure | 14,682 | 7,650 | 0 – 100 (mean 7.78) |
| 24 | `Self Employed  (%)` | float | measure | 17,052 | 9,985 | 0 – 100 (mean 46.04) |
| 25 | `Regular Worker (%)` | float | measure | 17,052 | 9,938 | 0 – 100 (mean 35.27) |
| 26 | `Casual Workers  (%)` | float | measure | 17,052 | 9,160 | 0 – 100 (mean 18.69) |

### PLFS · State

`PLFSData_State.csv` · 79,832 rows · 25 columns · 14.2 MB · 1999-00 → 2023-24 (10 rounds)

Same indicators by state, without the education split. Close to the 'All' education slice of the State × Education table.

Row key: `State`, `State_Code`, `Age_Group`, `Year`, `sector`, `sex`, `social_group` (unique per row)

| # | Column | Type | Role | Blank | Distinct | Values / range |
|--:|---|---|---|--:|--:|---|
| 1 | `(unnamed index)` | integer | index | 0 | 20K+ | 0 – 83.3K (mean 41.8K) |
| 2 | `geo_id` | integer | dimension | 0 | 1 | `356` |
| 3 | `ISO_Alpha3_code` | string | dimension | 0 | 1 | `IND` |
| 4 | `Country` | string | dimension | 0 | 1 | `India` |
| 5 | `State` | string | dimension | 0 | 37 | `All`, `Andhra Pradesh`, `Assam`, `Bihar`, `Gujarat`, `Himachal Pradesh`, `Karnataka`, `Kerala` +29 more |
| 6 | `State_Code` | integer | dimension | 2,250 | 35 | `25`, `28`, `18`, `10`, `24`, `2`, `29`, `32` +27 more |
| 7 | `Age_Group` | string | dimension | 0 | 5 | `All Ages`, `15 Plus`, `15 to 64`, `15 to 59`, `15 to 29` |
| 8 | `Year` | string | dimension | 0 | 10 | `2019-20`, `2017-18`, `2020-21`, `2022-23`, `2023-24`, `2018-19`, `2021-22`, `2011-12`, `2004-05`, `1999-00` |
| 9 | `sector` | string | dimension | 0 | 3 | `Total`, `Urban`, `Rural` |
| 10 | `sex` | string | dimension | 0 | 3 | `Persons`, `Male`, `Female` |
| 11 | `social_group` | string | dimension | 0 | 5 | `All`, `ST`, `General`, `OBC`, `SC` |
| 12 | `Casual Worker` | float | measure | 0 | 20K+ | 0 – 125.8M (mean 892.9K) |
| 13 | `Non Worker` | float | measure | 0 | 20K+ | 0 – 679.7M (mean 3.4M) |
| 14 | `Regular Worker` | float | measure | 0 | 20K+ | 0 – 114.3M (mean 742.7K) |
| 15 | `Self Employed` | float | measure | 0 | 20K+ | 0 – 307.2M (mean 1.9M) |
| 16 | `Unemployed` | float | measure | 0 | 20K+ | 0 – 24.1M (mean 162.6K) |
| 17 | `Total Population` | float | measure | 0 | 20K+ | 2.59 – 1.20B (mean 7.1M) |
| 18 | `Labour Force` | float | measure | 0 | 20K+ | 0 – 543.0M (mean 3.7M) |
| 19 | `Work Force` | float | measure | 0 | 20K+ | 0 – 525.8M (mean 3.5M) |
| 20 | `Labour Force Participation Rate (LFPR)` | float | measure | 0 | 9,211 | 0 – 100 (mean 52.37) |
| 21 | `Workforce Particpation Rate (WPR)` | float | measure | 0 | 9,189 | 0 – 100 (mean 48.86) |
| 22 | `Unemployment Rate (UR)` | float | measure | 903 | 4,617 | 0 – 100 (mean 7.84) |
| 23 | `Self Employed  (%)` | float | measure | 1,053 | 9,206 | 0 – 100 (mean 46.07) |
| 24 | `Regular Worker (%)` | float | measure | 1,053 | 8,792 | 0 – 100 (mean 34.44) |
| 25 | `Casual Workers  (%)` | float | measure | 1,053 | 6,910 | 0 – 100 (mean 19.49) |

### PLFS · India × Education

`PLFS_Education.csv` · 13,500 rows · 23 columns · 3.3 MB · 1999-00 → 2023-24 (10 rounds)

National (all-India) indicators by education level. Exactly the State = 'All' rows of the State × Education table.

Row key: `Age_Group`, `Year`, `sector`, `sex`, `social_group`, `general_education_level` (unique per row)

| # | Column | Type | Role | Blank | Distinct | Values / range |
|--:|---|---|---|--:|--:|---|
| 1 | `geo_id` | integer | dimension | 0 | 1 | `356` |
| 2 | `ISO_Alpha3_code` | string | dimension | 0 | 1 | `IND` |
| 3 | `Country` | string | dimension | 0 | 1 | `India` |
| 4 | `Age_Group` | string | dimension | 0 | 5 | `All Ages`, `15 Plus`, `15 to 64`, `15 to 59`, `15 to 29` |
| 5 | `Year` | string | dimension | 0 | 10 | `1999-00`, `2004-05`, `2011-12`, `2017-18`, `2018-19`, `2019-20`, `2020-21`, `2021-22`, `2022-23`, `2023-24` |
| 6 | `sector` | string | dimension | 0 | 3 | `Total`, `Rural`, `Urban` |
| 7 | `sex` | string | dimension | 0 | 3 | `Persons`, `Male`, `Female` |
| 8 | `social_group` | string | dimension | 0 | 5 | `All`, `General`, `OBC`, `SC`, `ST` |
| 9 | `general_education_level` | string | dimension | 0 | 6 | `All`, `Graduate and Above`, `Literate up to Primary`, `Middle`, `Not Literate`, `Secondary/Higher Secondary` |
| 10 | `Casual Workers` | float | measure | 0 | 11,113 | 0 – 125.8M (mean 5.3M) |
| 11 | `Non Worker` | float | measure | 0 | 13,060 | 487.94 – 679.7M (mean 20.3M) |
| 12 | `Regular Worker` | float | measure | 0 | 11,594 | 0 – 114.3M (mean 4.4M) |
| 13 | `Self Employed` | float | measure | 0 | 12,443 | 37.57 – 307.2M (mean 11.3M) |
| 14 | `Unemployed` | float | measure | 0 | 8,312 | 0 – 24.1M (mean 961.6K) |
| 15 | `Total Population` | float | measure | 0 | 13,065 | 38.6K – 1.20B (mean 42.2M) |
| 16 | `Labour Force` | float | measure | 0 | 12,641 | 12.2K – 543.0M (mean 21.9M) |
| 17 | `Work Force` | float | measure | 0 | 12,599 | 12.2K – 525.8M (mean 20.9M) |
| 18 | `Labour Force Participation Rate (LFPR)` | float | measure | 0 | 6,625 | 5.59 – 99.44 (mean 53.94) |
| 19 | `Workforce Particpation Rate (WPR)` | float | measure | 0 | 6,558 | 5.30 – 98.28 (mean 50.38) |
| 20 | `Unemployment Rate (UR)` | float | measure | 0 | 2,440 | 0 – 59.61 (mean 6.83) |
| 21 | `Self Employed  (%)` | float | measure | 0 | 12,599 | 0.31 – 97.18 (mean 48.04) |
| 22 | `Regular Worker (%)` | float | measure | 0 | 12,599 | 0 – 98.87 (mean 29.31) |
| 23 | `Casual Workers  (%)` | float | measure | 0 | 12,580 | 0 – 76.57 (mean 22.65) |

### PLFS · India

`EUS_PLFS_Labour_Market_Indicators.csv` · 2,250 rows · 22 columns · 335 KB · 1999-00 → 2023-24 (10 rounds)

National indicators only (EUS + PLFS rounds), counts rounded to whole persons. Exactly the State = 'All' rows of the State table.

Row key: `Age_Group`, `Year`, `sector`, `sex`, `social_group` (unique per row)

| # | Column | Type | Role | Blank | Distinct | Values / range |
|--:|---|---|---|--:|--:|---|
| 1 | `geo_id` | integer | dimension | 0 | 1 | `356` |
| 2 | `ISO_Alpha3_code` | string | dimension | 0 | 1 | `IND` |
| 3 | `Country` | string | dimension | 0 | 1 | `India` |
| 4 | `Age_Group` | string | dimension | 0 | 5 | `All Ages`, `15 Plus`, `15 to 64`, `15 to 59`, `15 to 29` |
| 5 | `Year` | string | dimension | 0 | 10 | `1999-00`, `2004-05`, `2011-12`, `2017-18`, `2018-19`, `2019-20`, `2020-21`, `2021-22`, `2022-23`, `2023-24` |
| 6 | `sector` | string | dimension | 0 | 3 | `Total`, `Rural`, `Urban` |
| 7 | `sex` | string | dimension | 0 | 3 | `Persons`, `Male`, `Female` |
| 8 | `social_group` | string | dimension | 0 | 5 | `All`, `General`, `OBC`, `SC`, `ST` |
| 9 | `Casual Worers` | integer | measure | 0 | 2,202 | 24.1K – 125.8M (mean 15.8M) |
| 10 | `Non Worker` | integer | measure | 0 | 2,250 | 438.8K – 679.7M (mean 61.0M) |
| 11 | `Regular Worker` | integer | measure | 0 | 2,175 | 68.0K – 114.3M (mean 13.2M) |
| 12 | `Self Employed` | integer | measure | 0 | 2,242 | 35.7K – 307.2M (mean 33.8M) |
| 13 | `Unemployed` | integer | measure | 0 | 1,830 | 25.4K – 24.1M (mean 2.9M) |
| 14 | `Total Population` | integer | measure | 0 | 2,250 | 1.1M – 1.20B (mean 126.7M) |
| 15 | `Labour Force` | integer | measure | 0 | 2,249 | 269.8K – 543.0M (mean 65.7M) |
| 16 | `Work Force` | integer | measure | 0 | 2,248 | 185.9K – 525.8M (mean 62.8M) |
| 17 | `Labour Force Participation Rate (LFPR)` | float | measure | 0 | 1,900 | 11.71 – 91.34 (mean 52.26) |
| 18 | `Workforce Particpation Rate (WPR)` | float | measure | 0 | 1,917 | 9.52 – 90.38 (mean 49.46) |
| 19 | `Unemployment Rate (UR)` | float | measure | 0 | 1,018 | 0.34 – 37.43 (mean 5.98) |
| 20 | `Self Employed  (%)` | float | measure | 0 | 1,768 | 17.35 – 82.85 (mean 48.84) |
| 21 | `Regular Worker (%)` | float | measure | 0 | 1,762 | 1.69 – 71.79 (mean 26.26) |
| 22 | `Casual Workers  (%)` | float | measure | 0 | 1,710 | 1.14 – 61.51 (mean 24.90) |

### UDISE · Enrolment

`Enrollmentstatemanagfementtype.csv` · 2,050 rows · 14 columns · 181 KB · 2024-25

Students enrolled by state, rural/urban, school management and school type (boys/girls/co-ed), split by school level.

Row key: `State`, `State_Code`, `Year`, `sector`, `management_label`, `school_type_label` (unique per row)

| # | Column | Type | Role | Blank | Distinct | Values / range |
|--:|---|---|---|--:|--:|---|
| 1 | `geo_id` | integer | dimension | 0 | 1 | `356` |
| 2 | `ISO_Alpha3_code` | string | dimension | 0 | 1 | `IND` |
| 3 | `Country` | string | dimension | 0 | 1 | `India` |
| 4 | `State` | string | dimension | 0 | 37 | `All India`, `UTTAR PRADESH`, `WEST BENGAL`, `JHARKHAND`, `ANDHRA PRADESH`, `BIHAR`, `MADHYA PRADESH`, `MAHARASHTRA` +29 more |
| 5 | `State_Code` | integer | dimension | 72 | 36 | `9`, `19`, `20`, `28`, `10`, `23`, `27`, `5` +28 more |
| 6 | `Year` | string | dimension | 0 | 1 | `2024-25` |
| 7 | `sector` | string | dimension | 0 | 3 | `Total`, `Urban`, `Rural` |
| 8 | `management_label` | string | dimension | 0 | 6 | `All Management`, `State Government`, `Private Unaided`, `Govt. Aided`, `Others`, `Central Government` |
| 9 | `school_type_label` | string | dimension | 0 | 4 | `All Types`, `Co-Ed`, `Girls`, `Boys` |
| 10 | `Higher Secondary School` | integer | measure | 0 | 1,481 | 0 – 92.6M (mean 722.4K) |
| 11 | `Primary School` | integer | measure | 0 | 1,237 | 0 – 48.0M (mean 374.3K) |
| 12 | `Secondary School` | integer | measure | 0 | 1,384 | 0 – 38.2M (mean 298.2K) |
| 13 | `Upper primary School` | integer | measure | 0 | 1,305 | 0 – 68.2M (mean 532.3K) |
| 14 | `Total_Enrollment` | integer | measure | 0 | 1,751 | 6 – 246.9M (mean 1.9M) |

### UDISE · Teachers

`Teachersstatemanagfementtype.csv` · 2,050 rows · 14 columns · 170 KB · 2024-25

Teacher counts at the same grain as Enrolment, split by school level.

Row key: `State`, `State_Code`, `Year`, `sector`, `management_label`, `school_type_label` (unique per row)

| # | Column | Type | Role | Blank | Distinct | Values / range |
|--:|---|---|---|--:|--:|---|
| 1 | `geo_id` | integer | dimension | 0 | 1 | `356` |
| 2 | `ISO_Alpha3_code` | string | dimension | 0 | 1 | `IND` |
| 3 | `Country` | string | dimension | 0 | 1 | `India` |
| 4 | `State` | string | dimension | 0 | 37 | `All India`, `UTTAR PRADESH`, `WEST BENGAL`, `JHARKHAND`, `ANDHRA PRADESH`, `BIHAR`, `MADHYA PRADESH`, `MAHARASHTRA` +29 more |
| 5 | `State_Code` | integer | dimension | 72 | 36 | `9`, `19`, `20`, `28`, `10`, `23`, `27`, `5` +28 more |
| 6 | `Year` | string | dimension | 0 | 1 | `2024-25` |
| 7 | `sector` | string | dimension | 0 | 3 | `Total`, `Urban`, `Rural` |
| 8 | `management_label` | string | dimension | 0 | 6 | `All Management`, `State Government`, `Private Unaided`, `Govt. Aided`, `Others`, `Central Government` |
| 9 | `school_type_label` | string | dimension | 0 | 4 | `All Types`, `Co-Ed`, `Girls`, `Boys` |
| 10 | `Higher Secondary School` | integer | measure | 0 | 1,263 | 0 – 3.3M (mean 25.4K) |
| 11 | `Primary School` | integer | measure | 0 | 918 | 0 – 2.4M (mean 18.5K) |
| 12 | `Secondary School` | integer | measure | 0 | 1,058 | 0 – 1.6M (mean 12.5K) |
| 13 | `Upper primary School` | integer | measure | 0 | 1,015 | 0 – 2.9M (mean 22.6K) |
| 14 | `Total_Teachers` | integer | measure | 0 | 1,518 | 0 – 10.1M (mean 79.0K) |

### UDISE · Schools

`schoolstatemanagfementtype.csv` · 2,050 rows · 14 columns · 162 KB · 2024-25

School counts at the same grain as Enrolment, split by school level.

Row key: `State`, `State_Code`, `Year`, `sector`, `management_label`, `school_type_label` (unique per row)

| # | Column | Type | Role | Blank | Distinct | Values / range |
|--:|---|---|---|--:|--:|---|
| 1 | `geo_id` | integer | dimension | 0 | 1 | `356` |
| 2 | `ISO_Alpha3_code` | string | dimension | 0 | 1 | `IND` |
| 3 | `Country` | string | dimension | 0 | 1 | `India` |
| 4 | `State` | string | dimension | 0 | 37 | `All India`, `UTTAR PRADESH`, `WEST BENGAL`, `JHARKHAND`, `ANDHRA PRADESH`, `BIHAR`, `MADHYA PRADESH`, `MAHARASHTRA` +29 more |
| 5 | `State_Code` | integer | dimension | 72 | 36 | `9`, `19`, `20`, `28`, `10`, `23`, `27`, `5` +28 more |
| 6 | `Year` | string | dimension | 0 | 1 | `2024-25` |
| 7 | `sector` | string | dimension | 0 | 3 | `Total`, `Urban`, `Rural` |
| 8 | `management_label` | string | dimension | 0 | 6 | `All Management`, `State Government`, `Private Unaided`, `Govt. Aided`, `Others`, `Central Government` |
| 9 | `school_type_label` | string | dimension | 0 | 4 | `All Types`, `Co-Ed`, `Girls`, `Boys` |
| 10 | `Higher Secondary School` | integer | measure | 0 | 695 | 0 – 164.2K (mean 1281.51) |
| 11 | `Primary School` | integer | measure | 0 | 722 | 0 – 730.5K (mean 5701.60) |
| 12 | `Secondary School` | integer | measure | 0 | 663 | 0 – 142.7K (mean 1114.14) |
| 13 | `Upper primary School` | integer | measure | 0 | 750 | 0 – 434.0K (mean 3387.42) |
| 14 | `Total_Schools` | integer | measure | 0 | 1,031 | 1 – 1.5M (mean 11.5K) |

---
Generated 2026-11-26 by `data_viewer/build_docs.py`. Counts are survey-weighted estimates and published totals, not raw records.
