"""Compile a question spec (JSON from the UI) into DuckDB SQL using semantic_model.json.

Spec shape:
    {
      "show":       ["unemployment_rate", ...],          # measure ids
      "by":         ["state", "sex"],                     # dimension ids to break down by
      "filters":    {"sex": ["Female"], "year": ["2023-24"]},
      "conditions": [{"measure": "unemployment_rate", "op": ">", "value": 10}],
      "sort":       {"field": "unemployment_rate", "dir": "desc"},   # optional
      "top":        10                                                # optional
    }

Rules applied (the reason this layer exists):
  * a dimension that is not broken down and not filtered is fixed to its total row ('All')
  * a dimension that is broken down excludes its total row
  * measures are formulas over counts, so combining several filter values recomputes rates
  * the smallest table holding every needed dimension is chosen automatically
  * PLFS and UDISE combine only on state and area (sector), each side filtered on its own dimensions
"""
import json, os

HERE = os.path.dirname(os.path.abspath(__file__))
OPS = {">": ">", ">=": ">=", "<": "<", "<=": "<=", "=": "="}
ROUND = {"pct": 2, "ratio": 1, "count": 0}
CROSS_DIMS = {"state", "sector"}


class SpecError(ValueError):
    pass


def load_model():
    with open(os.path.join(HERE, "semantic_model.json"), encoding="utf-8") as fh:
        return json.load(fh)


def lit(v):
    return "'" + str(v).replace("'", "''") + "'"


def ident(s):
    return '"' + s.replace('"', '""') + '"'


class Compiler:
    def __init__(self, model, values, latest_year):
        """values: {dim: {source: [values]}}; latest_year: {source: 'YYYY-YY'}"""
        self.m = model
        self.dims = model["dimensions"]
        self.meas = model["measures"]
        self.values = values
        self.latest = latest_year

    # ------------------------------------------------------------ helpers
    def measure_label(self, mid):
        m = self.meas[mid]
        return f"{m['label']} (%)" if m["unit"] == "%" else m["label"]

    def order_expr(self, dim, col):
        d = self.dims[dim]
        if d.get("order"):
            return f"list_position([{', '.join(lit(v) for v in d['order'])}], {col})"
        return col

    def pick_table(self, source, needed):
        for t in self.m["sources"][source]["tables"]:
            if needed <= set(t["dims"]):
                return t
        raise SpecError(f"No {self.m['sources'][source]['label'].lower()} table has all of: "
                        + ", ".join(self.dims[d]["label"] for d in sorted(needed)))

    # ------------------------------------------------------------ validation
    def normalise(self, spec):
        show = list(dict.fromkeys(spec.get("show") or []))
        by = list(dict.fromkeys(spec.get("by") or []))
        filters = {k: list(v) for k, v in (spec.get("filters") or {}).items() if v}
        conditions = spec.get("conditions") or []
        for mid in show:
            if mid not in self.meas:
                raise SpecError(f"Unknown number: {mid}")
        for d in by + list(filters):
            if d not in self.dims:
                raise SpecError(f"Unknown category: {d}")
        if not show:
            raise SpecError("Drag a number into Show to see results.")
        if len(by) > 3:
            raise SpecError("Use at most three categories in 'by'.")
        sources = list(dict.fromkeys(self.meas[m]["source"] for m in show))
        cross = len(sources) > 1
        for d in by:
            ds = self.dims[d]["sources"]
            missing = [s for s in sources if s not in ds]
            if missing:
                raise SpecError(f"{self.dims[d]['label']} isn't available for "
                                f"{self.m['sources'][missing[0]]['label'].lower()} data.")
            if cross and d not in CROSS_DIMS:
                raise SpecError(f"Labour and school data can only be compared by State or Area, not {self.dims[d]['label']}.")
        for d, vals in filters.items():
            if not set(self.dims[d]["sources"]) & set(sources):
                raise SpecError(f"The {self.dims[d]['label']} filter doesn't apply to any number in Show.")
            known = set()
            for s in self.dims[d]["sources"]:
                known |= set(self.values[d].get(s, []))
            bad = [v for v in vals if v not in known]
            if bad:
                raise SpecError(f"Unknown {self.dims[d]['label']} value: {bad[0]}")
        notes = []
        for d, vals in filters.items():
            if self.dims[d].get("single_unless_by") and len(vals) > 1 and d not in by:
                if cross and d not in CROSS_DIMS:
                    raise SpecError(f"Pick one {self.dims[d]['label'].lower()} when comparing labour and school data.")
                by.append(d)
                notes.append(f"{self.dims[d]['label']} was added to the breakdown because several values were picked.")
        for c in conditions:
            if c.get("measure") not in show:
                raise SpecError("A condition uses a number that isn't in Show.")
            if c.get("op") not in OPS:
                raise SpecError(f"Unknown comparison: {c.get('op')}")
            try:
                c["value"] = float(c["value"])
            except (TypeError, ValueError):
                raise SpecError("A condition needs a number to compare with.")
        sort = spec.get("sort") or None
        if sort and sort.get("field") not in show + by:
            sort = None
        top = spec.get("top")
        top = int(top) if top else None
        return dict(show=show, by=by, filters=filters, conditions=conditions, sort=sort, top=top,
                    sources=sources, cross=cross), notes

    def source_filters(self, source, filters, notes=None, prefix=""):
        """Filters that apply to this source, keeping only values the source actually has."""
        out = {}
        for d, vals in filters.items():
            if source not in self.dims[d]["sources"]:
                continue
            known = set(self.values[d].get(source, []))
            kept = [v for v in vals if v in known]
            if kept:
                out[d] = kept
            elif notes is not None:
                notes.append(f"{prefix}{self.dims[d]['label']} filter skipped: those values aren't in this source.")
        return out

    # ------------------------------------------------------------ WHERE clause for one source
    def where_for(self, source, table, by, filters, notes, label_prefix=""):
        where, totals = [], []
        year_used = None
        for dim in table["dims"]:
            d = self.dims[dim]
            col = d["column"]
            vals = filters.get(dim)
            all_leaf = self.values[dim].get(source, [])
            if dim in by:
                if vals:
                    where.append(f"{col} IN ({', '.join(lit(v) for v in vals)})")
                elif "total" in d:
                    where.append(d.get("leaf_sql") or f"{col} <> {lit(d['total']['value'])}")
                if dim == "year":
                    year_used = "several years"
            elif vals:
                if "total" in d and set(vals) >= set(all_leaf) and all_leaf:
                    where.append(d["total"].get("sql") or f"{col} = {lit(d['total']['value'])}")
                elif len(vals) == 1:
                    where.append(f"{col} = {lit(vals[0])}")
                else:
                    where.append(f"{col} IN ({', '.join(lit(v) for v in vals)})")
                    notes.append(f"{label_prefix}{d['label']}: {' + '.join(vals)} combined (rates recalculated from counts).")
                if dim == "year":
                    year_used = vals[0] if len(vals) == 1 else "several years"
            else:
                if "total" in d:
                    where.append(d["total"].get("sql") or f"{col} = {lit(d['total']['value'])}")
                    if dim != "state":
                        totals.append(d["label"])
                elif dim == "year":
                    year_used = self.latest[source]
                    where.append(f"{col} = {lit(year_used)}")
                    notes.append(f"{label_prefix}Year: {year_used} (latest available).")
                elif d.get("default"):
                    where.append(f"{col} = {lit(d['default'])}")
                    label = d.get("value_labels", {}).get(d["default"], d["default"])
                    notes.append(f"{label_prefix}{d['label']}: {label} (default).")
        if "state" in table["dims"] and "state" not in by and "state" not in filters:
            notes.append(f"{label_prefix}Figures are for all of India.")
        if totals:
            notes.append(f"{label_prefix}Not split, totals used: {', '.join(totals)}.")
        return where, year_used

    # ------------------------------------------------------------ compile
    def compile(self, spec):
        s, notes = self.normalise(spec)
        show, by, filters = s["show"], s["by"], s["filters"]
        columns = [dict(id=d, label=self.dims[d]["label"], kind="dim") for d in by] + \
                  [dict(id=m, label=self.measure_label(m), kind="measure", format=self.meas[m]["format"],
                        unit=self.meas[m]["unit"]) for m in show]
        used_sources = []
        if not s["cross"]:
            sql = self._single(s, notes, used_sources)
        else:
            sql = self._cross(s, notes, used_sources)
        return dict(sql=sql, columns=columns, notes=notes, sources=used_sources)

    def _measure_select(self, mid, alias):
        m = self.meas[mid]
        return f"round({m['sql']}, {ROUND[m['format']]}) AS {alias}"

    def _order(self, s, aliases):
        """aliases: {field_id: sql expression usable in ORDER BY}"""
        by, show, sort = s["by"], s["show"], s["sort"]
        parts = []
        if sort:
            f = sort["field"]
            direction = "DESC" if sort.get("dir") == "desc" else "ASC"
            parts.append(f"{aliases[f]} {direction} NULLS LAST")
        elif "year" in by:
            parts.append(aliases["year"])
        elif not by:
            pass
        else:
            parts.append(f"{aliases[show[0]]} DESC NULLS LAST")
        for d in by:
            if aliases[d] not in parts and not (sort and sort["field"] == d):
                parts.append(aliases[d])
        return parts

    def _single(self, s, notes, used_sources):
        source = s["sources"][0]
        filters = self.source_filters(source, s["filters"])
        needed = set(s["by"]) | set(filters)
        table = self.pick_table(source, needed)
        where, year_used = self.where_for(source, table, s["by"], filters, notes)
        used_sources.append(dict(source=source, label=self.m["sources"][source]["long_label"],
                                 table=table["name"], year=year_used))
        select, aliases = [], {}
        for d in s["by"]:
            col = self.dims[d]["column"]
            select.append(f"{col} AS {ident(self.dims[d]['label'])}")
            aliases[d] = self.order_expr(d, col)
        for mid in s["show"]:
            alias = ident(self.measure_label(mid))
            select.append(self._measure_select(mid, alias))
            aliases[mid] = alias
        sql = "SELECT " + ",\n       ".join(select) + f"\nFROM {table['name']}"
        if where:
            sql += "\nWHERE " + "\n  AND ".join(where)
        if s["by"]:
            sql += "\nGROUP BY " + ", ".join(self.dims[d]["column"] for d in s["by"])
        if s["conditions"]:
            sql += "\nHAVING " + "\n   AND ".join(
                f"{self.meas[c['measure']]['sql']} {OPS[c['op']]} {c['value']:g}" for c in s["conditions"])
        order = self._order(s, aliases)
        if order:
            sql += "\nORDER BY " + ", ".join(order)
        if s["top"]:
            sql += f"\nLIMIT {s['top']}"
        return sql

    def _cross(self, s, notes, used_sources):
        keys = s["by"]  # validated: subset of {state, sector}
        key_cols = ["state_code" if k == "state" else self.dims[k]["column"] for k in keys]
        ctes = []
        for source in s["sources"]:
            prefix = f"{self.m['sources'][source]['label']}: "
            filters = self.source_filters(source, s["filters"], notes, prefix)
            needed = set(keys) | set(filters)
            table = self.pick_table(source, needed)
            where, year_used = self.where_for(source, table, keys, filters, notes, prefix)
            used_sources.append(dict(source=source, label=self.m["sources"][source]["long_label"],
                                     table=table["name"], year=year_used))
            sel = list(key_cols) + [f"{self.meas[m]['sql']} AS {m}" for m in s["show"] if self.meas[m]["source"] == source]
            cte = f"{source} AS (\n  SELECT " + ", ".join(sel) + f"\n  FROM {table['name']}"
            if where:
                cte += "\n  WHERE " + "\n    AND ".join(where)
            if key_cols:
                cte += "\n  GROUP BY " + ", ".join(key_cols)
            ctes.append(cte + "\n)")
        years = {u["source"]: u["year"] for u in used_sources}
        notes.append(f"Labour data is from {years.get('plfs')} and school data from {years.get('udise')}; the sources have no year in common.")
        if "state" in keys:
            notes.append("Daman & Diu and Dadra & Nagar Haveli are combined to match the school data.")
        a, b = s["sources"]
        join = f"FROM {a} FULL JOIN {b} USING ({', '.join(key_cols)})" if key_cols else f"FROM {a} CROSS JOIN {b}"
        select, aliases = [], {}
        for k in keys:
            if k == "state":
                select.append(f"d.state_name AS {ident('State')}")
                aliases[k] = "d.state_name"
            else:
                col = self.dims[k]["column"]
                select.append(f"{col} AS {ident(self.dims[k]['label'])}")
                aliases[k] = self.order_expr(k, col)
        for mid in s["show"]:
            alias = ident(self.measure_label(mid))
            m = self.meas[mid]
            select.append(f"round({mid}, {ROUND[m['format']]}) AS {alias}")
            aliases[mid] = alias
        sql = "WITH " + ",\n".join(ctes) + "\nSELECT " + ",\n       ".join(select) + "\n" + join
        if "state" in keys:
            sql += "\nJOIN dim_state d USING (state_code)"
        where = []
        if "state" in keys:
            where.append("state_code <> 0")
        where += [f"{c['measure']} {OPS[c['op']]} {c['value']:g}" for c in s["conditions"]]
        if where:
            sql += "\nWHERE " + "\n  AND ".join(where)
        order = self._order(s, aliases)
        if order:
            sql += "\nORDER BY " + ", ".join(order)
        if s["top"]:
            sql += f"\nLIMIT {s['top']}"
        return sql
