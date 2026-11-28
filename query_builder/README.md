# Responsible AI Question Builder (prototype)

A drag-and-drop way to ask questions of the RAI data without writing SQL.
It runs in your browser, with a small Python server on your laptop.

## Start it

```sh
cd RAI
.venv/bin/python query_builder/server.py
```

Your browser opens at http://127.0.0.1:8765. If that port is busy, the server uses the next free one
and prints the address. Stop it with Ctrl+C.

To type questions in plain English (optional), the server uses a local model through
[Ollama](https://ollama.com), Gemma 4 by default. It's free, works offline, and nothing leaves your machine.
Install Ollama, then once:

```sh
ollama pull gemma4:26b           # about 18 GB
.venv/bin/python query_builder/server.py
```

To use Claude instead, install the Anthropic SDK and give the server an API key:

```sh
.venv/bin/pip install -r requirements-ai.txt
cp .env.example .env             # then edit .env: RAI_ASK_PROVIDER=claude and ANTHROPIC_API_KEY=sk-ant-...
.venv/bin/python query_builder/server.py
```

Instead of a key you can sign in once with Anthropic's `ant` tool (`brew install anthropics/tap/ant`, then
`ant auth login`); the SDK uses that sign-in. Keep `RAI_ASK_PROVIDER=claude` in `.env` and leave
`ANTHROPIC_API_KEY` empty, since a key, when set, is used instead of the sign-in. `ant auth status` shows
which one is active.

The server reads `.env` from the project folder at start-up and prints the names of the settings it found
(never the values). `.env` is in `.gitignore`, so the key is never committed. Environment variables work too,
and win over `.env`: `RAI_ASK_PROVIDER=claude ANTHROPIC_API_KEY=... .venv/bin/python query_builder/server.py`.

Claude answers with `claude-opus-5-5` by default (`RAI_ASK_MODEL` picks another). The test questions have been
scored with Gemma only; to score Claude, see *How well it works* below (the run is billed).

The first time only (or after rebuilding `warehouse/rai.duckdb`), export the data the app reads:

```sh
.venv/bin/python query_builder/export_data.py
```

## How to use it

The **How to** tab in the app header is a beginner's guide: the three slots, five steps, and ten recipes
(map, trend line, women vs men, change between years, conditions, top 10, share, ratio, counts, labour and
schools together), each with a **Try it** button that builds the question. Its recipes are checked by the tests.

| Slot | Drop | Meaning |
|---|---|---|
| **Show** | numbers (#) | what to measure, e.g. Unemployment rate |
| **by** | categories (≡) | one row per value, e.g. State, Year, Sex (up to 4) |
| **for** | categories or numbers | a category becomes a filter (pick values); a number becomes a condition such as "more than 10" |

- **Ask in plain English** (top of the builder): type a question such as *"youth unemployment by region,
  women vs men"* and press Ask. The model (Gemma, or Claude) fills in the slots below, and the question is
  then built and checked exactly like a dragged one, so you can see and change every part of it. The model
  never writes SQL: it can only pick fields and values from `semantic_model.json`, and the compiler checks
  what it picks. If the compiler rejects it, the model is told why and gets one chance to fix it. A note under
  the box says what it assumed.
- Click a field to add it to the obvious slot, or drag it. **+ Add** does the same from the keyboard.
- Click a chip to change its values; × removes it. Drag a chip from "by" to "for" to turn it into a filter.
- **Your question** at the top writes out what you've built in plain English, e.g. *"What was the
  unemployment rate among women aged 15 and over with a graduate degree or higher in 2023-24, for each
  state? Top 10, highest unemployment rate first."* Numbers, breakdowns and your filters are highlighted.
  Parts with a dotted underline were filled in for you (latest year, default age band, all of India);
  hover them to see how to change them. The wording for each field lives in `semantic_model.json`
  (`phrase`, `by_phrase`, `phrases`). The same sentence is added as a comment at the top of the SQL tab.
- The labour numbers include every count in the tables (population, labour force, workers, unemployed,
  non-workers, self-employed, regular wage and casual workers). The self-employed, regular wage and casual
  labour **shares** are % of workers. For a group as a % of everyone, use Calculate → Ratio, e.g.
  Self-employed people ÷ Population, as a %.
- Greyed-out fields can't be combined with the current question. Hover a field to see why.
- **Show SQL** (top right of the question) opens the SQL built from your question, highlighted and
  updating as you drag, with a Copy button. The choice is remembered.
- **Calculate** (under the slots) works something out from the numbers in Show:
  - **Change between years** compares two years side by side, e.g. *"How did labour force participation
    among women change between 2017-18 and 2023-24, for each state?"*. Rates change in percentage points,
    counts in %. The table shows both years and the change; the chart shows the change, with rises in blue
    and falls in red. Labour data only: the school data has one year.
  - **Share of total** shows each row as a % of the total across one category, e.g. each school
    management's share of enrolment. With State also in "by", shares are within each state. Picking
    values (e.g. only Private Unaided) chooses which rows to show; the shares are still of the full total.
    Counts only, and not across Age group (the bands overlap) or Year. Each number is divided by its own
    total, and the column says which: *Self-employed people: % of the India total* is a state's self-employed
    people as a % of India's self-employed people, not of India's population.
  - **Ratio** divides one number in Show by another, as a ratio or a %, e.g. *"the ratio of casual workers to
    regular wage workers, for each state"* (drag both into Show, then Calculate → Ratio). It's worked out from
    the totals, so it stays exact for regions and combined values. Any two numbers work, including rates and
    numbers from both sources. Both figures come from the same row, and the column says so: *Self-employed
    people as % of Population (same state)* is Uttar Pradesh's self-employed ÷ Uttar Pradesh's population.
  - A condition then applies to the calculated number, e.g. "change more than 2 points", "share at least 20%"
    or "ratio more than 1".
- **Map** (chart type) colours India's states by the number when State or Region splits the rows. With
  Region, each state takes its region's value. A change uses the blue–red scale. One more category with up
  to 6 values (`map.max_maps`), such as Sex, Area or Education, gives one map per value, side by side and on
  the same colour scale so colours compare across maps. With Year, pick up to 6 years. States with no figure
  have a dashed outline; the note under the map says why where the model knows (`map.no_data_notes`: Ladakh
  has no separate figure in the labour data). Hover a state for its value.
- Sort, Show top N and the chart type are under the slots. Results update immediately.
- Bar charts are coloured by category when there are 8 bars or fewer (a category with 8 or fewer values,
  like school management, keeps the same colour per value), and light-to-dark by value when there are
  more (e.g. all 36 states). Change it with **Colours** above the chart. Categories with only one value
  picked (e.g. Sex: Women) act as filters and aren't used to colour the chart.
- With several categories in **by** (up to 4), a bar chart colours by the one with the fewest values and
  puts the others together on the axis (*2011-12 · SC · Rural*); a line chart names each line by its
  categories (*SC · Women*) and, past 8 lines, draws one category dashed (Women solid, Men dashed).
- **Trends over years** (Year in **by**, e.g. the employment rate in Uttar Pradesh): the years sit at their
  real distances (1999-00 to 2004-05 is five years, 2017-18 to 2018-19 one). Tick **Trend line** for a
  dashed straight-line fit per line; the note under the chart gives the slope (e.g. *−0.37 points a year*)
  and how well a straight line fits (R²). It is on by default when there is one line.
- **Scatter** (pick it for two numbers): a dashed trend line with its slope and R² in the note, labels on
  the outlying points (every point when there are 20 or fewer), and hover for the rest. The note says it
  is an association, not a cause.
- Counts on chart axes and in tooltips are in lakh and crore (*20 L*, *1.5 Cr*, *5,32,19,990*), as in
  the table. **Download PNG** saves the chart as an image, in the current light or dark theme.
- The field library is colour-coded by source (teal: labour market, amber: schools); each group folds
  away, and a search opens them all.
- **Save** (top right) names the current question and adds it to the shared library; **Saved** lists them, opens
  one or deletes it, and the start screen shows them above the examples. They're kept in
  `query_builder/saved_questions.json`, so everyone using this server sees the same list, and you can commit
  the file to share it. Each is re-checked against the model when listed; one that no longer runs is marked
  "needs fixing" with the reason.
- **Table** shows the numbers. Click a header to sort. The funnel on a category column (State, Sex, …) picks
  which values to show, e.g. only Uttar Pradesh and Bihar. It's the same picker as the chip in "by", so the
  sentence, SQL, chart and map follow it. **SQL** shows the query that ran, and **Copy link** saves the question as a URL.
  You can also undo (Ctrl/Cmd+Z), redo, and download a CSV.

## What it does for you

The data has traps that are easy to fall into with plain SQL. The compiler handles them:

- Categories you don't use are fixed to their **total** row, so nothing is counted twice.
- Rates are **recalculated from counts** when several values are combined (e.g. SC + ST).
- Age bands overlap, so only one age band is used unless Age group is in "by". Year defaults to the latest.
- The right table is **picked automatically** from the four PLFS tables.
- **Region** (North, Central, East, North East, West, South, following India's Zonal Councils) is joined
  from the State table at query time. Counts are added up across each region's states and rates are
  recalculated from them. Region works for labour numbers, school numbers, and comparisons of the two.
- **State / UT** groups the 28 states and the 8 union territories the same way (joined from `dim_state`).
  It uses today's status for every year, so Jammu & Kashmir and Ladakh count as union territories
  throughout. Filter it to Union territory and split by State to see just the UTs.
- **Change between years** warns when a comparison reaches back before 2017-18 (the older EUS survey used a
  different method; Andhra Pradesh then includes Telangana) or to 1999-00 (before Jharkhand, Chhattisgarh
  and Uttarakhand). These notes live in `rules.calculations` in `semantic_model.json`.
- **School level** (Primary, Upper primary, Secondary, Higher secondary) splits the school numbers by the
  school's category, i.e. the highest class it teaches, not the pupils' grade. It comes from a second, long
  table (`udise_state_level`) that's only used when School level is in the question; the levels add up to
  the totals.
- Labour and school numbers can be combined **by State, Area, Region or State / UT only**, each side keeping its own
  filters. Both years are shown, because the sources don't overlap in time.

Each result lists the defaults it used as notes under the title.

## Checks and tests

```sh
.venv/bin/python query_builder/model_check.py   # check semantic_model.json against the data
.venv/bin/python -m pytest                       # 149 tests (99 run without the data)
```

The server runs the model check at startup and won't start if the model has errors: a formula that
fails, a column or value that doesn't exist, a default or display order that doesn't match the data.

- `tests/test_compiler.py` covers SQL shape, the rules, error messages and field availability. It needs no data.
- `tests/test_model_check.py` checks that the model passes and that broken models are caught.
- `tests/test_golden.py` checks that compiled questions match the published figures and the
  hand-written `warehouse/sample_queries.sql`.
- `tests/test_saved.py` covers the saved-question library; `tests/test_ask.py` covers plain-English questions
  with stand-ins for Ollama and the Claude API (no network, no model, no key, no SDK needed).

GitHub Actions (`.github/workflows/tests.yml`) runs the tests on every push. The CSVs aren't in the
repository, so the data tests are skipped there; run the full suite locally.

## Files

| File | Role |
|---|---|
| `semantic_model.json` | The semantic layer: the rules (how sources combine, the 'by' limit, condition words, number formats), every number (formula, unit, description, wording) and category (values, totals, defaults, wording), plus the example questions. Edit this to add fields. |
| `model_check.py` | Checks the model against the data (run by the server at startup) |
| `compiler.py` | Turns the question spec (JSON) into SQL using the model. `check()` is the one place that decides which fields can be combined; the page asks the server instead of repeating the rules |
| `server.py` | Local web server: `/api/model`, `/api/query`, `/api/saved`, `/api/ask`, and the static files |
| `saved.py` | The saved-question library (`saved_questions.json`, written atomically) |
| `ask.py` | Plain-English questions: builds the prompt and JSON schema from the model, calls the model (Ollama or Claude), checks the answer with the compiler |
| `export_data.py` | Writes `data/*.parquet` from `warehouse/rai.duckdb` |
| `static/` | The UI (`index.html`, `app.js`, `app.css`) and the chart libraries (Vega-Lite), stored locally so it works offline |
| `static/geo/india_states.topo.json` | State boundaries for the map (36 states and UTs, keyed by `state_code`). From the [DataMeet India community](https://github.com/datameet/maps) `States/Admin2` (CC BY 4.0), simplified to 2% with mapshaper; see below |

A question is stored as JSON, for example:

```json
{"show": ["lfpr"], "by": ["state"], "filters": {"sex": ["Female"]},
 "conditions": [], "sort": {"field": "lfpr", "dir": "desc"}, "top": 10}
```

With a calculation: `"calc": {"type": "change", "from": "2017-18", "to": "2023-24"}`,
`"calc": {"type": "share", "across": "management"}` or
`"calc": {"type": "ratio", "of": "casual_workers", "to": "regular_workers", "as": "ratio"}` (or `"percent"`).

### Plain-English questions: models, what is sent, and settings

The model receives the question you typed, plus the field list from `semantic_model.json` (names,
descriptions, allowed values) and the example questions. **No data rows are sent.** Each question is one
request, or two when the compiler rejects the first answer.

- **Ollama (default).** Everything stays on your machine. The answer is constrained to the same JSON schema,
  at temperature 0 and with thinking off. The first question after a while loads the model into memory
  (10-20 s); after that, about 2 s per question on an M3 Max. The model stays loaded for 30 minutes.
- **Claude.** The question and field list go to the Anthropic API. The field list is cached between
  requests. If a request is declined by Claude's safety checks, the API retries it on Anthropic's
  recommended fallback model (`fallbacks: "default"`).

| Setting | Default | |
|---|---|---|
| `RAI_ASK_PROVIDER` | `ollama` | or `claude` |
| `RAI_ASK_MODEL` | `gemma4:26b` (Ollama), `claude-opus-5-5` (Claude) | any model in `ollama list` works, if it handles JSON output well |
| `RAI_OLLAMA_URL` | `http://127.0.0.1:11434` | |
| `ANTHROPIC_API_KEY` | none | Claude only; put it in `.env` (or the environment, or a profile from `ant auth login`) |
| `RAI_ASK_EFFORT` | `low` | Claude only |

How the Gemma models did on 71 test questions (20 used while writing the prompt, 51 added later: one per table, across tables, State / UT, trends over the years, change between two years, and maps), on an M3 Max
with 64 GB:

| Model | Correct | Time per question |
|---|---|---|
| `gemma4:26b` (default) | 71 / 71 | about 2 s (3-5 s for a trend, which gets a second look) |
| `gemma4:31b` | 19 / 20 (before the last prompt fix) | about 13 s |

The 26b model is a mixture of experts, so it is much faster than the 31b, and it was at least as accurate. To score
a model yourself, e.g. after editing the prompt or the model: `.venv/bin/python query_builder/tools/eval_ask.py gemma4:26b`.
Add `--write` to refresh [docs/Tested_questions.md](../docs/Tested_questions.md) (every test question and what the model
turned it into) and the Ask box's **tested question** list (`static/tested_questions.json`: the questions that passed,
grouped by topic). Picking one from that list fills the box, to ask as it is or to change into a similar question.
To score Claude, pass a Claude model id: `.venv/bin/python query_builder/tools/eval_ask.py claude-opus-5-5`
(needs `ANTHROPIC_API_KEY`, in `.env` or the environment; about 71 short, billed requests).

If Ollama isn't running, or the model isn't pulled, the Ask box says so and the rest of the app works as
before. The same goes for Claude without the SDK or a key.

### The map file

Rebuilt from DataMeet's shapefile with [mapshaper](https://github.com/mbloch/mapshaper) (`npm i mapshaper`):

```sh
mapshaper Admin2.shp -require query_builder/tools/map_state_codes.js alias=C -each 'state_code = C[ST_NM]; delete ST_NM' \
  -simplify 2% keep-shapes -filter-slivers -rename-layers states \
  -o format=topojson quantization=10000 india_states.topo.json
```

where `tools/map_state_codes.js` maps each `ST_NM` to the `state_code` used in `dim_state`. The model check confirms every
state has a shape. Attribution is shown under the map, as CC BY 4.0 requires.

## Not in the prototype yet

- Change over more than two years at once (use Year in "by" for a trend)
- Saved questions have no owners or permissions: anyone using the server can delete any of them
- Deployment: the server only listens on your own machine (127.0.0.1) and has no login
