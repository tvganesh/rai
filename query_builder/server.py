#!/usr/bin/env python3
"""Local server for the Responsible AI Question Builder prototype.

Usage (from RAI/):  .venv/bin/python query_builder/server.py [--port 8765] [--no-browser]
Then open the address it prints (http://127.0.0.1:8765, or the next free port).

Endpoints:
  GET  /api/model   semantic model + available values for every category + state lookup for the map
  POST /api/query   {spec} -> {sql, columns, rows, notes, sources, elapsed_ms, available}
                    (on a question that can't run yet: {error, kind, available})
  GET  /api/saved   saved questions (saved_questions.json), each with 'problem' if it no longer runs
  POST /api/saved   {title, spec, display} -> the saved question
  DELETE /api/saved/<id>
  POST /api/ask     {text} -> {spec, display, note, problem}: a plain-English question turned into a spec
                    by a local model through Ollama, or Claude (see ask.py)
Everything else is served from ./static.
"""
import argparse, json, os, sys, threading, time, webbrowser
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from envfile import load_env
ENV_NAMES = load_env()   # .env (e.g. RAI_ASK_PROVIDER, ANTHROPIC_API_KEY), read before ask.py reads the settings
from ask import AskError, Asker, OllamaBackend, provider_status
from compiler import Compiler, SpecError, discover_values, load_model, map_lookup
from model_check import check_model, open_db
from saved import SavedError, SavedStore

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(HERE, "static")


class App:
    def __init__(self):
        self.model = load_model()
        self.con = open_db()
        errors, warnings = check_model(self.model, self.con)
        for w in warnings:
            print(f"  [model warning] {w}", flush=True)
        if errors:
            for e in errors:
                print(f"  [model error] {e}", flush=True)
            sys.exit("semantic_model.json has errors; fix them and start again.")
        self.values, self.latest = discover_values(self.con, self.model)
        self.compiler = Compiler(self.model, self.values, self.latest)
        self.map_states = map_lookup(self.con, self.model)
        self.saved = SavedStore(self.compiler)
        if ENV_NAMES:
            print(f"  Settings read from .env: {', '.join(ENV_NAMES)}", flush=True)
        self.ask_problem = provider_status()
        self.asker = None if self.ask_problem else Asker(self.model, self.values, self.latest, self.compiler)
        if self.asker:
            print(f"  Plain-English questions: {self.asker.backend.name} ({self.asker.backend.model})", flush=True)

    def model_payload(self):
        return dict(model=self.model, values=self.values, latest_year=self.latest, map_states=self.map_states,
                    ask=dict(enabled=self.asker is not None, reason=self.ask_problem,
                             name=self.asker.name if self.asker else None,
                             model=self.asker.backend.model if self.asker else None,
                             local=isinstance(self.asker.backend, OllamaBackend) if self.asker else None))

    def query(self, spec):
        available = self.compiler.availability(spec)
        out = self.compiler.compile(spec)
        t0 = time.perf_counter()
        rows = self.con.cursor().execute(out["sql"]).fetchall()
        out["elapsed_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        out["rows"] = [list(r) for r in rows]
        out["available"] = available
        return out


class Handler(SimpleHTTPRequestHandler):
    app = None

    def __init__(self, *a, **kw):
        super().__init__(*a, directory=STATIC, **kw)

    def log_message(self, fmt, *args):
        pass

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
        if self.path == "/api/saved":
            return self.send_json({"questions": self.app.saved.list()})
        return super().do_GET()

    def read_json(self, limit=200_000):
        n = int(self.headers.get("Content-Length", 0))
        if n > limit:
            raise ValueError("Request too large")
        return json.loads(self.rfile.read(n) or b"{}")

    def do_DELETE(self):
        if not self.path.startswith("/api/saved/"):
            return self.send_json({"error": "Not found"}, 404)
        try:
            self.app.saved.delete(self.path.rsplit("/", 1)[1])
            return self.send_json({"ok": True})
        except SavedError as e:
            return self.send_json({"error": str(e)}, 404)

    def do_POST(self):
        if self.path == "/api/saved":
            try:
                body = self.read_json()
                return self.send_json(self.app.saved.add(body.get("title"), body.get("spec"), body.get("display")))
            except (SavedError, ValueError) as e:
                return self.send_json({"error": str(e)}, 400)
        if self.path == "/api/ask":
            if self.app.asker is None:
                return self.send_json({"error": self.app.ask_problem}, 503)
            try:
                return self.send_json(self.app.asker.ask(self.read_json(10_000).get("text")))
            except (AskError, ValueError) as e:
                return self.send_json({"error": str(e)}, 400)
            except Exception as e:   # show the problem in the UI instead of failing silently
                return self.send_json({"error": f"Asking {self.app.asker.name} failed: {e}"}, 500)
        if self.path != "/api/query":
            return self.send_json({"error": "Not found"}, 404)
        spec = {}
        try:
            spec = self.read_json()
            return self.send_json(self.app.query(spec))
        except SpecError as e:
            return self.send_json({"error": str(e), "kind": "spec", "available": self._available(spec)}, 400)
        except Exception as e:  # show the problem in the UI instead of failing silently
            return self.send_json({"error": f"Query failed: {e}", "kind": "server", "available": self._available(spec)}, 500)

    def _available(self, spec):
        try:
            return self.app.compiler.availability(spec)
        except Exception:
            return None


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
    print(f"Responsible AI Question Builder running at {url}  (Ctrl+C to stop)", flush=True)
    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
