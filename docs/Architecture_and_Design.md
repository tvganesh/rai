# Responsible AI Question Builder: Architecture and Design

**Status:** prototype, November 2026
**Code:** `query_builder/` (app), `warehouse/` (data), `data_viewer/` (catalog) in https://github.com/tvganesh/rai

---

## 1. What it is

The Responsible AI Question Builder lets people ask questions of Indian labour-market and school statistics
without writing SQL. You can build a question by dragging fields into slots, or by typing it in plain
English. The app writes the question out as a sentence, builds the SQL, runs it, and shows a table, a chart
or a map of India.

The data comes from two sources:

| Source | What | Years | Grain |
|---|---|---|---|
| **PLFS / EUS** (Periodic Labour Force Survey, and the older Employment-Unemployment Survey) | Population, labour force, workers, unemployed, employment type; rates (LFPR, WPR, UR) | 1999-00 to 2023-24 | India and state, by area, sex, social group, age band, education |
| **UDISE+** (school census) | Students enrolled, teachers, schools | 2024-25 | State, by area, school management, school type, school level |

Both arrive as 7 pre-aggregated CSV files (about 562,000 rows). Pre-aggregated means every combination of
categories is already summed, including "All" total rows. That shape decided most of the design (section 3).

---

## 2. Architecture

### 2.1 Overview

```mermaid
flowchart LR
    subgraph DATA["1 · Data layer (run once)"]
        direction TB
        CSV["7 source CSVs<br/>(never committed)"] --> WH["warehouse/build_duckdb.py<br/>clean · rename · dim_state<br/>views · 36 checks"]
        CSV --> CAT["data_viewer/<br/>catalog + ER diagram"]
        WH --> DDB[("rai.duckdb")] --> EXP["export_data.py"] --> PQ[("7 Parquet tables")]
    end

    subgraph SERVER["2 · Local server (127.0.0.1)"]
        direction TB
        SM[/"semantic_model.json"/] --> MC["model_check.py<br/>(at startup)"]
        API["server.py<br/>/api/model · /api/query<br/>/api/ask · /api/saved"]
        API --> ASK["ask.py<br/>schema + prompt from model<br/>to_spec · repair round"]
        API --> SAVED["saved.py"]
        API --> COMP["compiler.py<br/>check · normalise<br/>route · SQL"]
        ASK --> COMP
        SAVED --> COMP
        SM --> COMP
        COMP --> MEM[("DuckDB in memory<br/>views over Parquet")]
    end

    subgraph BROWSER["3 · Browser"]
        direction TB
        UI["app.js<br/>fields · slots · Ask box"] --> SPEC{{"Question spec (JSON)"}}
        OUT["sentence · notes · table<br/>SQL · chart · map"]
    end

    LLM["Language model<br/>Gemma via Ollama (local, default)<br/>or Claude API"]

    PQ --> MEM
    SPEC -- "POST /api/query" --> API
    UI -- "POST /api/ask" --> API
    API -- "rows · SQL · notes" --> OUT
    ASK <--> LLM
```

There are three stages:

1. **Data layer.** It runs once, or whenever the CSVs change. It turns messy CSVs into a clean, checked
   DuckDB warehouse, then exports the tables the app needs to Parquet, so the app never locks the warehouse
   file.
2. **Server.** It loads the semantic model, checks it against the data, and refuses to start if anything
   is wrong. It then serves four small JSON APIs and the static UI.
3. **Browser.** The UI only ever produces a **question spec**, a small JSON object. It never produces SQL.

### 2.2 The central idea: everything becomes a spec, and only the compiler writes SQL

```mermaid
flowchart LR
    D["Drag and drop"] --> S{{"Question spec"}}
    T["Typed question<br/>→ LLM → JSON"] --> P["to_spec<br/>(parser)"] --> S
    L["Copy link<br/>#q=… in the URL"] --> S
    V["Saved question"] --> S
    S --> C["Compiler.check()<br/>+ normalise()"]
    M[/"Semantic model"/] --> C
    C -- "valid" --> Q["SQL"] --> DB[("DuckDB")]
    C -- "invalid" --> E["Plain-English reason<br/>(greyed field, error, or<br/>repair prompt for the LLM)"]
```

Every way of asking a question (dragging, typing, a shared link, a saved question) produces the same spec.
The same compiler checks it against the same semantic model. That gives three properties:

- **One set of rules.** Which fields can be combined is decided in exactly one place,
  `Compiler.check()`. The browser asks the server what is allowed (`availability()`), so the JavaScript
  never keeps its own copy of the rules.
- **Safe by construction.** Neither the user nor the language model ever writes SQL. Field ids must exist
  in the model, values must be among those found in the data, identifiers and literals are quoted by
  the compiler, and the server only listens on 127.0.0.1.
- **Transparent.** Each spec can be shown as a sentence, a list of defaults used, and the exact SQL.

### 2.3 Components

| Component | File(s) | Responsibility |
|---|---|---|
| Data catalog | `data_viewer/`, `docs/RAI_Data_Catalog.*` | Profiles every CSV (types, blanks, distinct values, ranges, key uniqueness, cross-file overlaps); ER diagram; data-quality notes |
| Warehouse build | `warehouse/build_duckdb.py` | Cleans and renames to snake_case, maps state names to codes (`dim_state`), normalises totals to `'All'`, builds views, runs 36 checks |
| Export | `query_builder/export_data.py` | Writes the 7 tables the app reads to Parquet |
| Semantic model | `query_builder/semantic_model.json` | The single description of the data: rules, sources and tables, measures (formulas), dimensions (values, totals, defaults, wording), calculations, map, example questions |
| Model check | `query_builder/model_check.py` | Validates the model against the data at startup: formulas run, columns and values exist, totals and defaults are real, examples compile, map shapes match state codes |
| Compiler | `query_builder/compiler.py` | `check()` (rules), `availability()` (what fits each slot), `normalise()` (defaults), table routing, SQL generation, notes |
| Ask | `query_builder/ask.py` | Turns typed questions into specs with a language model constrained by a JSON schema built from the model; one repair round |
| Saved questions | `query_builder/saved.py` | Named, shared library in `saved_questions.json`, written atomically and re-checked when listed |
| Server | `query_builder/server.py` | `GET /api/model`, `POST /api/query`, `POST /api/ask`, `GET/POST/DELETE /api/saved`, static files |
| UI | `query_builder/static/` | Field library, slots, sentence, SQL panel, table, Vega-Lite charts and maps; Vega libraries stored locally so it works offline |
| Tests | `query_builder/tests/`, `.github/workflows/tests.yml` | 124 pytest tests (80 run without the data, as on GitHub Actions) |

---

## 3. Design considerations

These are the decisions that shaped the system, and why we made them.

### 3.1 The data is full of traps for plain SQL

| Trap | What goes wrong | How the design handles it |
|---|---|---|
| **Pre-aggregated totals.** Every category has an "All" row next to its values. | `SUM` over a table counts every person several times. | Every category not used in the question is **fixed to its total row**; a category used in "by" **excludes** its total row. The compiler applies this automatically. |
| **Rates can't be added.** LFPR, WPR, UR and the shares are ratios. | Averaging rates across states or groups gives wrong answers. | Measures are defined as **formulas over counts** (`100 * sum(unemployed) / sum(labour_force)`). Combining SC + ST, or adding up a region's states, recomputes the rate. |
| **Age bands overlap.** 15+, 15-29, 15-59, 15-64, All. | Summing across age bands double-counts. | Only one band is used unless Age group is in "by" (default 15+). Share of total is not allowed across age group. |
| **Two sources, different years.** PLFS ends 2023-24; UDISE is 2024-25 only. | A join on year returns nothing; a join on state silently mixes years. | Sources combine only on **State, Area or Region**, each side keeping its own filters and its own latest year; a note says the years differ. |
| **State codes are irregular.** Code 25 is two PLFS territories but one UDISE UT; Ladakh (37) exists only in UDISE; code 26 doesn't exist; names are spelt differently. | Wrong joins and missing states. | `dim_state` bridges codes and every source spelling. Cross-source questions join on `state_code`, which merges code 25. The map explains gaps. |
| **Four PLFS tables at different grains.** | Choosing the wrong table either loses a category or scans 460K rows needlessly. | Tables are listed smallest first in the model; the compiler **picks the smallest table that holds every category needed**. |
| **Survey method changed in 2017-18** (EUS → PLFS), and states were split in 2000 and 2014. | Long-run changes are not like-for-like. | Change calculations add **warnings** from `rules.calculations.change.notes` when a comparison reaches back that far. |

### 3.2 Principles

1. **The semantic model is the single source of truth.** Labels, formulas, totals, defaults, wording,
   allowed combinations, calculations and map settings all live in `semantic_model.json`. Adding a field
   means editing JSON, not code.
2. **Questions, not SQL.** People think in "what, by what, for whom". The three slots (Show / by / for)
   match that, and the spec is the only interface between the UI, the language model and the compiler.
3. **Explain every default.** Anything filled in for you (latest year, age 15+, totals) is underlined in
   the sentence and listed in the notes under the result, with a tooltip saying how to change it.
4. **Never show a wrong number quietly.** When the compiler rejects a combination, the UI greys the field
   out with the reason; the model check stops the server rather than serve a broken model; the warehouse
   build fails if any check fails.
5. **Local first and private.** The server binds to 127.0.0.1, the chart libraries are stored locally, and
   plain-English questions default to a local model. No data rows are ever sent to a language model.
6. **Never commit the data.** The CSVs, Parquet and DuckDB files are in `.gitignore`. Tests that need the
   data skip themselves; the rest run anywhere.
7. **Test against published figures.** Golden tests compare compiled questions with the published
   numbers and with the hand-written `warehouse/sample_queries.sql`.
8. **Readable, accessible output.** Colours follow fixed rules (categorical for 8 or fewer, sequential
   above that, diverging for changes), validated for colour-blind readers, with light and dark modes.

---

## 4. Data layer

### 4.1 Understanding the data first

Before building anything we profiled the CSVs (`data_viewer/profile_csvs.py`, standard library only). The
profile covers per-file rows, columns, types, blanks, distinct counts, min/max, top values, key uniqueness
and cross-file value overlap. `build_viewer.py` merges it with relationships and data-quality issues that
were checked by hand, and renders the catalog page with an ER diagram (`docs/RAI_Data_Catalog.html`
and `.md`). The quirks it found (inconsistent column spellings such as `Casual Worers`, code 25 and 37,
blank national codes, two PLFS lineages that differ by a median 0.08% in four years) became the
warehouse's cleaning rules.

### 4.2 The warehouse (`warehouse/build_duckdb.py`)

| Decision | Detail |
|---|---|
| Names | Every table and column is lowercase snake_case (`Workforce Particpation Rate (WPR)` → `wpr`) |
| National rows | `state_code = 0`, `state_name = 'India'` |
| Totals | Every total category is `'All'` (was `Total`, `Persons`, `All Ages`, `All Management`, ...) |
| States | `dim_state`: code, canonical name, PLFS spellings, UDISE spelling, UT flag, `in_plfs`, `in_udise`, `region` |
| Region | India's Zonal Councils: North, Central, East, North East, West, South |
| Views | Leaf views (totals removed), headline views, PLFS by state code, UDISE joined 1:1, UDISE by school level (long form), a cross-source view |
| Checks | 36 checks; the build fails on any of them: row counts, unique keys, unmapped states, naming, totals adding up, levels adding up to `'All'`, UDISE tables joining 1:1 |

`sample_queries.sql` and `run_queries.py` hold hand-written reference queries. They taught us which
questions people ask, and they now serve as golden answers for the compiler.

### 4.3 What the app reads

`export_data.py` writes 7 Parquet tables: `dim_state`, the four PLFS tables, `udise_state` and
`udise_state_level`. The two UDISE tables expose the same column names (`enrolment`, `teachers`, `schools`)
so one measure formula works on either. At startup the server opens an in-memory DuckDB with a view over
each Parquet file.

---

## 5. The semantic model

`semantic_model.json` has seven parts:

| Part | Holds | Example |
|---|---|---|
| `rules` | `max_by` (3), condition words, number formats, cross-source join dimensions, calculations | `"cross_source": {"dimensions": {"state": {"key": "state_code"}, "sector": …, "region": …}}` |
| `sources` | Each source and its tables, **smallest first**, with the categories each table holds | `plfs`: `plfs_india`, `plfs_india_education`, `plfs_state`, `plfs_state_education` |
| `measures` | 15 numbers: label, source, unit, format, **SQL formula over counts**, description, phrase | `unemployment_rate`: `100.0 * sum(unemployed) / nullif(sum(labour_force), 0)` |
| `dimensions` | 11 categories: column, sources, total value, default, display order, value labels, wording, lookup | `sex`: total `All`, order `Female, Male`, phrases `women / men` |
| `calculations` (in rules) | `change` (two years) and `share` (of a total), their units, labels and warnings | rates change in points, counts in %, ratios as a difference |
| `map` | Boundary file, key, which categories can be mapped, `max_maps`, `no_data_notes`, attribution | Ladakh: "no separate figure in the labour data" |
| `examples` | 10 starter questions shown on the start screen; also used in the language-model prompt | "Youth unemployment by region, women vs men" |

A measure, as it appears in the model:

```json
"unemployment_rate": {
  "label": "Unemployment rate", "source": "plfs", "unit": "%", "format": "pct",
  "sql": "100.0 * sum(unemployed) / nullif(sum(labour_force), 0)",
  "description": "Share of the labour force that is unemployed (UR).",
  "phrase": "the unemployment rate"
}
```

A **lookup dimension** such as Region has no column of its own in the data tables. It says how to reach
one: `"lookup": {"table": "dim_state", "key": "state_code", "via": "state"}`. The compiler joins it at query
time and adds up the `via` dimension's leaf rows.

`model_check.py` validates all of this against the data every time the server starts. It runs every
formula, confirms every column and value, checks that totals and defaults exist and that display orders
match the data, compiles every example, validates the calculations and map settings, and confirms every
state has a map shape. Errors stop the server; warnings are printed.

---

## 6. From drag and drop to SQL

### 6.1 The UI

| Slot | Accepts | Becomes in the spec |
|---|---|---|
| **Show** | numbers (#) | `show: ["unemployment_rate"]` |
| **by** | categories (≡), up to 3 | `by: ["state"]`; picking values of a "by" category limits the rows |
| **for** | a category → filter; a number → condition | `filters: {"sex": ["Female"]}`, `conditions: [{"measure": …, "op": ">", "value": 5}]` |
| Calculate | Change between years / Share of total | `calc: {"type": "change", "from": "2017-18", "to": "2023-24"}` |
| Sort, Show | sort field and direction, top N | `sort: {"field": …, "dir": "desc"}`, `top: 5` |

After every change the browser sends the spec to `/api/query`. The response carries the rows, the SQL, the
notes, and `available`: which fields can still go in each slot, with the reason for each one that can't.
The library greys those fields out and shows the reason on hover. The spec is also written into the URL
(`#q=…`), which is what **Copy link** shares.

### 6.2 What the compiler does

```mermaid
flowchart TB
    A["Spec from UI / LLM / link / saved"] --> B["check()<br/>fields exist · values exist · sources compatible<br/>· max 3 in by · conditions need a 'by'<br/>· calculation rules"]
    B -- "SpecError: plain-English reason" --> X["UI / repair prompt"]
    B --> N["normalise()<br/>year → latest · age group → 15+<br/>· calculation defaults"]
    N --> R["Route per source<br/>smallest table holding every needed category<br/>(lookup dims need their 'via' dim)"]
    R --> W["WHERE<br/>unused categories → total row ('All')<br/>'by' categories → exclude total row<br/>filters → IN (…)"]
    W --> G["SELECT measure formulas · GROUP BY 'by' categories<br/>JOIN lookup tables (region)"]
    G --> J{"One source<br/>or two?"}
    J -- "one" --> T1["single query"]
    J -- "two" --> T2["a CTE per source on its own filters and year<br/>FULL JOIN on state_code / sector / region<br/>+ dim_state for names"]
    T1 --> K{"Calculation?"}
    T2 --> K
    K -- "change" --> C1["base CTE over both years<br/>→ pivot with max() FILTER (WHERE year = …)<br/>→ difference or % change"]
    K -- "share" --> C2["value / sum(value) OVER (PARTITION BY other 'by' dims)"]
    K -- "none" --> H
    C1 --> H["HAVING / outer WHERE for conditions<br/>ORDER BY (model display order as tie-break)<br/>LIMIT top"]
    C2 --> H
    H --> O["SQL + column metadata + notes"]
```

### 6.3 Worked example 1: a single source

*Which states have female unemployment above 5%? Top 5.*

```json
{"show": ["unemployment_rate"], "by": ["state"], "filters": {"sex": ["Female"]},
 "conditions": [{"measure": "unemployment_rate", "op": ">", "value": 5}],
 "sort": {"field": "unemployment_rate", "dir": "desc"}, "top": 5}
```

```sql
SELECT state_name AS "State",
       round(100.0 * sum(unemployed) / nullif(sum(labour_force), 0), 2) AS "Unemployment rate (%)"
FROM plfs_state                         -- smallest PLFS table that has state
WHERE state_code <> 0                   -- State is in 'by': exclude the India total row
  AND year = '2023-24'                  -- default: latest year
  AND sector = 'All'                    -- not used: fixed to its total
  AND sex = 'Female'                    -- the filter
  AND social_group = 'All'              -- not used: fixed to its total
  AND age_group = '15+'                 -- default age band
GROUP BY state_name
HAVING 100.0 * sum(unemployed) / nullif(sum(labour_force), 0) > 5   -- the condition
ORDER BY "Unemployment rate (%)" DESC NULLS LAST, state_name
LIMIT 5
```

The sentence shown above the slots reads: *"What was the unemployment rate among women aged 15 and over in
2023-24, for each state, only where the unemployment rate is more than 5%? Top 5, highest unemployment rate
first."* The notes under
the result read: *Year: 2023-24 (latest available). Age group: 15 and over (default). Not split, totals used:
Area, Social group.*

### 6.4 Worked example 2: a lookup dimension and a calculation

*How did women's labour force participation change between 2017-18 and 2023-24, by region?*

```sql
WITH base AS (               -- the question for both years
  SELECT region AS "Region", year AS "Year",
         round(100.0 * sum(labour_force) / nullif(sum(total_population), 0), 2) AS "Labour force participation (%)"
  FROM plfs_state
  JOIN (SELECT state_code, region FROM dim_state) lk_region USING (state_code)   -- lookup join
  WHERE state_code <> 0 AND year IN ('2017-18', '2023-24')
    AND sector = 'All' AND sex = 'Female' AND social_group = 'All' AND age_group = '15+'
  GROUP BY region, year
),
years AS (                   -- pivot the two years side by side
  SELECT "Region",
         max("Labour force participation (%)") FILTER (WHERE "Year" = '2017-18') AS "… 2017-18",
         max("Labour force participation (%)") FILTER (WHERE "Year" = '2023-24') AS "… 2023-24"
  FROM base GROUP BY "Region"
),
calc AS (                    -- a rate changes in percentage points
  SELECT *, round("… 2023-24" - "… 2017-18", 2) AS "Labour force participation: change (points)"
  FROM years
)
SELECT * FROM calc
ORDER BY "Labour force participation: change (points)" DESC NULLS LAST,
         list_position(['North', 'Central', 'East', 'North East', 'West', 'South'], "Region")
```

The region's rate is recomputed from the summed counts of its states, not averaged. Result: North East
+35.2 points, East +25.1, Central +20.2, ...

### 6.5 Worked example 3: two sources

*Youth unemployment next to the pupil–teacher ratio, by state.* Each source gets its own CTE with its own
filters and its own latest year. The two are joined on `state_code`, which merges code 25, and `dim_state`
supplies the names:

```sql
WITH plfs AS (SELECT state_code, 100.0 * sum(unemployed) / nullif(sum(labour_force), 0) AS unemployment_rate
              FROM plfs_state WHERE … year = '2023-24' AND age_group = '15-29' GROUP BY state_code),
     udise AS (SELECT state_code, sum(enrolment) / nullif(sum(teachers), 0) AS pupil_teacher_ratio
              FROM udise_state WHERE … year = '2024-25' GROUP BY state_code)
SELECT lk_state.state_name AS "State", round(unemployment_rate, 2) …, round(pupil_teacher_ratio, 1) …
FROM plfs FULL JOIN udise USING (state_code)
JOIN dim_state lk_state USING (state_code)
```

The notes say that the labour data is from 2023-24 and the school data from 2024-25, and that Daman & Diu
and Dadra & Nagar Haveli are combined. A labour number cannot be split by a school-only category: the
compiler answers *"School management isn't available for labour market data"*, and the UI greys the
field out with that reason.

### 6.6 Calculations

| | Change between years | Share of total |
|---|---|---|
| Spec | `{"type": "change", "from", "to"}` | `{"type": "share", "across"}` |
| SQL shape | pivot two years with `max() FILTER`, then difference | window: `value / sum(value) OVER (PARTITION BY the other 'by' categories)` |
| Units | rates: points; counts: %; ratios: difference | % of the total |
| Allowed | labour data only (school data has one year); Year can't also be in "by" | counts only (`additive: true`); not across Age group (bands overlap) or Year |
| Picking values | n/a | Values picked for the "across" category choose which rows are shown; the total stays the full total |
| Conditions, sort | apply to the calculated column | same |
| Warnings | before 2017-18 (EUS method; Andhra Pradesh includes Telangana); 1999-00 (before Jharkhand, Chhattisgarh, Uttarakhand) | none |

The calculation wraps the ordinary query (`_single` or `_cross` with `tail=False`), so it works on one
source or two without extra code.

---

## 7. Typed questions (the "parser")

### 7.1 How it works

```mermaid
sequenceDiagram
    participant U as Browser
    participant S as server.py
    participant A as ask.py (Asker)
    participant M as Model (Gemma via Ollama, or Claude)
    participant C as Compiler
    U->>S: POST /api/ask {"text": "youth unemployment by region, women vs men"}
    S->>A: ask(text)
    Note over A: system prompt and JSON schema are both<br/>built from semantic_model.json
    A->>M: system prompt + question, output constrained to the schema
    M-->>A: {"show":["unemployment_rate"], "by":["region","sex"],<br/>"filters":[{"category":"age_group","values":["15-29"]}], "note":"…"}
    A->>A: to_spec(): slots → spec
    A->>C: compile(spec)
    alt compiler rejects it
        C-->>A: SpecError("School management isn't available for …")
        A->>M: previous answer + "The query builder can't run that: … Change it."
        M-->>A: corrected answer
        A->>C: compile(spec)
    end
    A-->>S: {spec, display, note, problem}
    S-->>U: JSON
    U->>U: put the spec into the slots, run it as if dragged
```

1. **The schema is built from the model** (`build_schema`). `show` and `conditions.number` are enums of
   the 15 measure ids; `by` and `filters.category` are enums of the 11 dimension ids; the calculation type,
   chart type, condition operators and sort fields are enums too. A model constrained to the schema cannot
   name a field that doesn't exist.
2. **The prompt is built from the model** (`build_system_prompt`). It lists every measure and category with
   its description, every allowed value with its meaning, the rules, and the 10 example questions with their
   specs. The prompt is about 8,300 characters, and it is identical on every request, so it can be cached.
3. **`to_spec()` is the parser.** It maps the model's answer onto the spec. It merges repeated filters, turns
   `"none"` into no sort or calculation, and falls back to `auto` for an unknown chart type. For a share it
   also adds the "across" category to "by" when the model left it only as a filter, because otherwise the
   compiler would share across a different category and answer a different question.
4. **The compiler is the judge.** If it rejects the spec, the model gets the reason and one chance to fix
   it. Whatever comes back is shown in the slots, so the person sees exactly what was understood and can
   change it. If the question can't be answered (*"average wages by state"*), `show` comes back empty
   with a note, and nothing is run.

**What the model receives:** the question typed, the field list, the allowed values and the examples.
**No data rows.**

### 7.2 Two interchangeable backends

| | Ollama (default) | Claude |
|---|---|---|
| Setting | `RAI_ASK_PROVIDER=ollama`, `RAI_ASK_MODEL=gemma4:26b` | `RAI_ASK_PROVIDER=claude`, `RAI_ASK_MODEL=claude-opus-5-5` |
| Where it runs | This machine (`/api/chat` on localhost:11434) | Anthropic API |
| Needs | Ollama + `ollama pull gemma4:26b` (about 18 GB) | `anthropic` SDK + API key |
| Constrained output | `format: <JSON schema>`, temperature 0, thinking off | `output_config.format` JSON schema, effort low |
| Other | model stays loaded 30 min | prompt caching; server-side fallback on a declined request |

Both implement one method, `complete(system, schema, messages) → (text, stop, assistant_turn)`. The
schema, prompt, parser, compiler check and repair round are shared. When the backend is not available,
the Ask box says exactly what to do (start Ollama, pull the model, set a key), and the rest of the app
works as before.

### 7.3 How well it works

`query_builder/tools/eval_ask.py` runs 28 test questions, each with a check on the returned spec (right
numbers, categories, filters, calculation). 20 questions were used while writing the prompt; 8 were
written afterwards.

| Model | Correct | Time per question (M3 Max, 64 GB) |
|---|---|---|
| `gemma4:26b` (default) | 28 / 28 | about 2 s (10-20 s for the first, while the model loads) |
| `gemma4:31b` | 19 / 20 | about 13 s |

The 26b model is a mixture of experts, so it is much faster, and it was at least as accurate. The 31b
model's one miss was a reply whose note said it had filtered to "SC women in rural areas" when it had
applied no filters. Showing the filled-in slots, not just the note, is what catches this kind of error.

---

## 8. Presenting the answer

- **The sentence.** `describe()` in `app.js` writes the spec as a question, using the wording in the
  model (`phrase`, `by_phrase`, `phrases`): numbers, breakdowns and filters are highlighted, and defaults
  have a dotted underline with a tooltip. The same sentence is the first line of the SQL tab.
- **Notes.** Every default used, every warning, and cross-source year differences, under the result title.
- **Table, SQL, CSV download.** The SQL shown is exactly what ran.
- **Charts** (Vega-Lite, stored locally): KPI tiles when nothing splits the rows, bar, line (Year in
  "by"), scatter (two or more numbers). Bars are coloured by category for 8 or fewer, light-to-dark by
  value above that, with a Colours control. Changes use a diverging blue–red scale centred on zero.
  A category with only one value picked acts as a filter and is not used for colour.
- **Maps.** See section 9.

---

## 9. The map

```mermaid
flowchart LR
    R["Result rows"] --> L["mapLayout()<br/>State or Region splits the rows<br/>+ at most one other category<br/>with ≤ max_maps values"]
    L --> P["One panel per value<br/>(or a single map)"]
    MS["map_states from /api/model<br/>code · name · region · every source spelling"] --> P
    P --> V["Vega-Lite geoshape<br/>lookup on properties.state_code"]
    T[/"geo/india_states.topo.json<br/>36 states and UTs, 119 KB"/] --> V
    V --> O["Shared colour scale<br/>sequential, or diverging for change<br/>dashed outline = no figure"]
    O --> N["Note: one map per …;<br/>states with no figure (and why);<br/>split codes; attribution"]
```

- **Boundaries.** DataMeet India community `States/Admin2` (CC BY 4.0), simplified to 2% with mapshaper
  and keyed by `state_code` (`tools/map_state_codes.js`). The model check confirms every state has a
  shape. The attribution is shown under every map.
- **Joining rows to shapes.** `map_lookup()` gives the browser every state's code, name, region and every
  source spelling, so a row matches its shape whichever source it came from. With Region, every state
  takes its region's value.
- **Colour.** Sequential light-to-dark for values. Diverging blue/red through grey at zero for changes,
  symmetric so equal rises and falls get equal colour, and interpolated in Lab so the midpoint isn't
  lavender. Mercator projection.
- **Side-by-side maps.** State or Region plus one category with up to 6 values (Sex, Area, Education,
  school management, or up to 6 picked years) gives one map per value, all on **one shared colour scale**
  so that colours compare across maps. They sit 2 or 3 to a row on a wide screen and stack on a phone.
- **Missing figures.** Shown with a dashed outline. The note says why where the model knows
  (`map.no_data_notes`). Ladakh has no separate figure in the labour data: it was part of Jammu & Kashmir
  until 2019, and these files don't say whether later J&K figures include it, so it is not filled in with
  J&K's value. School maps do colour Ladakh. Code 25 has two labour figures (Daman & Diu, Dadra & Nagar
  Haveli), so it is not coloured; hovering shows both figures.

---

## 10. Saved questions

`saved.py` keeps a named library in `query_builder/saved_questions.json`. Every user of the server sees
the same list, and the file can be committed to share it. It is written atomically (a temporary file
replaced with `os.replace`, under a lock), names are unique ignoring case, and there are limits (120
characters, 500 questions). When the list is loaded, each saved question is **re-checked against the
current model**, so one that no longer runs after a model change is marked "needs fixing" with the reason
instead of failing when opened.

---

## 11. Quality

| Layer | Check |
|---|---|
| Warehouse | 36 build checks; the build fails on any of them |
| Model | `model_check.py` at every server start; refuses to start on errors |
| Compiler | `test_compiler.py`: SQL shape, rules, error messages, availability (no data needed) |
| Model check | `test_model_check.py`: the real model passes; deliberately broken models (bad formula, unknown column, bad map settings, ...) are caught |
| Golden | `test_golden.py`: compiled questions match published figures and `sample_queries.sql`; calculations (shares add to 100, levels add to totals); map lookup |
| Library, Ask | `test_saved.py`; `test_ask.py` with stand-ins for Ollama and Claude (no network, model, key or SDK) |
| Typed questions | `tools/eval_ask.py`: accuracy and speed on 28 questions against a real local model |
| UI | Driven in headless Chrome over the DevTools protocol during development: drag and drop, calculations, maps, saved questions, Ask; screenshots in light and dark mode and at phone width |
| CI | GitHub Actions on Python 3.11 runs the 80 tests that don't need the data, and checks that `app.js` parses |

---

## 12. How we got here: change history

Each step below lists what changed and why. Steps 1 to 8 were built before the first commit and published
together in `bcf2daf`; every later step is its own commit.

### Step 1. Look at the data: CSV viewer, profile and catalog

- `data_viewer/`: a profiler and a one-page catalog with an ER diagram, a shared-key matrix and
  data-quality notes; Markdown and HTML copies in `docs/`.
- **Why:** seven files with inconsistent names, mixed totals and irregular state codes. We needed to know
  every trap before writing a single query.

### Step 2. A clean warehouse in DuckDB

- `warehouse/build_duckdb.py`: lowercase snake_case names everywhere, `'All'` for every total, national
  rows as code 0, the `dim_state` bridge table with every source spelling, leaf and headline views, a
  cross-source view, and build checks (34 at the time).
- **Why:** DuckDB is a single file, needs no server, and is fast on half a million rows. Consistent naming
  and totals make every later step simpler.

### Step 3. Sample queries and a runner

- `warehouse/sample_queries.sql`, `run_queries.py`: hand-written answers to typical questions.
- **Why:** to learn which questions matter and how the traps show up in SQL. These later became the
  golden answers for the compiler.

### Step 4. The drag-and-drop builder, semantic layer and compiler

- `query_builder/`: the three slots, `semantic_model.json`, the JSON-to-SQL compiler, a local server, and
  Parquet export so the app never locks the warehouse.
- **Why:** the target users know the questions, not SQL. A semantic layer encodes the traps once, so
  every question built from it is correct by construction.

### Step 5. The question as a sentence

- `describe()` writes the spec as a plain-English question, highlighting numbers, breakdowns and filters
  and underlining defaults.
- **Why:** people trust a result when they can read back what was asked, including what was filled in
  for them.

### Step 6. Conditions

- A number dropped into "for" becomes a condition ("more than 10"), compiled to `HAVING`; the condition
  words come from `rules.condition_ops`.
- **Why:** "which states have unemployment above 10%" is one of the most common question shapes.

### Step 7. The SQL panel

- **Show SQL** under the question: highlighted, copyable, and updated as you drag; the sentence is a
  comment on its first line.
- **Why:** analysts want to check, reuse or extend the SQL; it also makes the tool auditable.

### Step 8. Chart colours

- A tested palette: categorical colours for 8 or fewer bars, sequential above that, a Colours control,
  and categories with one picked value treated as filters; light and dark modes.
- **Why:** consistent, colour-blind-safe charts, and colour that means something.

### Step 9. Harden the semantic layer (`154f291`)

- The model gains a `rules` section, so the compiler reads every rule from the model; `Compiler.check()`
  becomes the single place that decides combinations, and `availability()` tells the UI what fits each
  slot, so the JavaScript no longer duplicates the rules.
- `model_check.py` validates the model against the data, and the server refuses to start on errors.
- 64 pytest tests including golden tests, and GitHub Actions on every push.
- **Why:** before this, rules lived partly in JavaScript and partly in Python and could drift apart. One
  checked source of truth is what makes the model safe to edit.

### Step 10. Region (`d489ff4`)

- `dim_state.region` from India's Zonal Councils (a 35th build check); Region becomes a **lookup
  dimension** joined at query time via State; counts are added up across a region's states and rates are
  recalculated; wording such as "in rural southern India".
- **Why:** state-level tables are too fine for many questions, and averaging state rates would be wrong.
  The lookup pattern lets any future grouping of states be added in the model alone.

### Step 11. Calculations and the India map (`9e8e135`)

- **Change between years:** two years side by side and the change (points for rates, % for counts), with
  warnings for EUS years and state boundary changes.
- **Share of total:** each row as a % of the total across one category (counts only).
- Conditions and sorting apply to the calculated number.
- **Map** chart type for State or Region: diverging colours for changes, dashed outlines for no figure,
  DataMeet boundaries.
- Charts render into a fresh element, so a slow map can't blank a newer chart. (We found this race in
  testing: a map from an earlier question overwrote the newer one.)
- **Why:** "how has it changed" and "what share" are the next questions people ask after "what is it";
  the map makes state patterns visible at a glance.

### Step 12. Saved questions, school level, typed questions with Claude (`aac4103`)

- **Saved questions:** a shared, named library, re-checked when listed.
- **School level:** Primary, Upper Primary, Secondary, Higher Secondary as a category, from a new long view
  `v_udise_state_by_level`, with a build check that the levels add up to the totals (36 checks).
- **Ask in plain English** with Claude: structured output constrained by a schema built from the model, the
  compiler as judge, and one repair round.
- **Why:** links were the only way to keep a question; school numbers used only totals; and typing is
  faster than dragging for people who know what they want.

### Step 13. Local Gemma, side-by-side maps, Ladakh note (`147635e`)

- **Typed questions run locally** on Gemma 4 through Ollama by default: no API key, offline, and the
  question never leaves the machine. Claude stays available. The backends sit behind one interface.
- Testing with Gemma found a compiler gap: a "share across" category that was only filtered made the
  compiler share across a different category. The parser now moves it into "by".
- `tools/eval_ask.py`: 28 test questions. `gemma4:26b` got 28/28 in about 2 s per question, against about
  13 s for `gemma4:31b`.
- **Side-by-side maps**, one per value of a second category, on one shared colour scale
  (`map.max_maps`).
- **Map notes** that explain missing figures (`map.no_data_notes`), starting with Ladakh.
- **Why:** you didn't want to depend on an API key; a question split by sex couldn't be mapped; and an
  unexplained blank on the map looked like a bug.

### Step 14. Name and this document

- The app is renamed **Responsible AI Question Builder** (page title, header, server message, README).
- This architecture and design document.

---

## 13. Limitations and next steps

| Area | Today | Possible next step |
|---|---|---|
| Deployment | Listens on 127.0.0.1 only; no login | Containerise; add authentication before any shared deployment |
| Saved questions | No owners or permissions; anyone can delete any | Per-user ownership, or keep them in git and review changes |
| Change over time | Two years at a time (Year in "by" for a trend) | Multi-year change, compound growth |
| Typed questions | 28-question eval; accuracy on unusual phrasing unknown | Grow the eval from real questions people ask; log rejected answers (locally) to improve the prompt |
| Maps | States only; Ladakh blank for labour data | District boundaries if district data arrives |
| Data | 7 CSVs, two sources | New sources need a model entry and, for cross-source use, a shared key in `rules.cross_source` |

---

## 14. Glossary

| Term | Meaning |
|---|---|
| **PLFS** | Periodic Labour Force Survey (MoSPI), from 2017-18 |
| **EUS** | Employment-Unemployment Survey, the older NSS survey used for 1999-00 to 2011-12 |
| **UDISE+** | Unified District Information System for Education Plus, the school census |
| **LFPR / WPR / UR** | Labour force participation rate, worker population ratio, unemployment rate |
| **Spec** | The JSON question: show, by, filters, conditions, sort, top, calc |
| **Semantic model** | `semantic_model.json`: the description of the data the compiler, UI and language model all use |
| **Lookup dimension** | A category joined from another table at query time (Region from `dim_state` via State) |
| **Total row** | The pre-aggregated `'All'` row of a category; used when the category isn't in the question |
| **Cross-source** | A question with labour and school numbers, joined on State, Area or Region |
