# RAI Question Builder (prototype)

A drag-and-drop way to ask questions of the RAI data without writing SQL.
It runs in your browser, with a small Python server on your laptop.

## Start it

```sh
cd RAI
.venv/bin/python query_builder/server.py
```

Your browser opens at http://127.0.0.1:8765. If that port is busy, the server uses the next free one
and prints the address. Stop it with Ctrl+C.

The first time only (or after rebuilding `warehouse/rai.duckdb`), export the data the app reads:

```sh
.venv/bin/python query_builder/export_data.py
```

## How to use it

| Slot | Drop | Meaning |
|---|---|---|
| **Show** | numbers (#) | what to measure, e.g. Unemployment rate |
| **by** | categories (≡) | one row per value, e.g. State, Year, Sex (up to 3) |
| **for** | categories or numbers | a category becomes a filter (pick values); a number becomes a condition such as "more than 10" |

- Click a field to add it to the obvious slot, or drag it. **+ Add** does the same from the keyboard.
- Click a chip to change its values; × removes it. Drag a chip from "by" to "for" to turn it into a filter.
- **Your question** at the top writes out what you've built in plain English, e.g. *"What was the
  unemployment rate among women aged 15 and over with a graduate degree or higher in 2023-24, for each
  state? Top 10, highest unemployment rate first."* Numbers, breakdowns and your filters are highlighted.
  Parts with a dotted underline were filled in for you (latest year, default age band, all of India);
  hover them to see how to change them. The wording for each field lives in `semantic_model.json`
  (`phrase`, `by_phrase`, `phrases`). The same sentence is added as a comment at the top of the SQL tab.
- Greyed-out fields can't be combined with the current question. Hover a field to see why.
- Sort, Show top N and the chart type are under the slots. Results update immediately.
- **Table** shows the numbers, **SQL** shows the query that ran, and **Copy link** saves the question as a URL.
  You can also undo (Ctrl/Cmd+Z), redo, and download a CSV.

## What it does for you

The data has traps that are easy to fall into with plain SQL. The compiler handles them:

- Categories you don't use are fixed to their **total** row, so nothing is counted twice.
- Rates are **recalculated from counts** when several values are combined (e.g. SC + ST).
- Age bands overlap, so only one age band is used unless Age group is in "by". Year defaults to the latest.
- The right table is **picked automatically** from the four PLFS tables.
- Labour and school numbers can be combined **by State or Area only**, each side keeping its own
  filters. Both years are shown, because the sources don't overlap in time.

Each result lists the defaults it used as notes under the title.

## Files

| File | Role |
|---|---|
| `semantic_model.json` | The semantic layer: every number (formula, unit, description) and category (values, totals, defaults), plus the example questions. Edit this to add fields. |
| `compiler.py` | Turns the question spec (JSON) into SQL using the model |
| `server.py` | Local web server: `/api/model`, `/api/query`, and the static files |
| `export_data.py` | Writes `data/*.parquet` from `warehouse/rai.duckdb` |
| `static/` | The UI (`index.html`, `app.js`, `app.css`) and the chart libraries (Vega-Lite), stored locally so it works offline |

A question is stored as JSON, for example:

```json
{"show": ["lfpr"], "by": ["state"], "filters": {"sex": ["Female"]},
 "conditions": [], "sort": {"field": "lfpr", "dir": "desc"}, "top": 10}
```

## Not in the prototype yet

- Automated tests comparing compiled questions with `warehouse/sample_queries.sql` (phase 1 of the plan)
- Calculated fields (change between years, % share), the India map, saved question library
- Typing a question in plain English
- Deployment: the server only listens on your own machine (127.0.0.1) and has no login
