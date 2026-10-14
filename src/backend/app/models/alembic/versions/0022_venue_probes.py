"""Wave 4 dashboard: venue reachability probes between sessions (revision 2.14 row 9).

Revision ID: 0022_venue_probes
Revises: 0021_capture_requests

Feed health judges captured data and binds to a live session, so outside a session it has nothing
to say. A probe answers a narrower question: does the venue's public status endpoint answer right
now? The capture worker -- only when the operator enabled live capture -- calls each venue's status
endpoint between sessions and records the outcome here through one granted procedure. No market data
is requested or stored. Rows are append-only; the API reads the latest per venue.
"""

from alembic import op

revision = "0022_venue_probes"
down_revision = "0021_capture_requests"
branch_labels = None
depends_on = None

UPGRADE = """
CREATE TABLE venue_probes (
  id          bigserial PRIMARY KEY,
  venue_id    bigint NOT NULL REFERENCES venues (id) ON DELETE RESTRICT,
  checked_at  timestamptz NOT NULL,
  reachable   boolean NOT NULL,
  http_status int CHECK (http_status BETWEEN 100 AND 599),
  failure     text CHECK (failure IN ('timeout', 'connect_failure', 'tls_failure', 'http_error',
                                      'transport_failure')),
  latency_ms  int CHECK (latency_ms >= 0),
  CHECK (reachable = (failure IS NULL))
);
CREATE INDEX venue_probes_latest ON venue_probes (venue_id, checked_at DESC, id DESC);

CREATE FUNCTION venue_probes_append_only() RETURNS trigger LANGUAGE plpgsql AS $fn$
BEGIN
  RAISE EXCEPTION 'venue probes are append-only' USING ERRCODE = 'restrict_violation';
END $fn$;
CREATE TRIGGER venue_probes_append_only BEFORE UPDATE OR DELETE ON venue_probes
  FOR EACH ROW EXECUTE FUNCTION venue_probes_append_only();

CREATE FUNCTION record_venue_probe(p_venue text, p_reachable boolean, p_status int,
                                   p_failure text, p_latency_ms int)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE pid bigint;
BEGIN
  INSERT INTO venue_probes (venue_id, checked_at, reachable, http_status, failure, latency_ms)
  SELECT id, now(), p_reachable, p_status, p_failure, p_latency_ms FROM venues WHERE slug = p_venue
  RETURNING id INTO pid;
  IF pid IS NULL THEN
    RAISE EXCEPTION 'no such venue %', p_venue USING ERRCODE = 'no_data_found';
  END IF;
  RETURN pid;
END $fn$;

REVOKE ALL ON venue_probes FROM PUBLIC, edgewise_app, edgewise_worker;
GRANT SELECT ON venue_probes TO edgewise_app;
REVOKE ALL ON FUNCTION record_venue_probe(text, boolean, int, text, int) FROM PUBLIC;
REVOKE ALL ON FUNCTION venue_probes_append_only() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION record_venue_probe(text, boolean, int, text, int) TO edgewise_app;
"""

DOWNGRADE = """
DROP FUNCTION record_venue_probe(text, boolean, int, text, int);
DROP TABLE venue_probes;
DROP FUNCTION venue_probes_append_only();
"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute(DOWNGRADE)
