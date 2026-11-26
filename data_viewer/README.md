# RAI data viewer

A one-page catalog of the CSVs in `../processed`: per-file size, rows, columns, types,
blanks, distinct values, value ranges, an ER diagram of how the tables relate, a
shared-key matrix and data-quality notes.

Open `index.html` in a browser.

## Rebuild after the CSVs change

    python3 profile_csvs.py ../processed profile.json   # ~25 s, stdlib only
    python3 build_viewer.py profile.json index.html

- `profile_csvs.py` – streams every CSV and writes `profile.json` (types, nulls,
  distinct counts, min/max/mean, top values, key uniqueness, cross-file value overlap).
- `build_viewer.py` – merges the profile with hand-checked notes (file descriptions,
  verified relationships, data-quality issues: the `FILES`, `RELATIONS`, `ISSUES`
  dictionaries) and renders `template.html` into `index.html`.

The relationships and issues in `build_viewer.py` were verified row by row on
Total Population; re-check them if the source files change.
