#!/usr/bin/env python3
"""Check semantic_model.json against the data.

Usage (from RAI/):  .venv/bin/python query_builder/model_check.py
The server runs the same check at startup and refuses to start if there are errors.

Errors   = the model is wrong and questions would fail or give wrong answers.
Warnings = something looks odd (e.g. a value missing from a display order) but still works.
"""
import os, sys
import duckdb
from compiler import Compiler, SpecError, discover_values, load_model, lit

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
OPS_ALLOWED = {">", ">=", "<", "<=", "="}
REQUIRED = {
    "dimension": ["label", "column", "sources", "by_phrase", "description"],
    "measure": ["label", "source", "unit", "format", "sql", "phrase", "description"],
}


def open_db(data_dir=DATA):
    if not os.path.isdir(data_dir) or not any(f.endswith(".parquet") for f in os.listdir(data_dir)):
        raise FileNotFoundError(f"No Parquet files in {data_dir}. Run query_builder/export_data.py first.")
    con = duckdb.connect(":memory:")
    for fn in sorted(os.listdir(data_dir)):
        if fn.endswith(".parquet"):
            path = os.path.join(data_dir, fn).replace("'", "''")
            con.execute(f"CREATE VIEW {fn[:-8]} AS SELECT * FROM read_parquet('{path}')")
    return con


def check_model(model, con):
    errors, warnings = [], []
    err, warn = errors.append, warnings.append
    dims, meas, sources = model.get("dimensions", {}), model.get("measures", {}), model.get("sources", {})
    rules = model.get("rules") or {}
    for key in ("max_by", "condition_ops", "formats", "cross_source"):
        if key not in rules:
            err(f"rules.{key} is missing")
    if errors:
        return errors, warnings
    if set(rules["condition_ops"]) - OPS_ALLOWED:
        err(f"rules.condition_ops has unsupported operators: {sorted(set(rules['condition_ops']) - OPS_ALLOWED)}")

    tables = {r[0] for r in con.execute("SELECT table_name FROM information_schema.tables").fetchall()}
    cols = {t: {r[0] for r in con.execute("SELECT column_name FROM information_schema.columns WHERE table_name = ?", [t]).fetchall()}
            for t in tables}

    # sources and tables
    for sid, s in sources.items():
        for key in ("label", "long_label", "tables"):
            if key not in s:
                err(f"source {sid}: missing '{key}'")
        prev = None
        for t in s.get("tables", []):
            name = t["name"]
            if name not in tables:
                err(f"source {sid}: table {name} not found in the data")
                continue
            for d in t["dims"]:
                if d not in dims:
                    err(f"table {name}: unknown dimension {d}")
                elif dims[d]["column"] not in cols[name]:
                    err(f"table {name}: column {dims[d]['column']} (for {d}) not found")
                elif sid not in dims[d]["sources"]:
                    err(f"table {name}: lists {d}, but dimension {d} doesn't list source {sid}")
            if prev is not None and not set(prev) <= set(t["dims"]) and len(t["dims"]) < len(prev):
                warn(f"source {sid}: tables should be listed smallest first ({name} comes after a larger table)")
            prev = t["dims"]

    # dimensions
    for did, d in dims.items():
        for key in REQUIRED["dimension"]:
            if key not in d:
                err(f"dimension {did}: missing '{key}'")
        if "column" not in d:
            continue
        seen_values = set()
        for sid in d.get("sources", []):
            if sid not in sources:
                err(f"dimension {did}: unknown source {sid}")
                continue
            if d.get("lookup"):
                lk = d["lookup"]
                via = lk.get("via")
                if lk.get("table") not in tables:
                    err(f"dimension {did}: lookup table {lk.get('table')} not found")
                    continue
                if not {lk.get("key"), d["column"]} <= cols[lk["table"]]:
                    err(f"dimension {did}: lookup table {lk['table']} needs columns {lk.get('key')} and {d['column']}")
                    continue
                if via not in dims:
                    err(f"dimension {did}: lookup 'via' dimension {via!r} is unknown")
                    continue
                via_tabs = [t["name"] for t in sources[sid]["tables"] if via in t["dims"]]
                if not via_tabs:
                    err(f"dimension {did}: no {sid} table has {via}, which the lookup needs")
                for t in via_tabs:
                    if t in tables and lk["key"] not in cols[t]:
                        err(f"dimension {did}: {t} has no {lk['key']} column for the lookup")
                vals = {r[0] for r in con.execute(f"SELECT DISTINCT {d['column']} FROM {lk['table']} WHERE {d['column']} IS NOT NULL").fetchall()}
                seen_values |= vals
                if d.get("order"):
                    missing = sorted(str(v) for v in vals - set(d["order"]))
                    if missing:
                        warn(f"dimension {did}: values not in 'order' (they sort last): {missing[:5]}")
                continue
            tabs = [t["name"] for t in sources[sid]["tables"] if did in t["dims"]]
            if not tabs:
                err(f"dimension {did}: no {sid} table lists it")
                continue
            t = tabs[-1]
            if t not in tables or d["column"] not in cols.get(t, set()):
                continue
            vals = {r[0] for r in con.execute(f"SELECT DISTINCT {d['column']} FROM {t}").fetchall()}
            seen_values |= vals
            if "total" in d:
                tot = d["total"]
                if "value" in tot and tot["value"] not in vals:
                    err(f"dimension {did}: total value {tot['value']!r} not found in {t}.{d['column']}")
                for key in ("sql",):
                    if key in tot:
                        try:
                            n = con.execute(f"SELECT count(*) FROM {t} WHERE {tot[key]}").fetchone()[0]
                            if not n:
                                err(f"dimension {did}: total.sql matches no rows in {t}")
                        except duckdb.Error as e:
                            err(f"dimension {did}: total.sql fails on {t}: {e}")
                if "leaf_sql" in d:
                    try:
                        con.execute(f"SELECT count(*) FROM {t} WHERE {d['leaf_sql']}").fetchone()
                    except duckdb.Error as e:
                        err(f"dimension {did}: leaf_sql fails on {t}: {e}")
            default = d.get("default")
            if default and default != "latest" and default not in vals:
                err(f"dimension {did}: default {default!r} not found in {t}")
            if d.get("order"):
                total_value = d.get("total", {}).get("value")
                missing = sorted(str(v) for v in vals - set(d["order"]) - {total_value} if v is not None)
                if missing:
                    warn(f"dimension {did}: values not in 'order' (they sort last): {missing[:5]}")
        for key in ("order", "value_labels", "phrases"):
            listed = d.get(key) or []
            unknown = [v for v in listed if v not in seen_values]
            if unknown:
                err(f"dimension {did}: {key} lists values that aren't in the data: {unknown[:5]}")

    # measures
    for mid, m in meas.items():
        for key in REQUIRED["measure"]:
            if key not in m:
                err(f"measure {mid}: missing '{key}'")
        if m.get("format") not in rules["formats"]:
            err(f"measure {mid}: format {m.get('format')!r} is not in rules.formats")
        if m.get("source") not in sources:
            err(f"measure {mid}: unknown source {m.get('source')}")
            continue
        for t in sources[m["source"]]["tables"]:
            if t["name"] not in tables:
                continue
            try:
                con.execute(f"SELECT {m['sql']} FROM {t['name']} WHERE false").fetchall()
            except duckdb.Error as e:
                err(f"measure {mid}: formula fails on {t['name']}: {str(e).splitlines()[0]}")

    # cross-source rules
    cs = rules["cross_source"]
    for sid in cs.get("sources", []):
        if sid not in sources:
            err(f"rules.cross_source: unknown source {sid}")
    for did, c in cs.get("dimensions", {}).items():
        if did not in dims:
            err(f"rules.cross_source: unknown dimension {did}")
            continue
        for sid in cs.get("sources", []):
            if sid not in dims[did]["sources"]:
                err(f"rules.cross_source: {did} is not available in source {sid}")
            for t in sources.get(sid, {}).get("tables", []):
                if did in t["dims"] and t["name"] in tables and c["key"] not in cols[t["name"]]:
                    err(f"rules.cross_source: key {c['key']} not found in {t['name']}")
        if c.get("label_table"):
            lt = c["label_table"]
            if lt not in tables:
                err(f"rules.cross_source: label table {lt} not found")
            elif not {c["key"], c["label_column"]} <= cols[lt]:
                err(f"rules.cross_source: {lt} needs columns {c['key']} and {c['label_column']}")

    # examples compile and return rows (only if the model itself is sound)
    if not errors:
        values, latest = discover_values(con, model)
        comp = Compiler(model, values, latest)
        for ex in model.get("examples", []):
            try:
                out = comp.compile(ex["spec"])
                n = len(con.execute(out["sql"]).fetchall())
                if not n:
                    warn(f"example {ex['title']!r} returns no rows")
            except (SpecError, duckdb.Error) as e:
                err(f"example {ex['title']!r} fails: {e}")
    return errors, warnings


def main():
    model = load_model()
    con = open_db()
    errors, warnings = check_model(model, con)
    for w in warnings:
        print(f"  [warn]  {w}")
    for e in errors:
        print(f"  [error] {e}")
    n_d, n_m = len(model["dimensions"]), len(model["measures"])
    print(f"\nsemantic model: {n_d} categories, {n_m} numbers, {len(model.get('examples', []))} examples -> "
          f"{len(errors)} errors, {len(warnings)} warnings")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
