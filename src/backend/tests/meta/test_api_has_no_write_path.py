"""A-9: the API unit adds no migration and no write path -- asserted, not assumed.

Two structural checks over what the unit actually contains, so the property holds for the code
that exists rather than for the diff of one moment:

  * no module under app/api (other than the existing readiness probe's SELECT 1) imports a
    database driver or contains a data-modifying statement;
  * no served route can change anything: every non-GET operation is a contract-only stub that
    answers 501 and touches no storage.
"""

import ast
import re
from pathlib import Path

import pytest

from app.api.routers.contract_only import CONTRACT_ONLY
from tests.api.conftest import make_client

pytestmark = pytest.mark.req("DATA-01", level="foundation")

API = Path(__file__).resolve().parents[2] / "app" / "api"
DRIVERS = {"psycopg", "sqlalchemy", "alembic", "asyncpg", "sqlite3", "redis"}
WRITE_SQL = re.compile(
    r"\b(INSERT\s+INTO|UPDATE\s+\w+\s+SET|DELETE\s+FROM|TRUNCATE|CREATE\s+TABLE|ALTER\s+TABLE|DROP\s+TABLE)\b",
    re.IGNORECASE,
)
# The only modules that may import a driver: Phase 1's readiness probe (SELECT 1, PING) and the
# Postgres session reader (SELECTs). Both are checked below for the absence of any write.
ALLOWED_DRIVER_USERS = {"probes.py", "postgres_readers.py"}


def _modules():
    return [p for p in API.rglob("*.py") if p.name not in ALLOWED_DRIVER_USERS]


def test_no_api_module_imports_a_database_driver():
    offenders = []
    for path in _modules():
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            offenders += [f"{path.name}: {n}" for n in names if n.split(".")[0] in DRIVERS]
    assert offenders == []


def test_no_api_module_contains_a_data_modifying_statement():
    offenders = [p.name for p in _modules() if WRITE_SQL.search(p.read_text(encoding="utf-8"))]
    assert offenders == []


def test_the_exempt_modules_only_read():
    for name, marker in (("probes.py", "SELECT 1"), ("postgres_readers.py", "SELECT")):
        text = (API / name).read_text(encoding="utf-8")
        assert not WRITE_SQL.search(text), f"{name} contains a data-modifying statement"
        assert marker in text
    # Every SQL string the reader contains (docstrings excluded) is a SELECT.
    tree = ast.parse((API / "postgres_readers.py").read_text(encoding="utf-8"))
    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(getattr(node.body[0], "value", None), ast.Constant)
    }
    sql = [
        n.value
        for n in ast.walk(tree)
        if isinstance(n, ast.Constant)
        and isinstance(n.value, str)
        and id(n) not in docstrings
        and re.search(r"\b(SELECT|INSERT|UPDATE|DELETE|FROM)\b", n.value)
    ]
    assert sql, "expected the reader to contain SQL"
    assert not [q for q in sql if re.search(r"\b(INSERT|UPDATE|DELETE|TRUNCATE)\b", q)]


def test_api_modules_do_not_open_files_for_writing():
    offenders = []
    for path in _modules():
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "open":
                mode = ast.unparse(node.args[1]) if len(node.args) > 1 else "'r'"
                if any(c in mode for c in "wax+"):
                    offenders.append(path.name)
            if isinstance(node, ast.Attribute) and node.attr in {
                "write_text",
                "write_bytes",
                "unlink",
                "mkdir",
            }:
                offenders.append(f"{path.name}.{node.attr}")
    assert offenders == []


# Wave 4 MR-C (record §8.1) serves three writes. Each is ONE granted procedure called from
# app/evaluation/commands.py -- outside app/api, so every check above still holds for app/api.
EVALUATION_WRITES = {
    ("post", "/api/backtests"): "create_backtest_run",
    ("post", "/api/eval-datasets"): "create_eval_dataset",
    ("post", "/api/eval-datasets/{id}/freeze"): "freeze_eval_dataset",
}
COMMANDS = API.parent / "evaluation" / "commands.py"
# Revision 2.14 row 5: one more write, the same shape -- one granted procedure, outside app/api.
CAPTURE_WRITES = {("post", "/api/capture-requests"): "request_capture_session"}
CAPTURE_QUEUE = API.parent / "ingest" / "capture_queue.py"


def test_every_non_get_operation_is_a_stub_or_a_granted_procedure():
    paths = make_client().app.openapi()["paths"]
    writes = {
        (method, path)
        for path, item in paths.items()
        for method in item
        if method in {"post", "put", "patch", "delete"}
    }
    stub_writes = {(m.lower(), p) for m, p, _, _ in CONTRACT_ONLY if m != "GET"}
    assert stub_writes == {("put", "/api/config"), ("put", "/api/prefs")}
    assert writes == stub_writes | set(EVALUATION_WRITES) | set(CAPTURE_WRITES), (
        "an unaccounted write route exists"
    )


def test_the_capture_write_only_calls_its_granted_procedure():
    text = CAPTURE_QUEUE.read_text(encoding="utf-8")
    assert not WRITE_SQL.search(text)
    called = set(re.findall(r"SELECT (\w+)\(", text))
    assert called == set(CAPTURE_WRITES.values())


def test_the_evaluation_writes_only_call_their_granted_procedures():
    """No INSERT, UPDATE or DELETE: every statement is `SELECT <procedure>(` and the procedures
    are exactly the three the API's role is granted (record §18 grants)."""
    tree = ast.parse(COMMANDS.read_text(encoding="utf-8"))
    sql = [
        n.value
        for n in ast.walk(tree)
        if isinstance(n, ast.Constant)
        and isinstance(n.value, str)
        and re.match(r"\s*SELECT\b", n.value)
    ]
    assert not WRITE_SQL.search(COMMANDS.read_text(encoding="utf-8"))
    called = {m.group(1) for q in sql for m in [re.match(r"\s*SELECT (\w+)\(", q)] if m}
    assert called == set(EVALUATION_WRITES.values())
