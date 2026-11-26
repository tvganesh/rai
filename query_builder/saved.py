"""Saved questions: a small named library kept in query_builder/saved_questions.json.

Each entry is {id, title, spec, display, created}. The file is plain JSON so a team can commit and share it.
Entries are checked against the current model when listed, so a question that no longer compiles (after a
model change) is flagged with the reason instead of failing when opened.
"""
import json, os, threading, time, uuid

from compiler import SpecError

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_PATH = os.path.join(HERE, "saved_questions.json")
MAX_TITLE = 120
MAX_ITEMS = 500
DISPLAYS = {"auto", "bar", "line", "scatter", "map"}
SPEC_KEYS = ("show", "by", "filters", "conditions", "sort", "top", "calc")


class SavedError(ValueError):
    pass


class SavedStore:
    def __init__(self, compiler, path=DEFAULT_PATH):
        self.compiler = compiler
        self.path = path
        self.lock = threading.Lock()

    # ------------------------------------------------------------ file
    def _read(self):
        if not os.path.exists(self.path):
            return []
        with open(self.path, encoding="utf-8") as fh:
            data = json.load(fh)
        return data.get("questions", []) if isinstance(data, dict) else []

    def _write(self, items):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"version": 1, "questions": items}, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp, self.path)   # atomic: a crash never leaves a half-written library

    # ------------------------------------------------------------ helpers
    @staticmethod
    def clean_spec(spec):
        if not isinstance(spec, dict):
            raise SavedError("A saved question needs a question to save.")
        return {k: spec[k] for k in SPEC_KEYS if spec.get(k) not in (None, [], {})}

    def problem(self, spec):
        """Why this question can't run with the current model, or None."""
        try:
            self.compiler.compile(spec)
            return None
        except SpecError as e:
            return str(e)

    # ------------------------------------------------------------ API
    def list(self):
        with self.lock:
            items = self._read()
        return [dict(it, problem=self.problem(it["spec"])) for it in items]

    def add(self, title, spec, display="auto"):
        title = " ".join(str(title or "").split())
        if not title:
            raise SavedError("Give the question a name.")
        if len(title) > MAX_TITLE:
            raise SavedError(f"Keep the name under {MAX_TITLE} characters.")
        spec = self.clean_spec(spec)
        reason = self.problem(spec)
        if reason:
            raise SavedError(f"This question can't be saved yet: {reason}")
        display = display if display in DISPLAYS else "auto"
        with self.lock:
            items = self._read()
            if len(items) >= MAX_ITEMS:
                raise SavedError(f"The library is full ({MAX_ITEMS} questions). Delete some first.")
            same = next((it for it in items if it["title"].lower() == title.lower()), None)
            if same:
                raise SavedError(f"A saved question is already called “{same['title']}”. Pick another name.")
            item = dict(id=uuid.uuid4().hex[:12], title=title, spec=spec, display=display,
                        created=time.strftime("%Y-%m-%d %H:%M"))
            items.append(item)
            self._write(items)
        return dict(item, problem=None)

    def delete(self, item_id):
        with self.lock:
            items = self._read()
            kept = [it for it in items if it["id"] != item_id]
            if len(kept) == len(items):
                raise SavedError("That saved question doesn't exist.")
            self._write(kept)
