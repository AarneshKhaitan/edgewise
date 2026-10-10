import pytest
from fastapi.testclient import TestClient

from app.api.app import create_app
from app.core.config import Settings

pytestmark = pytest.mark.req("MON-01", level="foundation")


def test_health_contract_with_no_dependencies():
    app = create_app(Settings(_env_file=None, git_sha="abc1234"), probes=[])
    r = TestClient(app).get("/health")
    assert r.status_code == 200
    assert set(r.json()) == {"status", "service", "version", "environment", "git_sha"}
    assert r.json()["status"] == "ok" and r.json()["git_sha"] == "abc1234"


def test_request_id_is_propagated_or_generated():
    client = TestClient(create_app(Settings(_env_file=None), probes=[]))
    assert client.get("/health", headers={"X-Request-Id": "abc"}).headers["X-Request-Id"] == "abc"
    assert client.get("/health").headers["X-Request-Id"]
