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
categories is already summed, including "All" total rows. That shape decided most of the design (section 4).

---

## 2. Architecture

### 2.1 Overview

```mermaid
flowchart LR
    subgraph DATA["1 · Data layer (run once)"]
        direction TB
        CSV["7 source CSVs<br/>(never committed)"] --> WH["warehouse/build_duckdb.py<br/>clean · rename · dim_state<br/>views · 37 checks"]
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
| Warehouse build | `warehouse/build_duckdb.py` | Cleans and renames to snake_case, maps state names to codes (`dim_state`), normalises totals to `'All'`, builds views, runs 37 checks |
| Export | `query_builder/export_data.py` | Writes the 7 tables the app reads to Parquet |
| Semantic model | `query_builder/semantic_model.json` | The single description of the data: rules, sources and tables, measures (formulas), dimensions (values, totals, defaults, wording), calculations, map, example questions |
| Model check | `query_builder/model_check.py` | Validates the model against the data at startup: formulas run, columns and values exist, totals and defaults are real, examples compile, map shapes match state codes |
| Compiler | `query_builder/compiler.py` | `check()` (rules), `availability()` (what fits each slot), `normalise()` (defaults), table routing, SQL generation, notes |
| Ask | `query_builder/ask.py` | Turns typed questions into specs with a language model constrained by a JSON schema built from the model; one repair round |
| Saved questions | `query_builder/saved.py` | Named, shared library in `saved_questions.json`, written atomically and re-checked when listed |
| Server | `query_builder/server.py` | `GET /api/model`, `POST /api/query`, `POST /api/ask`, `GET/POST/DELETE /api/saved`, static files |
| UI | `query_builder/static/` | Field library, slots, sentence, SQL panel, table, Vega-Lite charts and maps; Vega libraries stored locally so it works offline |
| Tests | `query_builder/tests/`, `.github/workflows/tests.yml` | 149 pytest tests (99 run without the data, as on GitHub Actions) |

---

## 3. Main features

| # | Feature | In one line |
|---|---|---|
| 3.1 | Drag and drop | Build a question by dropping numbers and categories into three slots: **Show**, **by** and **for** |
| 3.2 | The question in English | Every question is written out as a plain-English sentence as you build it, with defaults marked |
| 3.3 | Filters and conditions in "for" | Narrow down by category values, or keep only rows where a number passes a test, e.g. *unemployment rate more than 10%* |
| 3.4 | Calculations | Change between two years, share of a total, and the ratio of two numbers |
| 3.5 | Saved questions and links | Name a question and keep it in a shared library, or copy a link to it |
| 3.6 | Asking in plain English with a language model | Type a question; a local LLM (Gemma) or Claude fills in the slots |
| 3.7 | Results: table, SQL, charts and maps | See the numbers, the exact SQL, a chart, or a map of India, side by side by category if needed |
| 3.8 | How to tab | A beginner's guide in the app: the three slots, five steps, and ten recipes with a **Try it** button that builds each one |

### 3.1 Drag and drop

The screen has a **field library** on the left and the **question** on the right. The library lists the
19 numbers (#) and 12 categories (≡), grouped into labour-market, school and shared fields. Every count column
in every source table is a number, so any table can be queried on its own:

- **Labour market:** the counts (population, labour force, workers, unemployed, non-workers, self-employed,
  regular wage and casual workers); the rates LFPR, WPR and unemployment rate; the self-employed, regular wage
  and casual labour shares **of workers**. Every number is a column of the table (under a friendlier name)
  or the column's rate worked out from the counts. A group as a % of the population is not a separate
  number: it is built with Calculate → Ratio (e.g. Self-employed people ÷ Population, as a %).
- **Schools:** enrolment, teachers and schools, the pupil–teacher ratio and students per school.
- **Not in the panel, on purpose:** `state_code` (the join key; State shows the name) and `year_start`
  (the same as Year); the stored rate columns (`lfpr`, `wpr`, `ur`, `*_pct`), which are recalculated from
  the counts so they stay right when groups are combined (they match the stored values to within 0.005);
  the UDISE `*_primary` … `*_higher_secondary` and `*_total` columns, which are the School level category
  and the plain Students enrolled / Teachers / Schools numbers; and `dim_state` bookkeeping
  (`plfs_state_names`, `udise_state_name`, `in_plfs`, `in_udise`). `dim_state.is_union_territory` is offered
  as the State / UT category, through the `state_status` text column built from it.

The question has three slots:

| Slot | Drop | Meaning | Becomes in the spec |
|---|---|---|---|
| **Show** | numbers | what to measure, e.g. Unemployment rate | `show: ["unemployment_rate"]` |
| **by** | categories, up to 4 | one row per value, e.g. State, Year, Sex | `by: ["state"]` |
| **for** | a category or a number | a category becomes a filter; a number becomes a condition (3.3) | `filters`, `conditions` |

- **Drag**, or **click** a field to add it to its obvious slot; **+ Add** does the same from the keyboard.
- **Click a chip** to change its values; **×** removes it; drag a chip from "by" to "for" to turn a
  breakdown into a filter.
- **Greyed-out fields** can't be combined with the current question. Hovering shows why, e.g. *"School
  management isn't available for labour market data"*. The browser doesn't decide this itself: every
  change is sent to the server, and the compiler's `availability()` returns which fields fit each slot and
  why the others don't (section 7).
- Under the slots: **Calculate** (3.4), **Sort**, **Show top N**, and the chart type.
- **Undo / Redo** (Ctrl/Cmd+Z), **Start over**, and a start screen with saved questions and 12 example
  questions.

Each drop changes a small JSON object, the **question spec**. For example, dragging Unemployment rate to
Show, State to by and Sex to for (picking Women) gives:

```json
{"show": ["unemployment_rate"], "by": ["state"], "filters": {"sex": ["Female"]}, "conditions": []}
```

The browser posts the spec to `/api/query` after every change, and the results update straight away.

### 3.2 From drag and drop to an English question

As you build, the question is written out above the slots as a sentence. `describe()` in `app.js` builds it
from the spec, using wording stored with each field in the semantic model:

| Spec part | Model wording used | Becomes |
|---|---|---|
| `show: ["unemployment_rate"]` | measure `phrase`: *"the unemployment rate"* | "What was **the unemployment rate** …" |
| `filters: {"sex": ["Female"]}` | value `phrases`: Female → *"women"* | "… among **women** …" |
| default age band 15+ | `phrases`: 15+ → *"aged 15 and over"* | "… aged 15 and over …" (underlined: filled in for you) |
| default year | latest year in the data | "… in 2023-24 …" (underlined) |
| `by: ["state"]` | `by_phrase`: *"state"* | "… **for each state** …" |
| a condition | `rules.condition_ops`: `>` → *"more than"* | "… only where the unemployment rate is more than 5%?" |
| sort and top | | "Top 5, highest unemployment rate first." |

Put together: *"What was the unemployment rate among women aged 15 and over in 2023-24, for each state, only
where the unemployment rate is more than 5%? Top 5, highest unemployment rate first."*

- **Highlighting** shows the parts: numbers, breakdowns, and your filters and conditions, with a key
  underneath.
- **Dotted underlines** mark what was filled in for you (latest year, the default age band, all of
  India). Hovering says how to change it.
- Other examples: *"How did labour force participation among women aged 15 and over change between 2017-18
  and 2023-24, for each state?"*, *"What was Private Unaided's share of the number of students enrolled
  across schools in 2024-25, for each state?"*, *"… in rural southern India"* for Region and Area filters.
- The same sentence is the first line (a comment) of the SQL, and each result lists the defaults it used
  as **notes** under its title, e.g. *Year: 2023-24 (latest available). Age group: 15 and over (default).
  Not split, totals used: Area, Social group.*

### 3.3 Filters and conditions in "for"

The **for** slot takes two kinds of thing.

**A category becomes a filter.** Drop Sex and pick Women; drop State and pick Kerala and Tamil Nadu.

- Several values in one filter are combined into **one** figure. For example, SC + ST together gives one
  rate, recalculated from their combined counts, not an average of the two rates.
- To see each value separately, put the category in "by" instead. Values picked on a "by" category choose
  which rows are shown.
- A category you don't use at all is fixed to its total row ("All"), so nothing is counted twice.

**A number becomes a condition.** Drop a number that is in Show, choose a comparison and type a value:

| Comparison | Reads as | Example |
|---|---|---|
| `>` | more than | unemployment rate **more than 10%** |
| `>=` | at least | female labour force participation **at least 30%** |
| `<` | less than | pupil–teacher ratio **less than 20** |
| `<=` | at most | self-employed share **at most 50%** |
| `=` | equal to | |

- **Percentages are entered as percent:** 10 means 10%. The unit shown next to the box follows the number:
  `%` for rates and shares, nothing for ratios and counts, **points** for a change in a rate.
- Several conditions must all hold (they are joined with AND).
- A condition is computed on the same formula as the number, after grouping (`HAVING` in the SQL), so
  it tests each row's real rate, not a stored figure.
- With a calculation, the condition applies to the **calculated** number: *"change of more than 2 points"*,
  *"share at least 20%"*.
- A condition can only use a number that is in Show. The compiler says so if not.

Example: *"States where more than half of workers are self-employed"* is Self-employed share in Show,
State in by, and the condition `Self-employed share > 50` in for.

### 3.4 Calculations

The **Calculate** control (under the slots) works something out from the numbers in Show.

**Change between years.** Pick two years. The table shows the value in each year and the change; the chart
shows the change, with rises in blue and falls in red.

- Rates change in **percentage points**, counts in **%**, ratios as a plain difference.
- Example: *"How did labour force participation among women change between 2017-18 and 2023-24, for each
  region?"* gives North East +35.2 points, East +25.1, Central +20.2, ...
- Labour data only (the school data has one year), and Year can't also be in "by".
- **Warnings** appear when a comparison reaches back before 2017-18 (the older EUS survey used a different
  method, and Andhra Pradesh then includes Telangana) or to 1999-00 (before Jharkhand, Chhattisgarh and
  Uttarakhand existed).

**Share of total.** Each row as a % of the total across one category.

- Example: each school management's share of enrolment, *within each state* when State is also in "by".
- Picking values (e.g. only Private Unaided) chooses which rows are shown; the shares stay of the full
  total.
- Counts only (a rate has no meaningful total), and not across Age group (the bands overlap) or Year.
- Every % says what it is of, because "share" alone was misread. Each number is divided by its own total:
  the column is *Self-employed people: % of the India total* (Uttar Pradesh 17.39: UP's self-employed ÷
  India's self-employed, not ÷ India's population), and the note, title and question sentence say the same.
  Each category names its total in the model (`share_total`: "the India total", "the total for all
  managements"); `model_check.py` warns when one is missing.

**Ratio.** Divide one number in Show by another, so any two columns of a table can be compared without
writing SQL. Drag both numbers into Show, pick **Calculate → Ratio**, and choose which is divided by which,
as a ratio or as a %.

- Example: *"What was the ratio of the number of casual workers to the number of regular wage workers among
  people aged 15 and over in 2023-24, for each state?"* gives Bihar 2.74, Tripura 1.95, Meghalaya 1.86, ...
  Adding the condition "ratio more than 1" keeps the 11 states with more casual than regular workers.
- The table shows both numbers and the ratio; the chart and the map show the ratio.
- Both figures come from the same row, and the column says so: *Self-employed people as % of Population
  (same state)* (Uttar Pradesh 40.04: UP's self-employed ÷ UP's population).
- It is worked out from the sums, `sum(casual_workers) / nullif(sum(regular_workers), 0)`, in the same
  `SELECT`, not from the rounded figures. So it stays exact when values are combined, e.g. for a region.
- Any two numbers work, rates included (*worker population ratio as % of labour force participation*), and
  across sources (*students enrolled as % of the population aged 15-29, by state*).
- Other numbers in Show stay as they are.

| | Change between years | Share of total | Ratio |
|---|---|---|---|
| Spec | `{"type": "change", "from": "2017-18", "to": "2023-24"}` | `{"type": "share", "across": "management"}` | `{"type": "ratio", "of": "casual_workers", "to": "regular_workers", "as": "ratio"}` (or `"percent"`) |
| SQL | the question for both years, pivoted side by side with `max(…) FILTER (WHERE year = …)`, then the difference | `value / sum(value) OVER (PARTITION BY the other 'by' categories)` | `formula(of) / nullif(formula(to), 0)` next to the two numbers; a condition on it goes in `HAVING` |
| Rules | `rules.calculations.change` in the model: units per format, default start year, warnings | `rules.calculations.share`; only measures marked `additive` | `rules.calculations.ratio`: labels and decimals; needs two numbers in Show |

The rules live in the semantic model and are enforced by `Compiler.check()`, so the Calculate control only
offers what the current question allows, and says why an option is unavailable. The calculation wraps the
ordinary query (a ratio is one more column of it), so it works the same on labour data, school data, or
both together.

### 3.5 Saved questions and links

- **Save** (top right) names the current question and adds it to a shared library; **Saved** lists them,
  opens one, or deletes it (with a confirm step). The start screen shows them above the examples.
- The library is `query_builder/saved_questions.json`. Everyone using the server sees the same list, and
  the file can be committed to share it with the team.
- Each entry keeps the spec and the chart type: `{id, title, spec, display, created}`.
- When the list is loaded, every saved question is **re-checked against the current model**. One that
  no longer runs (e.g. after a field is renamed) is marked "needs fixing" with the reason, instead of
  failing when opened.
- Names are unique (ignoring case), up to 120 characters; up to 500 questions. The file is written
  atomically (a temporary file, then a rename, under a lock), so a crash never leaves it half written.
- **Copy link** puts the whole question in the URL (`#q=…`), so any question can be shared without saving
  it.

### 3.6 Asking in plain English with a language model

Type a question such as *"youth unemployment by region, women vs men"* and press **Ask**. A language model
fills in the same slots you would drag into, and the question is then built, described and checked exactly
like a dragged one. You can see and change every part of it.

The model **never writes SQL**. It answers with a JSON object in a fixed shape, and that shape only allows
the fields and values that exist. The steps:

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
   the 19 measure ids; `by` and `filters.category` are enums of the 11 dimension ids; the calculation type,
   chart type, condition operators and sort fields are enums too. A model constrained to the schema cannot
   name a field that doesn't exist.
2. **The prompt is built from the model** (`build_system_prompt`). It lists every measure and category with
   its description, every allowed value with its meaning, the rules, and the 11 example questions with their
   specs. The prompt is about 11,600 characters, and it is identical on every request, so it can be cached.
3. **`to_spec()` is the parser.** It maps the model's answer onto the spec. It merges repeated filters, turns
   `"none"` into no sort or calculation, and falls back to `auto` for an unknown chart type. For a share it
   also adds the "across" category to "by" when the model left it only as a filter, because otherwise the
   compiler would share across a different category and answer a different question. And it drops a
   share of a rate (*"share of women in the labour force"* → Labour force participation, which is already
   that share), saying so in the note, along with any category it had added to "by" for the share. And
   when the answer has Year in "by" and a Change between two years (*"how has the employment rate changed in
   UP over the years"*), the two can't run together; the Change is dropped, because the year-by-year
   breakdown is the trend asked for, and a Year filter holding just the Change's two years goes with it. (Left to the compiler's repair round, Gemma kept the Change and lost the
   years.)
4. **A second look at "every year".** Year in "by" with no Year filter shows every year (11, 1999-00 to 2024-25). That is right
   for *"over time"* but wrong when the question named some years, a filter Gemma sometimes left out
   (*"SC, ST, OBC in rural and urban India in 2011-12, 2017-18, 2023-24"*). So the model is told how many
   years that shows and asked to add the years if the question named any, or answer as before. It is the
   model that re-reads the question; nothing matches keywords. It costs one more call on trend questions.
   (Making each "by" entry carry its own values instead was tried: Gemma then often left "by" empty,
   40 / 52.)
5. **The compiler is the judge.** If it rejects the spec, the model gets the reason and one chance to fix
   it. Whatever comes back is shown in the slots, so the person sees exactly what was understood and can
   change it. If the question can't be answered (*"average wages by state"*), `show` comes back empty
   with a note, and nothing is run.

**What the model receives:** the question typed, the field list, the allowed values and the examples.
**No data rows.**

#### Local LLM or Claude: two interchangeable backends

| | Ollama (default) | Claude |
|---|---|---|
| Setting | `RAI_ASK_PROVIDER=ollama`, `RAI_ASK_MODEL=gemma4:26b` | `RAI_ASK_PROVIDER=claude`, `RAI_ASK_MODEL=claude-opus-5-5` |
| Where it runs | This machine (`/api/chat` on localhost:11434) | Anthropic API |
| Needs | Ollama + `ollama pull gemma4:26b` (about 18 GB) | `anthropic` SDK + API key, in `.env` (git-ignored; copy `.env.example`) or the environment |
| Constrained output | `format: <JSON schema>`, temperature 0, thinking off | `output_config.format` JSON schema, effort low |
| Other | model stays loaded 30 min | prompt caching; server-side fallback on a declined request |

Both implement one method, `complete(system, schema, messages) → (text, stop, assistant_turn)`. The
schema, prompt, parser, compiler check and repair round are shared. When the backend is not available,
the Ask box says exactly what to do (start Ollama, pull the model, set a key), and the rest of the app
works as before.

#### How well it works

`query_builder/tools/eval_ask.py` runs 71 test questions, each with a check on the returned spec (right
numbers, categories, filters, calculation). 20 questions were used while writing the prompt; 51 were
written afterwards. With `--write` it saves [Tested_questions.md](Tested_questions.md), every question with what the model turned it into, and `static/tested_questions.json`, the questions that passed, which the Ask box offers as a *tested question* list to start from.

| Model | Correct | Time per question (M3 Max, 64 GB) |
|---|---|---|
| `gemma4:26b` (default) | 71 / 71 | about 2 s; 3-5 s for a trend (second look); 10-20 s for the first, while the model loads |
| `gemma4:31b` | 19 / 20 | about 13 s |

The 26b model is a mixture of experts, so it is much faster, and it was at least as accurate. The 31b
model's one miss was a reply whose note said it had filtered to "SC women in rural areas" when it had
applied no filters. Showing the filled-in slots, not just the note, is what catches this kind of error.

### 3.7 Results: table, SQL, charts and maps

- **Table** of the numbers, with **Download CSV**. Click a column header to sort. Each category column
  has a **filter** button (funnel): pick values, e.g. State: Uttar Pradesh and Bihar, to show only those
  rows. It opens the same picker as the chip in "by", so the filter becomes part of the question: the
  sentence, the SQL, the chart, the map, saved questions and links all follow it.
- **Show SQL** (top right of the question) opens the SQL built from the question, highlighted, updating
  as you drag, with a Copy button. The SQL shown is exactly what ran.
- **Charts** (Vega-Lite, stored locally so the app works offline):
  - KPI tiles when nothing splits the rows.
  - Bar charts, coloured by category when there are 8 bars or fewer, and light to dark by value above that,
    with a **Colours** control.
  - Line charts when Year is in "by", bar charts otherwise; a scatter plot of two numbers when picked.
  - With up to 4 categories in "by", every row keeps its own bar or line: bars are coloured by the category
    with the fewest values and the others are combined on the axis (*2011-12 · SC · Rural*); lines are named
    by their combined categories (*SC · Women*), and past 8 lines one category is drawn dashed.
  - Changes use a blue–red scale centred on zero. A category with only one value picked acts as a filter
    and isn't used for colour.
  - Line charts put years on a real time scale (x = the survey's start year, labelled *2011-12*), so the
    gaps between the early surveys show. **Trend line** adds a least-squares fit per line, worked out in
    the browser, with the slope per year and R² in a note; on by default for a single line.
  - Scatter plots get one trend line with its slope ("for each 1 point more X, Y is on average 1.11 lower"),
    R² and the number of points, labels on the extremes of each axis, and a reminder that a fit across
    states is an association, not a cause.
  - Counts are shown in lakh and crore on axes, bar labels and tooltips; **Download PNG** exports the chart.
- **Maps of India**, for questions split by State or Region:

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

## 4. Design considerations

These are the decisions that shaped the system, and why we made them.

### 4.1 The data is full of traps for plain SQL

| Trap | What goes wrong | How the design handles it |
|---|---|---|
| **Pre-aggregated totals.** Every category has an "All" row next to its values. | `SUM` over a table counts every person several times. | Every category not used in the question is **fixed to its total row**; a category used in "by" **excludes** its total row. The compiler applies this automatically. |
| **Rates can't be added.** LFPR, WPR, UR and the shares are ratios. | Averaging rates across states or groups gives wrong answers. | Measures are defined as **formulas over counts** (`100 * sum(unemployed) / sum(labour_force)`). Combining SC + ST, or adding up a region's states, recomputes the rate. |
| **Age bands overlap.** 15+, 15-29, 15-59, 15-64, All. | Summing across age bands double-counts. | Only one band is used unless Age group is in "by" (default 15+). Share of total is not allowed across age group. |
| **Two sources, different years.** PLFS ends 2023-24; UDISE is 2024-25 only. | A join on year returns nothing; a join on state silently mixes years. | Sources combine only on **State, Area, Region or State / UT**, each side keeping its own filters and its own latest year; a note says the years differ. |
| **State codes are irregular.** Code 25 is two PLFS territories but one UDISE UT; Ladakh (37) exists only in UDISE; code 26 doesn't exist; names are spelt differently. | Wrong joins and missing states. | `dim_state` bridges codes and every source spelling. Cross-source questions join on `state_code`, which merges code 25. The map explains gaps. |
| **Four PLFS tables at different grains.** | Choosing the wrong table either loses a category or scans 460K rows needlessly. | Tables are listed smallest first in the model; the compiler **picks the smallest table that holds every category needed**. |
| **Survey method changed in 2017-18** (EUS → PLFS), and states were split in 2000 and 2014. | Long-run changes are not like-for-like. | Change calculations add **warnings** from `rules.calculations.change.notes` when a comparison reaches back that far. |

### 4.2 Principles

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

## 5. Data layer

### 5.1 Understanding the data first

Before building anything we profiled the CSVs (`data_viewer/profile_csvs.py`, standard library only). The
profile covers per-file rows, columns, types, blanks, distinct counts, min/max, top values, key uniqueness
and cross-file value overlap. `build_viewer.py` merges it with relationships and data-quality issues that
were checked by hand, and renders the catalog page with an ER diagram (`docs/RAI_Data_Catalog.html`
and `.md`). The quirks it found (inconsistent column spellings such as `Casual Worers`, code 25 and 37,
blank national codes, two PLFS lineages that differ by a median 0.08% in four years) became the
warehouse's cleaning rules.

### 5.2 The warehouse (`warehouse/build_duckdb.py`)

| Decision | Detail |
|---|---|
| Names | Every table and column is lowercase snake_case (`Workforce Particpation Rate (WPR)` → `wpr`) |
| National rows | `state_code = 0`, `state_name = 'India'` |
| Totals | Every total category is `'All'` (was `Total`, `Persons`, `All Ages`, `All Management`, ...) |
| States | `dim_state`: code, canonical name, PLFS spellings, UDISE spelling, UT flag, `in_plfs`, `in_udise`, `region`, `state_status` |
| Region | India's Zonal Councils: North, Central, East, North East, West, South |
| State / UT | `state_status`: `State` or `Union territory` (2024 status, used for every year) |
| Views | Leaf views (totals removed), headline views, PLFS by state code, UDISE joined 1:1, UDISE by school level (long form), a cross-source view |
| Checks | 37 checks; the build fails on any of them: row counts, unique keys, unmapped states, naming, totals adding up, levels adding up to `'All'`, UDISE tables joining 1:1 |

`sample_queries.sql` and `run_queries.py` hold hand-written reference queries. They taught us which
questions people ask, and they now serve as golden answers for the compiler.

### 5.3 What the app reads

`export_data.py` writes 7 Parquet tables: `dim_state`, the four PLFS tables, `udise_state` and
`udise_state_level`. The two UDISE tables expose the same column names (`enrolment`, `teachers`, `schools`)
so one measure formula works on either. At startup the server opens an in-memory DuckDB with a view over
each Parquet file.

---

## 6. The semantic model

`semantic_model.json` has seven parts:

| Part | Holds | Example |
|---|---|---|
| `rules` | `max_by` (4), condition words, number formats, cross-source join dimensions, calculations | `"cross_source": {"dimensions": {"state": {"key": "state_code"}, "sector": …, "region": …}}` |
| `sources` | Each source and its tables, **smallest first**, with the categories each table holds | `plfs`: `plfs_india`, `plfs_india_education`, `plfs_state`, `plfs_state_education` |
| `measures` | 19 numbers: label, source, unit, format, **SQL formula over counts**, description, phrase | `unemployment_rate`: `100.0 * sum(unemployed) / nullif(sum(labour_force), 0)` |
| `dimensions` | 12 categories: column, sources, total value, default, display order, value labels, wording, lookup | `sex`: total `All`, order `Female, Male`, phrases `women / men` |
| `calculations` (in rules) | `change` (two years), `share` (of a total) and `ratio` (of two numbers), their units, labels and warnings | rates change in points, counts in %, ratios as a difference |
| `map` | Boundary file, key, which categories can be mapped, `max_maps`, `no_data_notes`, attribution | Ladakh: "no separate figure in the labour data" |
| `examples` | 11 starter questions shown on the start screen; also used in the language-model prompt | "Youth unemployment by region, women vs men" |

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

## 7. How a question becomes SQL

This section follows a spec through the compiler. The examples are real: the SQL is what the compiler produces.

### 7.1 The pipeline

```mermaid
flowchart TB
    A["Spec from UI / LLM / link / saved"] --> B["check()<br/>fields exist · values exist · sources compatible<br/>· max 3 in by · conditions use numbers in Show<br/>· calculation rules"]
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

### 7.2 Worked example 1: a single source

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

### 7.3 Worked example 2: a lookup dimension and a calculation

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

### 7.4 Worked example 3: two sources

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

---

## 8. Quality

| Layer | Check |
|---|---|
| Warehouse | 36 build checks; the build fails on any of them |
| Model | `model_check.py` at every server start; refuses to start on errors |
| Compiler | `test_compiler.py`: SQL shape, rules, error messages, availability (no data needed) |
| Model check | `test_model_check.py`: the real model passes; deliberately broken models (bad formula, unknown column, bad map settings, ...) are caught |
| Golden | `test_golden.py`: compiled questions match published figures and `sample_queries.sql`; calculations (shares add to 100, levels add to totals); map lookup |
| Library, Ask | `test_saved.py`; `test_ask.py` with stand-ins for Ollama and Claude (no network, model, key or SDK) |
| Typed questions | `tools/eval_ask.py`: accuracy and speed on 71 questions in 9 groups (one per table, across tables, State / UT, trends, changes, maps); see [Tested_questions.md](Tested_questions.md) against a real local model |
| UI | Driven in headless Chrome over the DevTools protocol during development: drag and drop, calculations, maps, saved questions, Ask; screenshots in light and dark mode and at phone width |
| CI | GitHub Actions on Python 3.11 runs the 90 tests that don't need the data, and checks that `app.js` parses |

---

## 9. Limitations and next steps

| Area | Today | Possible next step |
|---|---|---|
| Deployment | Listens on 127.0.0.1 only; no login | Containerise; add authentication before any shared deployment |
| Saved questions | No owners or permissions; anyone can delete any | Per-user ownership, or keep them in git and review changes |
| Change over time | Two years at a time (Year in "by" for a trend) | Multi-year change, compound growth |
| Typed questions | 71-question eval; accuracy on unusual phrasing unknown | Grow the eval from real questions people ask; log rejected answers (locally) to improve the prompt |
| Maps | States only; Ladakh blank for labour data | District boundaries if district data arrives |
| Data | 7 CSVs, two sources | New sources need a model entry and, for cross-source use, a shared key in `rules.cross_source` |

---

## 10. Glossary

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
| **Cross-source** | A question with labour and school numbers, joined on State, Area, Region or State / UT |
