"""Shared fixtures.

Unit tests use tests/fixtures/values.json (category values only, no data rows), so they run anywhere,
including GitHub Actions. Tests that need the real data use the `con` / `live` fixtures, which skip
when query_builder/data/*.parquet is missing (the CSVs aren't in the repository).
"""
import copy, json, os, sys
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
QB = os.path.dirname(HERE)
sys.path.insert(0, QB)

from compiler import Compiler, discover_values, load_model  # noqa: E402

DATA_DIR = os.path.join(QB, "data")
HAS_DATA = os.path.isdir(DATA_DIR) and any(f.endswith(".parquet") for f in os.listdir(DATA_DIR))


def spec(**kw):
    base = {"show": [], "by": [], "filters": {}, "conditions": []}
    base.update(kw)
    return base


@pytest.fixture(scope="session")
def model():
    return load_model()


@pytest.fixture(scope="session")
def fixture_values():
    with open(os.path.join(HERE, "fixtures", "values.json"), encoding="utf-8") as fh:
        return json.load(fh)


@pytest.fixture
def comp(model, fixture_values):
    return Compiler(copy.deepcopy(model), fixture_values["values"], fixture_values["latest_year"])


@pytest.fixture
def make_compiler(model, fixture_values):
    """Build a compiler from a modified copy of the model: make_compiler(lambda m: ...)."""
    def build(mutate):
        m = copy.deepcopy(model)
        mutate(m)
        return Compiler(m, fixture_values["values"], fixture_values["latest_year"])
    return build


@pytest.fixture(scope="session")
def con():
    if not HAS_DATA:
        pytest.skip("needs query_builder/data/*.parquet (run warehouse/build_duckdb.py and query_builder/export_data.py)")
    from model_check import open_db
    return open_db(DATA_DIR)


@pytest.fixture(scope="session")
def live(model, con):
    values, latest = discover_values(con, model)
    return Compiler(model, values, latest)


@pytest.fixture
def run(live, con):
    """Compile a spec and run it: returns (rows as dicts keyed by column id, compiled output)."""
    def go(s):
        out = live.compile(s)
        ids = [c["id"] for c in out["columns"]]
        rows = [dict(zip(ids, r)) for r in con.execute(out["sql"]).fetchall()]
        return rows, out
    return go
