# RAI data: catalog, DuckDB warehouse and question builder

Indian labour-market (PLFS, 1999-00 to 2023-24) and school (UDISE+, 2024-25) statistics,
with tools to understand, clean, query and explore them without writing SQL.

| Folder | What it is |
|---|---|
| `processed/` | The 7 source CSVs (pre-aggregated tables, about 562K rows). **Not in the repo**; add them locally (see below) |
| `data_viewer/` | Profiles the CSVs and builds the data catalog page (columns, types, ER diagram, data-quality notes) |
| `docs/` | The catalog as Markdown and as a standalone HTML page, and [`Architecture_and_Design.md`](docs/Architecture_and_Design.md): how the Responsible AI Question Builder works, the design decisions, and the history of each change |
| `warehouse/` | Cleans the CSVs (lowercase snake_case names, a State bridge table, 'All' totals) into DuckDB, with views, checks and sample queries |
| `query_builder/` | Drag-and-drop question builder prototype: browser UI, semantic model, JSON-to-SQL compiler, local server |

## Data

The CSV files are not committed. Before running anything, copy these 7 files into `processed/`:

```
EUS_PLFS_Labour_Market_Indicators.csv    PLFS_Education.csv
PLFSData_State.csv                       PLFSData_State_Education.csv
Enrollmentstatemanagfementtype.csv       Teachersstatemanagfementtype.csv
schoolstatemanagfementtype.csv
```

`warehouse/ref/state_name_map.csv` is also not committed; `build_duckdb.py` writes it.

## Quick start

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt

.venv/bin/python warehouse/build_duckdb.py        # build warehouse/rai.duckdb (~3 s, runs 36 checks)
.venv/bin/python query_builder/export_data.py     # export Parquet files for the app
.venv/bin/python query_builder/server.py          # open the question builder at http://127.0.0.1:8765
```

Open `docs/RAI_Data_Catalog.html` in a browser for the data catalog.

Optional, to type questions in plain English: install [Ollama](https://ollama.com) and run
`ollama pull gemma4:26b`. It runs on your machine, with no API key. Claude can be used instead
(see `query_builder/README.md`).

Tests: `.venv/bin/pip install -r requirements-dev.txt` once, then `.venv/bin/python -m pytest`.
Each folder's README has the details.

## Rebuilding the catalog

```sh
cd data_viewer
python3 profile_csvs.py ../processed profile.json
python3 build_viewer.py profile.json index.html
python3 build_docs.py profile.json index.html ../docs
```
