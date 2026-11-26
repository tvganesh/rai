#!/usr/bin/env python3
"""Local server for the RAI query builder prototype.

Usage (from RAI/):  .venv/bin/python query_builder/server.py [--port 8765] [--no-browser]
Then open http://127.0.0.1:8765

Endpoints:
  GET  /api/model   semantic model + available values for every category
  POST /api/query   {spec} -> {sql, columns, rows, notes, sources, elapsed_ms}
Everything else is served from ./static.
"""
import argparse, json, os, threading, time, webbrowser
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
import duckdb
from compiler import Compiler, SpecError, load_model

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
STATIC = os.path.join(HERE, "static")


def open_db():
    con = duckdb.connect(":memory:")
    for fn in sorted(os.listdir(DATA)):
        if fn.endswith(".parquet"):
            name = fn[:-8]
            path = os.path.join(DATA, fn).replace("'", "''")
            con.execute(f"CREATE VIEW {name} AS SELECT * FROM read_parquet('{path}')")
    return con


def discover_values(con, model):
    """Distinct non-total values of every dimension, per source, in display order."""
    values, latest = {}, {}
    for dim, d in model["dimensions"].items():
        values[dim] = {}
        for source in d["sources"]:
            tables = [t for t in model["sources"][source]["tables"] if dim in t["dims"]]
            table = tables[-1]["name"]
            col = d["column"]
            where = ""
            if "total" in d:
                where = "WHERE " + (d.get("leaf_sql") or f"{col} <> 'All'")
            rows = [r[0] for r in con.execute(f"SELECT DISTINCT {col} FROM {table} {where}").fetchall()]
            order = d.get("order")
            if order:
                rows.sort(key=lambda v: order.index(v) if v in order else len(order))
            else:
                rows.sort()
            values[dim][source] = rows
    for source, s in model["sources"].items():
        t = s["tables"][0]["name"]
        latest[source] = con.execute(f"SELECT year FROM {t} ORDER BY year_start DESC LIMIT 1").fetchone()[0]
    return values, latest


class App:
    def __init__(self):
        self.model = load_model()
        self.con = open_db()
        self.lock = threading.Lock()
        self.values, self.latest = discover_values(self.con, self.model)
        self.compiler = Compiler(self.model, self.values, self.latest)

    def model_payload(self):
        return dict(model=self.model, values=self.values, latest_year=self.latest)

    def query(self, spec):
        out = self.compiler.compile(spec)
        t0 = time.perf_counter()
        cur = self.con.cursor()
        rows = cur.execute(out["sql"]).fetchall()
        out["elapsed_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        out["rows"] = [list(r) for r in rows]
        return out


class Handler(SimpleHTTPRequestHandler):
    app = None

    def __init__(self, *a, **kw):
        super().__init__(*a, directory=STATIC, **kw)

    def log_message(self, fmt, *args):
        if "/api/" in (args[0] if args else ""):
            super().log_message(fmt, *args)

    def send_json(self, obj, status=200):
        body = json.dumps(obj, default=str).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def end_headers(self):
        if not self.path.startswith("/api/"):
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def do_GET(self):
        if self.path == "/api/model":
            return self.send_json(self.app.model_payload())
        return super().do_GET()

    def do_POST(self):
        if self.path != "/api/query":
            return self.send_json({"error": "Not found"}, 404)
        try:
            n = int(self.headers.get("Content-Length", 0))
            spec = json.loads(self.rfile.read(n) or b"{}")
            return self.send_json(self.app.query(spec))
        except SpecError as e:
            return self.send_json({"error": str(e), "kind": "spec"}, 400)
        except Exception as e:  # show the problem in the UI instead of failing silently
            return self.send_json({"error": f"Query failed: {e}", "kind": "server"}, 500)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()
    Handler.app = App()
    srv = None
    for port in range(args.port, args.port + 20):  # use the next free port if this one is taken
        try:
            srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
            break
        except OSError:
            continue
    if srv is None:
        raise SystemExit(f"No free port between {args.port} and {args.port + 19}.")
    url = f"http://127.0.0.1:{port}"
    print(f"RAI query builder running at {url}  (Ctrl+C to stop)")
    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
