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
ALLOWED_DRIVER_USERS = {
    "probes.py"
}  # Phase 1's /ready SELECT 1 and PING; read-only by construction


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


def test_the_probe_module_is_the_only_exemption_and_it_only_reads():
    text = (API / "probes.py").read_text(encoding="utf-8")
    assert not WRITE_SQL.search(text)
    assert "SELECT 1" in text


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


def test_every_non_get_operation_is_a_contract_only_stub():
    paths = make_client().app.openapi()["paths"]
    writes = {
        (method, path)
        for path, item in paths.items()
        for method in item
        if method in {"post", "put", "patch", "delete"}
    }
    stub_writes = {(m.lower(), p) for m, p, _, _ in CONTRACT_ONLY if m != "GET"}
    assert writes == stub_writes, "a write route exists that is not a 501 stub"
    assert len(writes) == 5
