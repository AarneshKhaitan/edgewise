"""Wave 4 dashboard: capture sessions requested from the UI, and the demo origin.

Revision ID: 0021_capture_requests
Revises: 0020_discrepancy_observed_at

`collection_sessions.origin` says where a session's venue bodies came from: `live` (the venues'
public APIs) or `demo` (simulated order books for the demo markets, generated with no network
call). It is set when the session is planned and never changes, so every row derived
from a session -- snapshots, discrepancies, episodes, dataset cases -- inherits an origin no client
can relabel (WAVE-04-ACCEPTANCE revision 2.14, rows 5-6). Existing sessions were all live captures.

`capture_requests` is the queue between the dashboard and the capture worker: an administrator
requests a bounded session through one granted procedure, the worker claims it, attaches the session
it planned, and finishes it. At most one request is open at a time, so two clicks never run two
captures against the venues at once.

Feed health binds to the latest **live** session only: a demo session's simulated responses must
never make a venue look up, degraded or down. `evaluate_feed_health` is redefined from its own
stored definition with that one predicate added, so its 0018 settings are kept.
"""

from alembic import op

revision = "0021_capture_requests"
down_revision = "0020_discrepancy_observed_at"
branch_labels = None
depends_on = None

MAX_MINUTES = 5  # live_session.MAX_SESSION_MINUTES

UPGRADE = f"""
ALTER TABLE collection_sessions ADD COLUMN origin text NOT NULL DEFAULT 'live'
  CONSTRAINT collection_sessions_origin CHECK (origin IN ('live', 'demo'));

CREATE FUNCTION collection_session_origin_fixed() RETURNS trigger LANGUAGE plpgsql AS $fn$
BEGIN
  IF NEW.origin IS DISTINCT FROM OLD.origin THEN
    RAISE EXCEPTION 'session % origin is fixed when it is planned', OLD.id
      USING ERRCODE = 'restrict_violation';
  END IF;
  RETURN NEW;
END $fn$;
CREATE TRIGGER collection_sessions_origin_fixed BEFORE UPDATE OF origin ON collection_sessions
  FOR EACH ROW EXECUTE FUNCTION collection_session_origin_fixed();

CREATE TABLE capture_requests (
  id             bigserial PRIMARY KEY,
  requested_by   bigint NOT NULL REFERENCES analysts (id) ON DELETE RESTRICT,
  origin         text NOT NULL CHECK (origin IN ('live', 'demo')),
  minutes        int NOT NULL CHECK (minutes BETWEEN 1 AND {MAX_MINUTES}),
  state          text NOT NULL DEFAULT 'requested'
                   CHECK (state IN ('requested', 'running', 'done', 'failed')),
  session_id     bigint UNIQUE REFERENCES collection_sessions (id) ON DELETE RESTRICT,
  failure_reason text CHECK (failure_reason IS NULL OR btrim(failure_reason) <> ''),
  requested_at   timestamptz NOT NULL DEFAULT now(),
  started_at     timestamptz,
  finished_at    timestamptz,
  CHECK ((state = 'failed') = (failure_reason IS NOT NULL)),
  CHECK ((state = 'requested') = (started_at IS NULL)),
  CHECK ((state IN ('done', 'failed')) = (finished_at IS NOT NULL)),
  CHECK (state <> 'done' OR session_id IS NOT NULL)
);
-- one open request: a second click is refused instead of starting a second capture
CREATE UNIQUE INDEX capture_requests_one_open ON capture_requests ((true))
  WHERE state IN ('requested', 'running');

CREATE FUNCTION request_capture_session(p_by bigint, p_origin text, p_minutes int)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE rid bigint;
BEGIN
  INSERT INTO capture_requests (requested_by, origin, minutes)
  VALUES (p_by, p_origin, p_minutes) RETURNING id INTO rid;
  RETURN rid;
END $fn$;

CREATE FUNCTION claim_capture_request() RETURNS TABLE (id bigint, origin text, minutes int)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
BEGIN
  RETURN QUERY
  UPDATE capture_requests r SET state = 'running', started_at = now()
   WHERE r.id = (SELECT q.id FROM capture_requests q WHERE q.state = 'requested'
                  ORDER BY q.id LIMIT 1 FOR UPDATE SKIP LOCKED)
  RETURNING r.id, r.origin, r.minutes;
END $fn$;

CREATE FUNCTION attach_capture_session(p_request bigint, p_session bigint) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE want text; got text;
BEGIN
  SELECT r.origin INTO want FROM capture_requests r
   WHERE r.id = p_request AND r.state = 'running' AND r.session_id IS NULL FOR UPDATE;
  IF want IS NULL THEN
    RAISE EXCEPTION 'request % is not running without a session', p_request
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  SELECT s.origin INTO got FROM collection_sessions s WHERE s.id = p_session;
  IF got IS DISTINCT FROM want THEN
    RAISE EXCEPTION 'session % is not a % session', p_session, want
      USING ERRCODE = 'check_violation';
  END IF;
  UPDATE capture_requests SET session_id = p_session WHERE capture_requests.id = p_request;
END $fn$;

CREATE FUNCTION finish_capture_request(p_request bigint, p_reason text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
BEGIN
  UPDATE capture_requests
     SET state = CASE WHEN p_reason IS NULL THEN 'done' ELSE 'failed' END,
         failure_reason = p_reason, finished_at = now()
   WHERE capture_requests.id = p_request AND state = 'running';
  IF NOT FOUND THEN
    RAISE EXCEPTION 'request % is not running', p_request
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
END $fn$;

REVOKE ALL ON capture_requests FROM PUBLIC, edgewise_app, edgewise_worker;
GRANT SELECT ON capture_requests TO edgewise_app;
REVOKE ALL ON FUNCTION request_capture_session(bigint, text, int) FROM PUBLIC;
REVOKE ALL ON FUNCTION claim_capture_request() FROM PUBLIC;
REVOKE ALL ON FUNCTION attach_capture_session(bigint, bigint) FROM PUBLIC;
REVOKE ALL ON FUNCTION finish_capture_request(bigint, text) FROM PUBLIC;
-- edgewise_app is both the API's role and the capture role (0005)
GRANT EXECUTE ON FUNCTION request_capture_session(bigint, text, int) TO edgewise_app;
GRANT EXECUTE ON FUNCTION claim_capture_request() TO edgewise_app;
GRANT EXECUTE ON FUNCTION attach_capture_session(bigint, bigint) TO edgewise_app;
GRANT EXECUTE ON FUNCTION finish_capture_request(bigint, text) TO edgewise_app;
"""

DOWNGRADE = """
DROP FUNCTION finish_capture_request(bigint, text);
DROP FUNCTION attach_capture_session(bigint, bigint);
DROP FUNCTION claim_capture_request();
DROP FUNCTION request_capture_session(bigint, text, int);
DROP TABLE capture_requests;
DROP TRIGGER collection_sessions_origin_fixed ON collection_sessions;
DROP FUNCTION collection_session_origin_fixed();
ALTER TABLE collection_sessions DROP COLUMN origin;
"""


HEALTH_FUNCTION = "evaluate_feed_health(bigint, timestamptz, int, int, int, text)"
BOUND_SESSION = "WHERE opened_at IS NOT NULL AND opened_at <= p_at"
BOUND_LIVE_SESSION = BOUND_SESSION + " AND origin = 'live'"


def _rebind_health(old: str, new: str) -> None:
    bind = op.get_bind()
    source = bind.exec_driver_sql(
        f"SELECT pg_get_functiondef('{HEALTH_FUNCTION}'::regprocedure)"
    ).scalar()
    assert source.count(old) == 1, "evaluate_feed_health's bound-session query changed"
    bind.exec_driver_sql(
        source.replace(old, new).replace("%", "%%")
    )  # %ROWTYPE is not a placeholder


def upgrade() -> None:
    op.execute(UPGRADE)
    _rebind_health(BOUND_SESSION + "\n", BOUND_LIVE_SESSION + "\n")


def downgrade() -> None:
    _rebind_health(BOUND_LIVE_SESSION, BOUND_SESSION)
    op.execute(DOWNGRADE)
