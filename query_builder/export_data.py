#!/usr/bin/env python3
"""Export the tables the query builder needs from warehouse/rai.duckdb to Parquet.

Usage (from RAI/): .venv/bin/python query_builder/export_data.py
The app reads these Parquet files, so it never locks rai.duckdb.
"""
import os
import duckdb

HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(HERE, "..", "warehouse", "rai.duckdb")
OUT = os.path.join(HERE, "data")
TABLES = {
    "dim_state": "SELECT * FROM dim_state",
    "plfs_india": "SELECT * FROM plfs_india",
    "plfs_india_education": "SELECT * FROM plfs_india_education",
    "plfs_state": "SELECT * FROM plfs_state",
    "plfs_state_education": "SELECT * FROM plfs_state_education",
    # enrolment / teachers / schools: the same names in both UDISE tables, so one formula works on either
    "udise_state": "SELECT *, enrolment_total AS enrolment, teachers_total AS teachers, schools_total AS schools FROM v_udise_state",
    "udise_state_level": "SELECT * FROM v_udise_state_by_level",
}

os.makedirs(OUT, exist_ok=True)
con = duckdb.connect(DB, read_only=True)
for name, sql in TABLES.items():
    path = os.path.join(OUT, f"{name}.parquet")
    con.execute(f"COPY ({sql}) TO '{path}' (FORMAT parquet, COMPRESSION zstd)")
    print(f"{name:24} {os.path.getsize(path) / 1e6:6.1f} MB")
