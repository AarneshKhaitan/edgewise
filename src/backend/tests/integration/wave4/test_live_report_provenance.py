"""The bounded live session's report names the policy it actually ran under, and only its own venues.

Revision 2.13: the report's policy block is built from the `--policy` file the session read — its
repository-relative path, the SHA-256 of those exact bytes, and that file's threshold reference and
values — never a hard-coded path; a policy outside the repository is refused before any session or
public call. The venue section covers the venues that took part in the session, including those
whose attempts failed or never got a result, and no unrelated venue in the database.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from app.core.config import Settings
from app.ingest import live_session
from app.ingest.live_session import REPO_ROOT, policy_provenance, session_venues
from tests.support import rows
from tests.support.db import connect

pytestmark = [pytest.mark.requires_services, pytest.mark.req("REP-03", level="foundation")]

DEMO = REPO_ROOT / "config" / "wave4" / "demo-policy-0.01.json"
APPROVED = REPO_ROOT / "config" / "wave4" / "live-policy-v2.json"  # rev 2.13 row 9
HISTORY = REPO_ROOT / "config" / "wave2" / "live-policy-v1.json"


def test_the_report_identifies_the_demo_policy_it_ran_under():
    raw = DEMO.read_bytes()
    policy = json.loads(raw)
    block = policy_provenance(DEMO, raw, policy)
    assert block == {
        "path": "config/wave4/demo-policy-0.01.json",
        "sha256": hashlib.sha256(raw).hexdigest(),
        "threshold_ref": "wave4-demo-policy-v1-0.01-provisional",
        "values": policy["values"],
    }
    assert block["values"]["detector_threshold"] == "0.01"  # explicitly the experimental demo value
    assert "provisional" in block["threshold_ref"] and policy["screening_label"] == "experimental"
    approved = json.loads(APPROVED.read_bytes())
    assert approved["values"]["detector_threshold"] == "0.01"  # v2 adopts the same threshold...
    other = policy_provenance(APPROVED, APPROVED.read_bytes(), approved)
    assert other["path"] == "config/wave4/live-policy-v2.json"
    assert other["sha256"] != block["sha256"]  # ...but is a different, separately versioned file
    assert other["threshold_ref"].startswith("wave2-live-policy-v2@")
    history = json.loads(HISTORY.read_bytes())
    assert history["values"]["detector_threshold"] == "0.05"  # v1 is kept, unchanged, as history
    assert {k: v for k, v in approved["values"].items() if k != "detector_threshold"} == {
        k: v for k, v in history["values"].items() if k != "detector_threshold"
    }  # v2 changed the threshold and nothing else


def test_a_relative_path_resolves_to_the_same_record(monkeypatch):
    monkeypatch.chdir(REPO_ROOT / "src" / "backend")
    relative = Path("..") / ".." / "config" / "wave4" / "demo-policy-0.01.json"
    raw = relative.read_bytes()
    assert policy_provenance(relative, raw, json.loads(raw))["path"] == (
        "config/wave4/demo-policy-0.01.json"
    )


def test_a_policy_outside_the_repository_is_refused_without_echoing_its_path(tmp_path):
    outside = tmp_path / "secret-dir" / "policy.json"
    outside.parent.mkdir()
    outside.write_bytes(DEMO.read_bytes())
    with pytest.raises(ValueError) as refused:
        policy_provenance(outside, outside.read_bytes(), json.loads(outside.read_bytes()))
    assert "inside the repository" in str(refused.value)
    assert "secret-dir" not in str(refused.value)


def test_the_session_command_refuses_it_before_any_session_exists(fresh_db, tmp_path, monkeypatch):
    outside = tmp_path / "policy.json"
    outside.write_bytes(DEMO.read_bytes())
    settings = Settings(
        _env_file=None,
        environment="development",
        database_url=fresh_db,
        redis_url="redis://unused:6379/0",
        blob_uri=(tmp_path / "blobs").as_uri(),
    )
    monkeypatch.setattr(live_session, "load_settings", lambda: settings)
    monkeypatch.setattr(
        live_session,
        "plan_session",
        lambda *a, **k: pytest.fail("a session was planned for an unversioned policy"),
    )
    with pytest.raises(SystemExit, match="inside the repository"):
        live_session.main(
            [
                "--wave2-live-session",
                "--execute",
                "--policy",
                str(outside),
                "--mapping",
                str(REPO_ROOT / "config" / "wave2" / "fomc-2026-10-mapping-v1.json"),
                "--report",
                str(tmp_path / "report.json"),
            ]
        )
    with connect(fresh_db, autocommit=True) as conn:
        assert conn.execute("SELECT count(*) FROM collection_sessions").fetchone()[0] == 0


def _slug(conn, provider: int) -> str:
    return conn.execute("SELECT slug FROM venues WHERE provider_id = %s", (provider,)).fetchone()[0]


def test_the_venue_section_is_the_sessions_venues_only(fresh_db):
    with connect(fresh_db, autocommit=True) as conn:
        sid = rows.new_session(conn, "active")
        answered, timed_out, silent = (rows.new_provider(conn) for _ in range(3))
        ok_attempt = rows.new_attempt(conn, sid, answered)
        rows.new_result(conn, ok_attempt, sid, "ok")
        rows.new_response(conn, ok_attempt, sid)
        rows.new_result(conn, rows.new_attempt(conn, sid, timed_out), sid, "timeout")
        rows.new_attempt(conn, sid, silent)  # never answered
        unrelated = [rows.new_provider(conn) for _ in range(2)]
        other_session = rows.new_session(conn, "active")
        rows.new_attempt(conn, other_session, unrelated[0])  # takes part in a DIFFERENT session
        for provider in unrelated:
            rows.new_attempt(conn, other_session, provider)
        venues = session_venues(conn, session_id=sid, derivation_id=0, deadline=140)
        expected = {_slug(conn, p): p for p in (answered, timed_out, silent)}
        unrelated_slugs = {_slug(conn, p) for p in unrelated}
    assert set(venues) == set(expected)
    assert not unrelated_slugs & set(venues)
    a, t, s = (venues[_slug_of] for _slug_of in expected)
    assert (a["attempts"], a["attempt_outcomes"], a["responses"]) == (1, {"ok": 1}, 1)
    assert (t["attempts"], t["attempt_outcomes"], t["health"]) == (1, {"timeout": 1}, "degraded")
    assert (s["attempts"], s["attempts_without_result"], s["responses"]) == (1, 1, 0)
    assert s["health"] == "degraded"  # silent is reported, never dropped or shown as healthy
