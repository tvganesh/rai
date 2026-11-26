#!/usr/bin/env python3
"""Profile every CSV in a folder and write a JSON summary (stdlib only).

Usage: python3 profile_csvs.py <csv_folder> <out.json>
"""
import csv, json, os, sys
from collections import Counter

DISTINCT_CAP = 20000   # stop tracking distinct values past this (high-cardinality column)
TOP_N = 12

def classify(v):
    if v == "":
        return "empty"
    try:
        int(v); return "int"
    except ValueError:
        pass
    try:
        float(v); return "float"
    except ValueError:
        return "str"

def profile_file(path):
    size = os.path.getsize(path)
    with open(path, newline="", encoding="utf-8-sig") as fh:
        rdr = csv.reader(fh)
        header = next(rdr)
        header = [h if h.strip() else "(unnamed index)" for h in header]
        n = len(header)
        types = [Counter() for _ in range(n)]
        nulls = [0]*n
        distinct = [Counter() for _ in range(n)]
        capped = [False]*n
        mins = [None]*n; maxs = [None]*n; sums = [0.0]*n; nums = [0]*n
        rows = 0
        for row in rdr:
            rows += 1
            for i in range(n):
                v = row[i].strip() if i < len(row) else ""
                t = classify(v)
                types[i][t] += 1
                if t == "empty":
                    nulls[i] += 1
                    continue
                if not capped[i]:
                    distinct[i][v] += 1
                    if len(distinct[i]) > DISTINCT_CAP:
                        capped[i] = True
                if t in ("int", "float"):
                    x = float(v)
                    mins[i] = x if mins[i] is None else min(mins[i], x)
                    maxs[i] = x if maxs[i] is None else max(maxs[i], x)
                    sums[i] += x; nums[i] += 1
    cols = []
    for i, name in enumerate(header):
        tc = types[i]
        non_empty = {k: c for k, c in tc.items() if k != "empty"}
        if not non_empty:
            dtype = "empty"
        elif "str" in non_empty:
            dtype = "string"
        elif "float" in non_empty:
            dtype = "float"
        else:
            dtype = "integer"
        nd = None if capped[i] else len(distinct[i])
        role = "measure"
        if dtype == "string" or (dtype == "integer" and nd is not None and nd <= 60 and name != "(unnamed index)"):
            role = "dimension"
        if name == "(unnamed index)":
            role = "index"
        col = {
            "name": name, "dtype": dtype, "role": role,
            "nulls": nulls[i], "null_pct": round(100*nulls[i]/rows, 2) if rows else 0,
            "distinct": nd, "distinct_capped": capped[i],
        }
        if nums[i]:
            col.update(min=mins[i], max=maxs[i], mean=sums[i]/nums[i])
        if role == "dimension" and not capped[i]:
            col["top"] = distinct[i].most_common(TOP_N)
            col["values"] = sorted(distinct[i].keys()) if nd <= 400 else None
        else:
            col["sample"] = list(distinct[i].keys())[:5]
        cols.append(col)
    return {"file": os.path.basename(path), "bytes": size, "rows": rows,
            "n_cols": n, "columns": cols}

def grain_check(path, dims):
    """Is the combination of dimension columns unique per row?"""
    seen = set(); dup = 0
    with open(path, newline="", encoding="utf-8-sig") as fh:
        rdr = csv.DictReader(fh)
        for r in rdr:
            k = tuple(r.get(d, "") for d in dims)
            if k in seen: dup += 1
            else: seen.add(k)
    return {"key": dims, "unique_combos": len(seen), "duplicate_rows": dup}

def main(folder, out):
    files = sorted(f for f in os.listdir(folder) if f.lower().endswith(".csv"))
    profiles = []
    for f in files:
        print("profiling", f, file=sys.stderr)
        p = profile_file(os.path.join(folder, f))
        # Fix the raw header name for DictReader (unnamed index stays "")
        dims = [c["name"] for c in p["columns"] if c["role"] == "dimension"]
        p["grain"] = grain_check(os.path.join(folder, f), dims)
        profiles.append(p)

    # Shared columns across files + value overlap
    by_col = {}
    for p in profiles:
        for c in p["columns"]:
            if c["role"] == "dimension":
                by_col.setdefault(c["name"], []).append((p["file"], c))
    shared = []
    for name, lst in by_col.items():
        if len(lst) < 2: continue
        pairs = []
        for i in range(len(lst)):
            for j in range(i+1, len(lst)):
                (fa, ca), (fb, cb) = lst[i], lst[j]
                va = set(v for v, _ in ca.get("top") or []) if ca.get("values") is None else set(ca["values"])
                vb = set(v for v, _ in cb.get("top") or []) if cb.get("values") is None else set(cb["values"])
                inter = va & vb
                pairs.append({"a": fa, "b": fb, "a_n": len(va), "b_n": len(vb),
                              "common": len(inter),
                              "only_a": sorted(va - vb)[:40], "only_b": sorted(vb - va)[:40]})
        shared.append({"column": name, "files": [f for f, _ in lst], "pairs": pairs})
    json.dump({"folder": folder, "files": profiles, "shared": shared}, open(out, "w"), indent=1, default=str)
    print("wrote", out, file=sys.stderr)

if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
