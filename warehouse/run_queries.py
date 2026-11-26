#!/usr/bin/env python3
"""Run the numbered queries in sample_queries.sql by number.

From the terminal (in RAI/):
    .venv/bin/python warehouse/run_queries.py          # list the queries
    .venv/bin/python warehouse/run_queries.py 3        # run query 3
    .venv/bin/python warehouse/run_queries.py 1 4 7    # run several
    .venv/bin/python warehouse/run_queries.py all      # run them all

From a Python prompt (started in RAI/):
    >>> import sys; sys.path.insert(0, "warehouse")
    >>> from run_queries import run, show, sql
    >>> run(3)                 # print the result
    >>> df = run(3, df=True)   # get it as a pandas DataFrame (needs pandas)
    >>> show(3)                # print the SQL text of query 3
    >>> run(sql(3).replace("2023-24", "2022-23"))   # edit a query and run it
If you already have a connection open in that prompt, pass it: run(3, con=con)
(DuckDB won't let a second connection open the file while yours holds it).
"""
import os, re, sys
import duckdb

HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(HERE, "rai.duckdb")
SQL_FILE = os.path.join(HERE, "sample_queries.sql")
_con = None


def queries():
    """{number: (title, sql)} parsed from sample_queries.sql ('-- N. title' starts each query)."""
    text = open(SQL_FILE, encoding="utf-8").read()
    out = {}
    for block in re.split(r"\n(?=-- \d+\.)", text):
        m = re.match(r"-- (\d+)\.\s*(.*)", block)
        if m:
            out[int(m.group(1))] = (m.group(2).strip(), block.strip().rstrip(";"))
    return out


def sql(n):
    """The SQL text of query n."""
    return queries()[n][1]


def show(n):
    print(sql(n))


def _connection(con):
    global _con
    if con is not None:
        return con
    if _con is None:
        _con = duckdb.connect(DB, read_only=True)
    return _con


def run(q, con=None, df=False, rows=50):
    """Run query number q (int) or a SQL string. Prints the result, or returns a DataFrame if df=True."""
    text = sql(q) if isinstance(q, int) else q
    rel = _connection(con).sql(text)
    if df:
        return rel.df()
    rel.show(max_rows=rows, max_width=160)


def main(args):
    qs = queries()
    if not args:
        for n, (title, _) in qs.items():
            print(f"{n:>3}. {title}")
        print("\nRun one with:  .venv/bin/python warehouse/run_queries.py <number>   (or 'all')")
        return
    nums = list(qs) if args == ["all"] else [int(a) for a in args]
    for n in nums:
        print(f"\n-- {n}. {qs[n][0]}")
        run(n)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except duckdb.IOException as e:
        if "lock" in str(e).lower():
            sys.exit("The database is locked by another process (probably an open Python session with a "
                     "write connection). Close it there with con.close(), or run queries from that session "
                     "with run(n, con=con).")
        raise
