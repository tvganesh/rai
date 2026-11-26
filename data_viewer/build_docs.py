#!/usr/bin/env python3
"""Write offline copies of the data catalog: a Markdown document and a standalone HTML page.

Usage: python3 build_docs.py profile.json index.html ../docs
  -> ../docs/RAI_Data_Catalog.md   (static document, Mermaid ER diagram)
  -> ../docs/RAI_Data_Catalog.html (the interactive viewer as a self-contained file)
"""
import json, os, sys
from build_viewer import FILES, RELATIONS, ISSUES, SOURCES, NOTES_BY_COL, slim, shared_matrix
import datetime

ENTITY = {
    "PLFSData_State_Education.csv": "PLFS_STATE_EDUCATION",
    "PLFSData_State.csv": "PLFS_STATE",
    "PLFS_Education.csv": "PLFS_INDIA_EDUCATION",
    "EUS_PLFS_Labour_Market_Indicators.csv": "PLFS_INDIA",
    "Enrollmentstatemanagfementtype.csv": "UDISE_ENROLMENT",
    "Teachersstatemanagfementtype.csv": "UDISE_TEACHERS",
    "schoolstatemanagfementtype.csv": "UDISE_SCHOOLS",
}
TYPE = {"string": "string", "integer": "int", "float": "float", "empty": "string"}


def human_bytes(b):
    return f"{b / 1048576:.1f} MB" if b >= 1e6 else f"{b / 1024:.0f} KB"


def compact(n):
    if n is None:
        return "–"
    a = abs(n)
    if a >= 1e9: return f"{n / 1e9:.2f}B"
    if a >= 1e6: return f"{n / 1e6:.1f}M"
    if a >= 1e4: return f"{n / 1e3:.1f}K"
    return f"{n:,.0f}" if float(n).is_integer() else f"{n:.2f}"


def md_escape(s):
    return str(s).replace("|", "\\|")


def year_span(f):
    y = f["years"]
    if not y: return "–"
    return y[0] if len(y) == 1 else f"{y[0]} → {y[-1]} ({len(y)} rounds)"


def build_md(files, shared, generated):
    by = {f["file"]: f for f in files}
    total_rows = sum(f["rows"] for f in files)
    total_bytes = sum(f["bytes"] for f in files)
    L = []
    w = L.append
    w("# RAI Data Catalog\n")
    w(f"High-level view of every CSV in `RAI/processed/`: what each file holds, its columns and types, "
      f"how big it is, and how the tables connect. Profiled {generated}.\n")
    w(f"**{len(files)} CSV files · {total_rows:,} rows · {human_bytes(total_bytes)} · "
      f"{sum(f['n_cols'] for f in files)} columns · {len(SOURCES)} sources**\n")
    w("| Source | Description |\n|---|---|")
    for k, v in SOURCES.items():
        w(f"| **{k}** | {v} |")
    w("")
    w("## Contents\n\n1. [Files](#files)\n2. [Entity–relationship diagram](#entityrelationship-diagram)\n"
      "3. [Relationships](#relationships)\n4. [Shared keys](#shared-keys)\n5. [Data quality notes](#data-quality-notes)\n"
      "6. [Plan](#plan)\n7. [Column profiles](#column-profiles)\n")

    w("## Files\n")
    w("Every file is a pre-aggregated table of counts, not individual records.\n")
    w("| Table | File | Source | Grain (one row per…) | Rows | Cols | Size | Years |")
    w("|---|---|---|---|--:|--:|--:|---|")
    for f in files:
        w(f"| **{f['short']}** | `{f['file']}` | {f['source']} | {f['scope']} | {f['rows']:,} | {f['n_cols']} | "
          f"{human_bytes(f['bytes'])} | {year_span(f)} |")
    w("")

    w("## Entity–relationship diagram\n")
    w("No table has a single ID column; each is keyed by a combination of dimensions (PK below marks the "
      "composite key). The PLFS tables are slices of one another, the three UDISE tables share an identical key, "
      "and the two sources meet only through `State_Code`, so a small State bridge table is proposed.\n")
    w("```mermaid\nerDiagram")
    w("    STATE_BRIDGE {\n        int State_Code PK\n        string plfs_state_name\n        string udise_state_name\n    }")
    for f in files:
        ent = ENTITY[f["file"]]
        cols = {c["name"]: c for c in f["columns"]}
        w(f"    {ent} {{")
        for g in f["grain"]:
            key = "PK, FK" if g == "State_Code" else "PK"
            w(f"        {TYPE[cols[g]['dtype']]} {g} {key}")
        meas = sum(1 for c in f["columns"] if c["role"] == "measure")
        w(f"        float measures \"{meas} measure columns, {f['rows']:,} rows\"")
        w("    }")
    for r in RELATIONS:
        a, b = ENTITY[r["a"]], ENTITY[r["b"]]
        if r["kind"] == "slice":
            approx = "" if r["exact"] else " (approx)"
            w(f"    {a} ||--o| {b} : \"slice {r['label']}{approx}\"")
        else:
            w(f"    {a} ||--|| {b} : \"same key\"")
    for f in files:
        if "State_Code" in f["grain"]:
            w(f"    STATE_BRIDGE ||--o{{ {ENTITY[f['file']]} : \"State_Code\"")
    w("```\n")
    w("Reading the diagram: `||--o|` means the child is the parent filtered to a total (`State = 'All'` or "
      "`education = 'All'`); `||--||` means identical keys; `||--o{` is many-to-one on `State_Code`.\n")

    w("## Relationships\n")
    w("| Relationship | Agreement | Evidence |\n|---|---|---|")
    for r in RELATIONS:
        a, b = by[r["a"]], by[r["b"]]
        rel = (f"{b['short']} = {a['short']} where `{r['label']}`" if r["kind"] == "slice"
               else f"{a['short']} ↔ {b['short']} (one-to-one)")
        w(f"| {rel} | {'exact' if r['exact'] else '≈ close'} | {r['note']} |")
    w("| PLFS ↔ UDISE via `State_Code` (+ `sector`) | needs bridge | State names never match and Year has no overlap |")
    w("")

    w("## Shared keys\n")
    w("Columns appearing in more than one file, with distinct values per file. **Match** = same values everywhere; "
      "**Split** = values agree within a source but not across PLFS and UDISE; **Partial** = mostly overlapping.\n")
    w("| Column | " + " | ".join(f"{f['source']} {f['short']}" for f in files) + " | Status | What it means |")
    w("|---|" + "--:|" * len(files) + "---|---|")
    for s in shared:
        cells = []
        for f in files:
            c = next((c for c in f["columns"] if c["name"] == s["column"]), None)
            cells.append(f"{c['distinct']:,}" if c else "·")
        w(f"| `{s['column']}` | " + " | ".join(cells) + f" | {s['status'].title()} | {md_escape(s['note'])} |")
    w("")

    w("## Data quality notes\n")
    sev = {"high": "High", "med": "Medium", "low": "Low"}
    for i in ISSUES:
        w(f"- **[{sev[i['sev']]}] {i['title']}.** {i['body']}")
    w("")

    w("## Plan\n")
    plan = [
        ("Done", "Profile every CSV", "`profile_csvs.py` streams each file (stdlib only): rows, types, blanks, distinct values, min/max/mean, top values, key uniqueness."),
        ("Done", "Detect relationships", "Compare value sets of shared columns across files, then check row by row which tables are slices of others."),
        ("Done", "Render the viewer", "`build_viewer.py` renders the interactive page; `build_docs.py` writes this document and the standalone HTML."),
        ("Done", "Build the State bridge table", "`dim_state`: one row per state_code (0 = India) with the canonical name and both source spellings. Code 25 stays split into Daman & Diu and Dadra & Nagar Haveli in PLFS; Ladakh (37) is UDISE only."),
        ("Done", "Clean column names", "Every table and column name is lowercase snake_case, one name per measure (`casual_workers`); pandas index and constant country columns dropped; every total labelled `'All'`."),
        ("Done", "Load into DuckDB", "`warehouse/rai.duckdb`: 9 tables and 7 views (total-free `_leaf` views and a PLFS × UDISE state view). `warehouse/build_duckdb.py` rebuilds it and runs 34 checks. Schema and column mapping: `warehouse/README.md`."),
    ]
    for n, (status, title, body) in enumerate(plan, 1):
        w(f"{n}. **{title}** ({status}). {body}")
    w("")

    w("## Column profiles\n")
    w("*Dimension* = a category the rows are broken down by; *measure* = a number. Type is inferred from every value.\n")
    for f in files:
        w(f"### {f['source']} · {f['short']}\n")
        w(f"`{f['file']}` · {f['rows']:,} rows · {f['n_cols']} columns · {human_bytes(f['bytes'])} · {year_span(f)}\n")
        w(f"{f['desc']}\n")
        w("Row key: " + ", ".join(f"`{g}`" for g in f["grain"]) +
          (" (unique per row)" if f["grain_unique"] else " (**has duplicates**)") + "\n")
        w("| # | Column | Type | Role | Blank | Distinct | Values / range |")
        w("|--:|---|---|---|--:|--:|---|")
        for i, c in enumerate(f["columns"], 1):
            if c["role"] == "dimension" and c.get("top"):
                n = c.get("n_values") or c["distinct"]
                shown = [v for v, _ in c["top"][: (12 if n <= 12 else 8)]]
                vals = ", ".join(f"`{md_escape(v)}`" for v in shown) + (f" +{n - len(shown)} more" if n > len(shown) else "")
            elif c.get("min") is not None:
                vals = f"{compact(c['min'])} – {compact(c['max'])} (mean {compact(c['mean'])})"
            else:
                vals = "–"
            distinct = "20K+" if c["distinct_capped"] else f"{c['distinct']:,}"
            w(f"| {i} | `{md_escape(c['name'])}` | {c['dtype']} | {c['role']} | {c['nulls']:,} | {distinct} | {vals} |")
        w("")
    w(f"---\nGenerated {generated} by `data_viewer/build_docs.py`. Counts are survey-weighted estimates and published totals, not raw records.")
    return "\n".join(L) + "\n"


def build_html(index_html):
    head, sep, body = index_html.partition('<header class="top">')
    return ("<!doctype html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1, viewport-fit=cover\">\n"
            + head.replace('<meta name="claude:viewport-fit-sides" content="cover">\n', "")
            + "</head>\n<body>\n" + sep + body + "\n</body>\n</html>\n")


def main(profile_path, index_path, out_dir):
    profile = json.load(open(profile_path))
    order = list(FILES)
    files = sorted((slim(p) for p in profile["files"]), key=lambda f: order.index(f["file"]))
    shared = [dict(**m, note=NOTES_BY_COL.get(m["column"], "")) for m in shared_matrix(profile)]
    os.makedirs(out_dir, exist_ok=True)
    md = build_md(files, shared, datetime.date.today().isoformat())
    open(os.path.join(out_dir, "RAI_Data_Catalog.md"), "w", encoding="utf-8").write(md)
    html = build_html(open(index_path, encoding="utf-8").read())
    open(os.path.join(out_dir, "RAI_Data_Catalog.html"), "w", encoding="utf-8").write(html)
    print(f"wrote {out_dir}/RAI_Data_Catalog.md ({len(md)//1024} KB) and RAI_Data_Catalog.html ({len(html)//1024} KB)", file=sys.stderr)


if __name__ == "__main__":
    main(*sys.argv[1:4])
