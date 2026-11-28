"""Print the values in every column of the warehouse tables.

Text and code columns list every distinct value with its row count.
Number columns show their range, how many distinct values and how many are empty.

    .venv/bin/python warehouse/show_values.py                 # every table and view
    .venv/bin/python warehouse/show_values.py plfs_india      # one or more tables
    .venv/bin/python warehouse/show_values.py plfs_state > values.txt
"""
import os
import sys

import duckdb

DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rai.duckdb")
NUMBER = ("DOUBLE", "FLOAT", "REAL", "DECIMAL", "BIGINT", "HUGEINT")


def q(name):
    return '"' + name.replace('"', '""') + '"'


def show(c, table):
    rows = c.sql(f"select count(*) from {q(table)}").fetchone()[0]
    cols = c.sql(f"describe {q(table)}").fetchall()
    print(f"\n{'=' * 70}\n{table}  ({rows:,} rows, {len(cols)} columns)\n{'=' * 70}")
    for name, ctype, *_ in cols:
        col = q(name)
        if ctype.upper().startswith(NUMBER):
            lo, hi, n, empty = c.sql(
                f"select min({col}), max({col}), count(distinct {col}),"
                f" count(*) - count({col}) from {q(table)}").fetchone()
            print(f"\n{name}  [{ctype}]  number: {lo} to {hi}, "
                  f"{n:,} distinct, {empty:,} empty")
            continue
        values = c.sql(
            f"select {col}, count(*) from {q(table)} group by 1 order by 1 nulls last"
        ).fetchall()
        print(f"\n{name}  [{ctype}]  {len(values):,} distinct")
        for v, n in values:
            print(f"    {'(empty)' if v is None else v}  ({n:,} rows)")


def main():
    if not os.path.exists(DB):
        sys.exit(f"{DB} not found; run warehouse/build_duckdb.py first")
    c = duckdb.connect(DB, read_only=True)
    known = [r[0] for r in c.sql("show tables").fetchall()]
    tables = sys.argv[1:] or known
    for t in tables:
        if t not in known:
            sys.exit(f"No table called {t!r}. Tables: {', '.join(known)}")
        show(c, t)


if __name__ == "__main__":
    main()
