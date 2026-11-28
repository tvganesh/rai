"""Compile a question spec (JSON from the UI) into DuckDB SQL using semantic_model.json.

Spec shape:
    {
      "show":       ["unemployment_rate", ...],          # measure ids
      "by":         ["state", "sex"],                     # dimension ids to break down by
      "filters":    {"sex": ["Female"], "year": ["2023-24"]},
      "conditions": [{"measure": "unemployment_rate", "op": ">", "value": 10}],
      "sort":       {"field": "unemployment_rate", "dir": "desc"},   # optional
      "top":        10,                                               # optional
      "calc":       {"type": "change", "from": "2017-18", "to": "2023-24"}   # optional, or
                    {"type": "share", "across": "management"}   # or
                    {"type": "ratio", "of": "casual_workers", "to": "regular_workers", "as": "ratio"}  # or "percent"
    }

Every rule comes from the model (semantic_model.json):
  * a dimension that is not broken down and not filtered is fixed to its total row
  * a dimension that is broken down excludes its total row
  * measures are formulas over counts, so combining several filter values recomputes rates
  * the smallest table holding every needed dimension is chosen (tables are listed smallest first)
  * a lookup dimension (e.g. region) is joined from its lookup table; its 'via' dimension (state) is then
    summed over its leaf rows instead of using the total row
  * sources combine only on the dimensions in rules.cross_source, each side keeping its own filters
  * calculations (rules.calculations) wrap the question: 'change' compares two years side by side,
    'share' gives each row as a % of the total across one category (counts only), 'ratio' divides one
    number in Show by another (worked out from the sums, not from rounded figures). Conditions and
    sorting then apply to the calculated column.

check() is the single place that decides whether fields can be combined; the UI asks the server
(availability()) instead of repeating these rules in JavaScript.
"""
import json, os, re

HERE = os.path.dirname(os.path.abspath(__file__))


class SpecError(ValueError):
    pass


def load_model(path=None):
    with open(path or os.path.join(HERE, "semantic_model.json"), encoding="utf-8") as fh:
        return json.load(fh)


def lit(v):
    return "'" + str(v).replace("'", "''") + "'"


def ident(s):
    return '"' + s.replace('"', '""') + '"'


def plural(w):
    return w + "es" if re.search(r"(s|x|sh|ch)$", w) else w + "s"


def join_words(words, last="and"):
    words = list(words)
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + f" {last} " + words[-1]


class Compiler:
    def __init__(self, model, values, latest_year):
        """values: {dim: {source: [values]}}; latest_year: {source: 'YYYY-YY'}"""
        self.m = model
        self.dims = model["dimensions"]
        self.meas = model["measures"]
        self.values = values
        self.latest = latest_year
        rules = model["rules"]
        self.max_by = rules["max_by"]
        self.ops = rules["condition_ops"]
        self.formats = rules["formats"]
        self.cross = rules["cross_source"]
        self.cross_dims = self.cross["dimensions"]
        self.calcs = rules.get("calculations", {})

    # ------------------------------------------------------------ helpers
    def source_label(self, s):
        return self.m["sources"][s]["label"]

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
        raise SpecError(f"No {self.source_label(source).lower()} table has all of: "
                        + ", ".join(self.dims[d]["label"] for d in sorted(needed)))

    def lookups(self, used):
        return [d for d in used if self.dims[d].get("lookup")]

    def route(self, used):
        """Dimensions a table must hold: a lookup dimension (region) needs its 'via' dimension (state)."""
        return {self.dims[d]["lookup"]["via"] if self.dims[d].get("lookup") else d for d in used}

    def from_clause(self, table, used, indent=""):
        sql = f"FROM {table}"
        for d in self.lookups(used):
            lk = self.dims[d]["lookup"]
            sql += (f"\n{indent}JOIN (SELECT {lk['key']}, {self.dims[d]['column']} FROM {lk['table']}) lk_{d}"
                    f" USING ({lk['key']})")
        return sql

    @staticmethod
    def _parts(spec):
        return (list(dict.fromkeys(spec.get("show") or [])), list(dict.fromkeys(spec.get("by") or [])),
                dict(spec.get("filters") or {}), list(spec.get("conditions") or []))

    # ------------------------------------------------------------ the combination rules (single source of truth)
    def check(self, spec):
        """Why these fields can't be combined, or None if they can. Does not require a number in Show."""
        show, by, filters, conditions = self._parts(spec)
        for mid in show:
            if mid not in self.meas:
                return f"Unknown number: {mid}"
        for d in by + list(filters):
            if d not in self.dims:
                return f"Unknown category: {d}"
        if len(by) > self.max_by:
            return f"Use at most {self.max_by} categories in 'by'."
        sources = list(dict.fromkeys(self.meas[m]["source"] for m in show))
        is_cross = len(sources) > 1
        for d in by:
            missing = [s for s in sources if s not in self.dims[d]["sources"]]
            if missing:
                return f"{self.dims[d]['label']} isn't available for {self.source_label(missing[0]).lower()} data."
            if is_cross and d not in self.cross_dims:
                names = join_words([self.dims[x]["label"] for x in self.cross_dims], "or")
                return f"Labour and school data can only be compared by {names}, not {self.dims[d]['label']}."
        for d in filters:
            if sources and not set(self.dims[d]["sources"]) & set(sources):
                return f"The {self.dims[d]['label']} filter doesn't apply to any number in Show."
        for c in conditions:
            if c.get("measure") not in show:
                return "A condition uses a number that isn't in Show."
        if spec.get("calc"):
            return self._check_calc(spec["calc"], show, by, filters, sources)
        return None

    def share_dims(self, by):
        """Categories in 'by' that a share can be taken across (their values add up to a total)."""
        return [d for d in by if not self.dims[d].get("not_additive")]

    def _check_calc(self, calc, show, by, filters, sources):
        kind = calc.get("type")
        if kind not in self.calcs:
            return f"Unknown calculation: {kind}"
        cfg = self.calcs[kind]
        if kind == "change":
            ydim = cfg["dimension"]
            for src in sources:
                years = self.values[ydim].get(src, [])
                if len(years) < 2:
                    return (f"{self.source_label(src)} data has only one year ({', '.join(years) or 'none'}), "
                            f"so it can't show a change.")
            if ydim in by or ydim in filters:
                return (f"'{cfg['label']}' picks its own two years, so {self.dims[ydim]['label']} "
                        f"can't also be in 'by' or 'for'.")
        elif kind == "share":
            for mid in show:
                if not self.meas[mid].get("additive"):
                    what = "a rate" if self.meas[mid]["unit"] == "%" else "a ratio"
                    return (f"'{cfg['label']}' works with counts only, such as Population; "
                            f"{self.meas[mid]['label']} is {what}.")
            if by and not self.share_dims(by):
                return self.dims[by[0]]["not_additive"]
            across = calc.get("across")
            if across in by and self.dims[across].get("not_additive"):
                return self.dims[across]["not_additive"]
        elif kind == "ratio":
            if len(show) < 2:
                return (f"'{cfg['label']}' needs two numbers in Show to divide one by the other, "
                        f"such as Casual workers and Regular wage workers.")
            for key in ("of", "to"):
                if calc.get(key) and calc[key] not in show:
                    return f"'{cfg['label']}' uses a number that isn't in Show."
            if calc.get("of") and calc.get("of") == calc.get("to"):
                return f"'{cfg['label']}' needs two different numbers."
        return None

    def availability(self, spec):
        """For every field and slot: None if it can be added now, else the reason it can't.
        Also, for each calculation, None if it can be switched on now, else the reason."""
        show, by, filters, conditions = self._parts(spec)
        base = dict(show=show, by=by, filters=filters, conditions=conditions, calc=spec.get("calc") or None)
        out = {"show": {}, "by": {}, "for": {}, "calc": {}}
        for kind in self.calcs:
            out["calc"][kind] = self.check(dict(base, calc={"type": kind}))
        for mid in self.meas:
            cand = dict(base, show=show if mid in show else show + [mid])
            reason = self.check(cand)
            out["show"][mid] = reason
            out["for"][mid] = reason
        for d in self.dims:
            if d in by:
                out["by"][d] = None
            elif len(by) >= self.max_by:
                out["by"][d] = f"Use at most {self.max_by} categories in 'by'."
            else:
                out["by"][d] = self.check(dict(base, by=by + [d]))
            out["for"][d] = self.check(dict(base, filters={**filters, d: filters.get(d, [])}))
        return out

    # ------------------------------------------------------------ validation
    def normalise(self, spec):
        reason = self.check(spec)
        if reason:
            raise SpecError(reason)
        show, by, filters, conditions = self._parts(spec)
        filters = {k: list(v) for k, v in filters.items() if v}
        if not show:
            raise SpecError("Drag a number into Show to see results.")
        sources = list(dict.fromkeys(self.meas[m]["source"] for m in show))
        is_cross = len(sources) > 1
        for d, vals in filters.items():
            known = set()
            for s in self.dims[d]["sources"]:
                known |= set(self.values[d].get(s, []))
            bad = [v for v in vals if v not in known]
            if bad:
                raise SpecError(f"Unknown {self.dims[d]['label']} value: {bad[0]}")
        notes = []
        for d, vals in filters.items():
            if self.dims[d].get("single_unless_by") and len(vals) > 1 and d not in by:
                if is_cross and d not in self.cross_dims:
                    raise SpecError(f"Pick one {self.dims[d]['label'].lower()} when comparing labour and school data.")
                by.append(d)
                notes.append(f"{self.dims[d]['label']} was added to the breakdown because several values were picked.")
        clean_conditions = []
        for c in conditions:
            if c.get("op") not in self.ops:
                raise SpecError(f"Unknown comparison: {c.get('op')}")
            try:
                value = float(c["value"])
            except (TypeError, ValueError, KeyError):
                raise SpecError("A condition needs a number to compare with.")
            clean_conditions.append(dict(measure=c["measure"], op=c["op"], value=value))
        sort = spec.get("sort") or None
        if sort and sort.get("field") not in show + by:
            sort = None
        top = spec.get("top")
        top = int(top) if top else None
        calc = self._normalise_calc(spec["calc"], show, by, sources) if spec.get("calc") else None
        return dict(show=show, by=by, filters=filters, conditions=clean_conditions, sort=sort, top=top,
                    sources=sources, cross=is_cross, calc=calc), notes

    def _normalise_calc(self, calc, show, by, sources):
        """Fill in defaults and check the parts check() leaves for when the question is complete."""
        kind = calc["type"]
        cfg = self.calcs[kind]
        if kind == "change":
            ydim = cfg["dimension"]
            years = sorted(set.intersection(*(set(self.values[ydim].get(src, [])) for src in sources)))
            a = calc.get("from") or (cfg.get("default_from") if cfg.get("default_from") in years else years[0])
            b = calc.get("to") or years[-1]
            for y in (a, b):
                if y not in years:
                    raise SpecError(f"Unknown {self.dims[ydim]['label'].lower()}: {y}")
            if a == b:
                raise SpecError("Pick two different years to compare.")
            a, b = sorted((a, b))
            return dict(type=kind, **{"from": a, "to": b})
        if kind == "ratio":
            of = calc.get("of") if calc.get("of") in show else show[0]
            to = calc.get("to") if calc.get("to") in show and calc.get("to") != of else next(m for m in show if m != of)
            return dict(type=kind, of=of, to=to, **{"as": "percent" if calc.get("as") == "percent" else "ratio"})
        ok = self.share_dims(by)
        if not ok:
            raise SpecError(f"'{cfg['label']}' needs a category in 'by' to share the total across, "
                            f"such as School management or State.")
        return dict(type=kind, across=calc.get("across") if calc.get("across") in ok else ok[0])

    # ------------------------------------------------------------ filters and WHERE clause for one source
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

    def where_for(self, source, table, by, filters, notes, prefix=""):
        where, totals = [], []
        year_used = None
        used = list(by) + [d for d in filters if d not in by]
        lookups = self.lookups(used)
        via_used = {self.dims[d]["lookup"]["via"]: d for d in lookups}
        for dim in list(table["dims"]) + lookups:
            d = self.dims[dim]
            col = d["column"]
            vals = filters.get(dim)
            all_leaf = self.values[dim].get(source, [])
            total_sql = None
            if "total" in d:
                total_sql = d["total"].get("sql") or f"{col} = {lit(d['total']['value'])}"
            if dim in by:
                if vals:
                    where.append(f"{col} IN ({', '.join(lit(v) for v in vals)})")
                elif "total" in d:
                    where.append(d.get("leaf_sql") or f"{col} <> {lit(d['total']['value'])}")
                if d.get("kind") == "time":
                    year_used = "several years"
            elif vals:
                if total_sql and all_leaf and set(vals) >= set(all_leaf):
                    where.append(total_sql)
                elif len(vals) == 1:
                    where.append(f"{col} = {lit(vals[0])}")
                else:
                    where.append(f"{col} IN ({', '.join(lit(v) for v in vals)})")
                    notes.append(f"{prefix}{d['label']}: {' + '.join(vals)} combined (rates recalculated from counts).")
                if d.get("kind") == "time":
                    year_used = vals[0] if len(vals) == 1 else "several years"
            elif total_sql and dim in via_used:
                where.append(d.get("leaf_sql") or f"{col} <> {lit(d['total']['value'])}")
                lk = self.dims[via_used[dim]]
                notes.append(f"{prefix}{lk['label']}: {lk['lookup'].get('note', 'added up across its states')} "
                             f"(rates recalculated from counts).")
            elif total_sql:
                where.append(total_sql)
                if dim != "state":
                    totals.append(d["label"])
            elif d.get("default") == "latest":
                year_used = self.latest[source]
                where.append(f"{col} = {lit(year_used)}")
                notes.append(f"{prefix}{d['label']}: {year_used} (latest available).")
            elif d.get("default"):
                where.append(f"{col} = {lit(d['default'])}")
                label = d.get("value_labels", {}).get(d["default"], d["default"])
                notes.append(f"{prefix}{d['label']}: {label} (default).")
        if "state" in table["dims"] and "state" not in by and "state" not in filters and "state" not in via_used:
            notes.append(f"{prefix}Figures are for all of India.")
        if totals:
            notes.append(f"{prefix}Not split, totals used: {', '.join(totals)}.")
        return where, year_used

    # ------------------------------------------------------------ compile
    def compile(self, spec):
        s, notes = self.normalise(spec)
        if s["calc"] and s["calc"]["type"] != "ratio":
            return self._compile_calc(s, notes)
        r = self._ratio(s)
        columns = [dict(id=d, label=self.dims[d]["label"], kind="dim") for d in s["by"]]
        for m in s["show"]:
            col = dict(id=m, label=self.measure_label(m), kind="measure", format=self.meas[m]["format"],
                       unit=self.meas[m]["unit"])
            if r and m == r["of"]:   # the ratio takes the number's id, so conditions and sorting apply to it
                col.update(id=f"{m}@value", measure=m, role="value")
            elif r and m == r["to"]:   # an input to the ratio: in the table, not what the chart is about
                col.update(measure=m, role="value")
            columns.append(col)
        if r:
            columns.append(dict(id=r["of"], label=r["label"], kind="measure", format=r["format"], unit=r["unit"],
                                decimals=r["decimals"], measure=r["of"], role="ratio"))
            a, b = self.meas[r["of"]]["label"], self.meas[r["to"]]["label"]
            same = f", both for the same {join_words(self.dims[d]['by_phrase'] for d in s['by'])}" if s["by"] else ""
            notes.append(f"Ratio: {a} ÷ {b}" + (" × 100" if r["as"] == "percent" else "") + same
                         + ", worked out from the totals, not from the rounded figures.")
        used_sources = []
        sql = self._cross(s, notes, used_sources) if s["cross"] else self._single(s, notes, used_sources)
        return dict(sql=sql, columns=columns, notes=notes, sources=used_sources, calc=s["calc"])

    def _ratio(self, s):
        """The ratio calculation's settings and column label, or None."""
        calc = s.get("calc")
        if not calc or calc["type"] != "ratio":
            return None
        cfg = self.calcs["ratio"]
        a, b = self.meas[calc["of"]]["label"], self.meas[calc["to"]]["label"]
        pct = calc["as"] == "percent"
        row = self.ratio_row(s["by"])
        return dict(calc, label=(cfg["percent_template"] if pct else cfg["label_template"]).format(a=a, b=b, row=row),
                    format="pct" if pct else "ratio", unit="%" if pct else "",
                    decimals=self.formats["pct"]["decimals"] if pct else cfg["decimals"])

    def ratio_row(self, by):
        """' (same state)': both figures of a ratio come from the same row. Nothing when there is one row."""
        if not by:
            return ""
        return self.calcs["ratio"].get("row_template", "").format(by=join_words(self.dims[d]["by_phrase"] for d in by))

    def _ratio_sql(self, r, expr):
        """expr(mid) is how each number is written at this point of the query."""
        a = expr(r["of"])
        a = a if re.fullmatch(r"\w+(\([^()]*\))?", a) else f"({a})"   # brackets only around a formula
        return f"{'100.0 * ' if r['as'] == 'percent' else ''}{a} / nullif({expr(r['to'])}, 0)"

    def _measure_sql(self, s, mid, expr):
        """A number as conditions see it: the ratio for the ratio's number, otherwise the number itself."""
        r = self._ratio(s)
        return self._ratio_sql(r, expr) if r and mid == r["of"] else expr(mid)

    def _round(self, expr, mid):
        return f"round({expr}, {self.formats[self.meas[mid]['format']]['decimals']})"

    def _order(self, s, aliases):
        by, show, sort = s["by"], s["show"], s["sort"]
        parts = []
        if sort:
            direction = "DESC" if sort.get("dir") == "desc" else "ASC"
            parts.append(f"{aliases[sort['field']]} {direction} NULLS LAST")
        elif "year" in by:
            parts.append(aliases["year"])
        elif by:
            parts.append(f"{aliases[show[0]]} DESC NULLS LAST")
        for d in by:
            if aliases[d] not in parts and not (sort and sort["field"] == d):
                parts.append(aliases[d])
        return parts

    def _tail(self, sql, s, aliases):
        order = self._order(s, aliases)
        if order:
            sql += "\nORDER BY " + ", ".join(order)
        if s["top"]:
            sql += f"\nLIMIT {s['top']}"
        return sql

    def _single(self, s, notes, used_sources, tail=True):
        source = s["sources"][0]
        filters = self.source_filters(source, s["filters"])
        used = list(s["by"]) + [d for d in filters if d not in s["by"]]
        table = self.pick_table(source, self.route(used))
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
            select.append(f"{self._round(self.meas[mid]['sql'], mid)} AS {alias}")
            aliases[mid] = alias
        r = self._ratio(s)
        if r:
            select.append(f"round({self._ratio_sql(r, lambda m: self.meas[m]['sql'])}, {r['decimals']}) AS {ident(r['label'])}")
            aliases[r["of"]] = ident(r["label"])
        sql = "SELECT " + ",\n       ".join(select) + "\n" + self.from_clause(table["name"], used)
        if where:
            sql += "\nWHERE " + "\n  AND ".join(where)
        if s["by"]:
            sql += "\nGROUP BY " + ", ".join(self.dims[d]["column"] for d in s["by"])
        if s["conditions"]:
            sql += "\nHAVING " + "\n   AND ".join(
                f"{self._measure_sql(s, c['measure'], lambda m: self.meas[m]['sql'])} {c['op']} {c['value']:g}"
                for c in s["conditions"])
        return self._tail(sql, s, aliases) if tail else sql

    def _cross(self, s, notes, used_sources, tail=True):
        """The full SQL, or with tail=False the CTEs and the final SELECT separately (for calculations)."""
        keys = s["by"]  # check() guarantees these are cross_source dimensions
        key_cols = [self.cross_dims[k]["key"] for k in keys]
        ctes = []
        for source in s["sources"]:
            prefix = f"{self.source_label(source)}: "
            filters = self.source_filters(source, s["filters"], notes, prefix)
            used = list(keys) + [d for d in filters if d not in keys]
            table = self.pick_table(source, self.route(used))
            where, year_used = self.where_for(source, table, keys, filters, notes, prefix)
            used_sources.append(dict(source=source, label=self.m["sources"][source]["long_label"],
                                     table=table["name"], year=year_used))
            sel = list(key_cols) + [f"{self.meas[m]['sql']} AS {m}" for m in s["show"] if self.meas[m]["source"] == source]
            cte = f"{source} AS (\n  SELECT " + ", ".join(sel) + "\n  " + self.from_clause(table["name"], used, "  ")
            if where:
                cte += "\n  WHERE " + "\n    AND ".join(where)
            if key_cols:
                cte += "\n  GROUP BY " + ", ".join(key_cols)
            ctes.append(cte + "\n)")
        years = {u["source"]: u["year"] for u in used_sources}
        notes.append(self.cross["year_note"].format(**years))
        for k in keys:
            if self.cross_dims[k].get("note"):
                notes.append(self.cross_dims[k]["note"])
        a, b = s["sources"]
        join = f"FROM {a} FULL JOIN {b} USING ({', '.join(key_cols)})" if key_cols else f"FROM {a} CROSS JOIN {b}"
        select, aliases, lookups = [], {}, []
        for k in keys:
            cd = self.cross_dims[k]
            if cd.get("label_table"):
                alias = f"lk_{k}"
                select.append(f"{alias}.{cd['label_column']} AS {ident(self.dims[k]['label'])}")
                aliases[k] = f"{alias}.{cd['label_column']}"
                lookups.append(f"JOIN {cd['label_table']} {alias} USING ({cd['key']})")
            else:
                col = cd["key"]
                select.append(f"{col} AS {ident(self.dims[k]['label'])}")
                aliases[k] = self.order_expr(k, col)
        for mid in s["show"]:
            alias = ident(self.measure_label(mid))
            select.append(f"{self._round(mid, mid)} AS {alias}")
            aliases[mid] = alias
        r = self._ratio(s)
        if r:
            select.append(f"round({self._ratio_sql(r, lambda m: m)}, {r['decimals']}) AS {ident(r['label'])}")
            aliases[r["of"]] = ident(r["label"])
        body = "SELECT " + ",\n       ".join(select) + "\n" + join
        for lk in lookups:
            body += "\n" + lk
        if not tail:
            return ctes, body
        sql = "WITH " + ",\n".join(ctes) + "\n" + body
        if s["conditions"]:
            sql += "\nWHERE " + "\n  AND ".join(f"{self._measure_sql(s, c['measure'], lambda m: m)} {c['op']} {c['value']:g}"
                                              for c in s["conditions"])
        return self._tail(sql, s, aliases)

    # ------------------------------------------------------------ calculations
    def _compile_calc(self, s, notes):
        """Run the question as a 'base' CTE, then calculate on top of it:
        change -> one column per year side by side, then the change; share -> each row's % of its total."""
        calc = s["calc"]
        cfg = self.calcs[calc["type"]]
        by = s["by"]
        inner = dict(s, conditions=[], sort=None, top=None, calc=None)
        picked = []
        if calc["type"] == "change":
            ydim = cfg["dimension"]
            inner["by"] = by + [ydim]
            inner["filters"] = {**s["filters"], ydim: [calc["from"], calc["to"]]}
        else:
            # shares are of the whole total; values picked for the 'across' category only choose which rows to show
            picked = s["filters"].get(calc["across"], [])
            inner["filters"] = {d: v for d, v in s["filters"].items() if d != calc["across"]}
        used_sources = []
        if s["cross"]:
            ctes, body = self._cross(inner, notes, used_sources, tail=False)
        else:
            ctes, body = [], self._single(inner, notes, used_sources, tail=False)
        ctes.append("base AS (\n" + "\n".join("  " + line for line in body.split("\n")) + "\n)")

        dim_cols = [ident(self.dims[d]["label"]) for d in by]
        columns = [dict(id=d, label=self.dims[d]["label"], kind="dim") for d in by]
        aliases = {d: self.order_expr(d, ident(self.dims[d]["label"])) for d in by}
        sel = list(dim_cols)

        if calc["type"] == "change":
            a, b = calc["from"], calc["to"]
            ycol = ident(self.dims[cfg["dimension"]]["label"])
            pivot = list(dim_cols)
            units = set()
            for mid in s["show"]:
                m, label = self.meas[mid], self.measure_label(mid)
                ch = cfg["change"][m["format"]]
                fa, fb = ident(f"{label} {a}"), ident(f"{label} {b}")
                pivot += [f"max({ident(label)}) FILTER (WHERE {ycol} = {lit(y)}) AS {col}" for y, col in ((a, fa), (b, fb))]
                if ch["kind"] == "percent":
                    fmt = "pct"
                    expr = f"100.0 * ({fb} - {fa}) / nullif({fa}, 0)"
                else:
                    fmt = m["format"]
                    expr = f"{fb} - {fa}"
                clabel = ch["label"].format(label=m["label"])
                sel += [fa, fb, f"round({expr}, {self.formats[fmt]['decimals']}) AS {ident(clabel)}"]
                aliases[mid] = ident(clabel)
                base_col = dict(kind="measure", format=m["format"], unit=m["unit"], measure=mid)
                columns += [dict(base_col, id=f"{mid}@from", label=f"{label} {a}", role="from", year=a),
                            dict(base_col, id=f"{mid}@to", label=f"{label} {b}", role="to", year=b),
                            dict(id=mid, label=clabel, kind="measure", format=fmt, unit=ch["unit"] or m["unit"],
                                 measure=mid, role="change")]
                units.add(ch["phrase"])
            ctes.append("years AS (\n  SELECT " + ",\n         ".join(pivot) + "\n  FROM base"
                        + (f"\n  GROUP BY {', '.join(dim_cols)}" if dim_cols else "") + "\n)")
            ctes.append("calc AS (\n  SELECT " + ",\n         ".join(sel) + "\n  FROM years\n)")
            how = []
            if "percentage points" in units:
                how.append("rates in percentage points")
            if "%" in units:
                how.append("counts in %")
            notes.append(f"Change: {b} compared with {a}" + (f" ({', '.join(how)})" if how else "") + ".")
            used = set(by) | set(s["filters"])
            for n in cfg.get("notes", []):
                if a < n["before"] and (not n.get("dims") or used & set(n["dims"])):
                    notes.append(n["text"])
            for u in used_sources:
                u["year"] = f"{a} and {b}"
        else:
            across = calc["across"]
            total = self.dims[across].get("share_total", "the total")   # "the India total": what the % is of
            part = [ident(self.dims[d]["label"]) for d in by if d != across]
            over = f"PARTITION BY {', '.join(part)}" if part else ""
            for mid in s["show"]:
                m, label = self.meas[mid], self.measure_label(mid)
                slabel = cfg["label_template"].format(label=m["label"], total=total)
                sel += [ident(label), f"round(100.0 * {ident(label)} / nullif(sum({ident(label)}) OVER ({over}), 0), "
                                      f"{self.formats['pct']['decimals']}) AS {ident(slabel)}"]
                aliases[mid] = ident(slabel)
                columns += [dict(id=f"{mid}@value", label=label, kind="measure", format=m["format"], unit=m["unit"],
                                 measure=mid, role="value"),
                            dict(id=mid, label=slabel, kind="measure", format="pct", unit="%", measure=mid, role="share")]
            ctes.append("calc AS (\n  SELECT " + ",\n         ".join(sel) + "\n  FROM base\n)")
            within = [self.dims[d]["by_phrase"] for d in by if d != across]
            bp = self.dims[across]["by_phrase"]
            notes.append(f"Share: each {bp}'s % of {total} (each number's own total: all {plural(bp)} added up)"
                         + (f", within each {join_words(within)}" if within else "") + ".")
            if picked:
                notes.append(f"Shares are of the total for every {self.dims[across]['by_phrase']}; "
                             f"only the ones picked are shown.")

        sql = "WITH " + ",\n".join(ctes) + "\nSELECT *\nFROM calc"
        where = [f"{aliases[c['measure']]} {c['op']} {c['value']:g}" for c in s["conditions"]]
        if picked:
            where.insert(0, f"{ident(self.dims[calc['across']]['label'])} IN ({', '.join(lit(v) for v in picked)})")
        if where:
            sql += "\nWHERE " + "\n  AND ".join(where)
        return dict(sql=self._tail(sql, s, aliases), columns=columns, notes=notes, sources=used_sources, calc=calc)


# ------------------------------------------------------------ engine helpers (shared by server, checks and tests)
def discover_values(con, model):
    """Distinct non-total values of every dimension, per source, in display order; latest year per source."""
    values, latest = {}, {}
    for dim, d in model["dimensions"].items():
        values[dim] = {}
        for source in d["sources"]:
            col = d["column"]
            if d.get("lookup"):
                sql = f"SELECT DISTINCT {col} FROM {d['lookup']['table']} WHERE {col} IS NOT NULL"
            else:
                tables = [t for t in model["sources"][source]["tables"] if dim in t["dims"]]
                if not tables:
                    continue
                where = ""
                if "total" in d:
                    where = "WHERE " + (d.get("leaf_sql") or f"{col} <> {lit(d['total']['value'])}")
                sql = f"SELECT DISTINCT {col} FROM {tables[-1]['name']} {where}"
            rows = [r[0] for r in con.execute(sql).fetchall()]
            order = d.get("order")
            if order:
                rows.sort(key=lambda v: (order.index(v) if v in order else len(order), str(v)))
            else:
                rows.sort(key=str)
            values[dim][source] = rows
    for source, s in model["sources"].items():
        t = s["tables"][0]["name"]
        latest[source] = con.execute(f"SELECT year FROM {t} ORDER BY year_start DESC LIMIT 1").fetchone()[0]
    return values, latest


def map_lookup(con, model):
    """For the map: every state code with its name, region and every spelling the sources use for it
    (PLFS reports code 25 as two territories)."""
    mp = model.get("map")
    if not mp:
        return None
    key, sdim = mp["key"], model["dimensions"]["state"]
    out = {}
    for code, name, region in con.execute(
            f"SELECT {key}, {mp['name_column']}, {mp['region_column']} FROM {mp['table']} WHERE {sdim['leaf_sql']}").fetchall():
        out[code] = dict(code=code, name=name, region=region, names=[name])
    for src in model["sources"].values():
        for t in src["tables"]:
            if "state" not in t["dims"]:
                continue
            for code, name in con.execute(
                    f"SELECT DISTINCT {key}, {sdim['column']} FROM {t['name']} WHERE {sdim['leaf_sql']}").fetchall():
                if code in out and name not in out[code]["names"]:
                    out[code]["names"].append(name)
    return list(out.values())
