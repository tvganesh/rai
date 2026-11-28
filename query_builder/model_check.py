#!/usr/bin/env python3
"""Check semantic_model.json against the data.

Usage (from RAI/):  .venv/bin/python query_builder/model_check.py
The server runs the same check at startup and refuses to start if there are errors.

Errors   = the model is wrong and questions would fail or give wrong answers.
Warnings = something looks odd (e.g. a value missing from a display order) but still works.
"""
import json, os, sys
import duckdb
from compiler import Compiler, SpecError, discover_values, load_model, lit

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
OPS_ALLOWED = {">", ">=", "<", "<=", "="}
CALC_KINDS = {"change", "share", "ratio"}   # calculations compiler.py knows how to build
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

    # calculations
    calcs = rules.get("calculations", {})
    for kind in calcs:
        if kind not in CALC_KINDS:
            err(f"rules.calculations: unknown calculation {kind!r} (the compiler knows {sorted(CALC_KINDS)})")
        elif "label" not in calcs[kind] or "description" not in calcs[kind]:
            err(f"rules.calculations.{kind}: needs 'label' and 'description'")
    if "change" in calcs:
        ch = calcs["change"]
        ydim = ch.get("dimension")
        if ydim not in dims:
            err(f"rules.calculations.change: unknown dimension {ydim!r}")
        else:
            years = set()
            for src in dims[ydim]["sources"]:
                tabs = [t["name"] for t in sources.get(src, {}).get("tables", []) if ydim in t["dims"] and t["name"] in tables]
                for t in tabs[:1]:
                    years |= {r[0] for r in con.execute(f"SELECT DISTINCT {dims[ydim]['column']} FROM {t}").fetchall()}
            if ch.get("default_from") and ch["default_from"] not in years:
                err(f"rules.calculations.change: default_from {ch['default_from']!r} is not a year in the data")
            for n in ch.get("notes", []):
                if n.get("before") not in years:
                    err(f"rules.calculations.change: note 'before' {n.get('before')!r} is not a year in the data")
                for d in n.get("dims", []):
                    if d not in dims:
                        err(f"rules.calculations.change: note lists unknown dimension {d!r}")
        for fmt in rules["formats"]:
            c = ch.get("change", {}).get(fmt)
            if not c or c.get("kind") not in ("difference", "percent") or "{label}" not in c.get("label", ""):
                err(f"rules.calculations.change.change.{fmt}: needs kind (difference/percent) and a label with {{label}}")
    if "share" in calcs:
        if "{label}" not in calcs["share"].get("label_template", ""):
            err("rules.calculations.share: label_template needs {label}")
        # a share column says what it is a % of ("the India total"); without it the reader has to guess
        for did, d in dims.items():
            if not d.get("not_additive") and d.get("kind") != "time" and not d.get("share_total"):
                warn(f"dimension {did}: no share_total, so a share across it is labelled '% of the total'")
    if "ratio" in calcs:
        rc = calcs["ratio"]
        for key in ("label_template", "percent_template"):
            if "{a}" not in str(rc.get(key, "")) or "{b}" not in str(rc.get(key, "")):
                err(f"rules.calculations.ratio: {key} needs {{a}} and {{b}}")
        if "row_template" in rc and "{by}" not in str(rc["row_template"]):
            err("rules.calculations.ratio: row_template needs {by}")
        if not isinstance(rc.get("decimals"), int) or not 0 <= rc["decimals"] <= 6:
            err("rules.calculations.ratio: decimals must be a whole number from 0 to 6")
    for mid, m in meas.items():
        if m.get("additive") and not str(m.get("sql", "")).strip().lower().startswith("sum("):
            err(f"measure {mid}: marked additive but its formula isn't a plain sum(...)")

    # map
    mp = model.get("map")
    if mp:
        path = os.path.join(HERE, "static", mp.get("file", ""))
        if not os.path.isfile(path):
            err(f"map: file {mp.get('file')} not found in static/")
        elif mp.get("table") not in tables or not {mp.get("key"), mp.get("name_column"), mp.get("region_column")} <= cols[mp["table"]]:
            err(f"map: table {mp.get('table')} needs columns {mp.get('key')}, {mp.get('name_column')}, {mp.get('region_column')}")
        else:
            with open(path, encoding="utf-8") as fh:
                topo = json.load(fh)
            geoms = topo.get("objects", {}).get(mp.get("object"), {}).get("geometries")
            if geoms is None:
                err(f"map: object {mp.get('object')!r} not found in {mp['file']}")
            else:
                shapes = {g.get("properties", {}).get(mp["key"]) for g in geoms}
                codes = {r[0] for r in con.execute(f"SELECT {mp['key']} FROM {mp['table']} WHERE {dims['state']['leaf_sql']}").fetchall()}
                if codes - shapes:
                    warn(f"map: no shape for {mp['key']} {sorted(codes - shapes)}")
                if shapes - codes:
                    err(f"map: shapes with unknown {mp['key']} {sorted(shapes - codes, key=str)}")
        for d in mp.get("dims", []):
            if d not in dims:
                err(f"map: unknown dimension {d!r}")
        mm = mp.get("max_maps", 6)
        if not isinstance(mm, int) or isinstance(mm, bool) or not 2 <= mm <= 12:
            err(f"map: max_maps must be a whole number from 2 to 12, not {mm!r}")
        state_codes = {r[0] for r in con.execute(f"SELECT {mp['key']} FROM {mp['table']}").fetchall()} \
            if mp.get("table") in tables and mp.get("key") in cols.get(mp["table"], set()) else set()
        for i, n in enumerate(mp.get("no_data_notes", [])):
            if not isinstance(n, dict) or not str(n.get("text", "")).strip():
                err(f"map: no_data_notes[{i}] needs a text")
                continue
            if state_codes and n.get("state_code") not in state_codes:
                err(f"map: no_data_notes[{i}] has unknown {mp.get('key')} {n.get('state_code')!r}")
            for src in n.get("sources", []):
                if src not in model["sources"]:
                    err(f"map: no_data_notes[{i}] has unknown source {src!r}")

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
