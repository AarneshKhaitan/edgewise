"""Immutable, versioned derivation artefacts for retained poll responses.

Revision ID: 0008_derivation_layer
Revises: 0007_mapping_layer

No parsing or mapping runs during migration. All artefacts are written by the derivation worker
after G2 policy approval; the application role receives read-only access only.
"""

from alembic import op

revision = "0008_derivation_layer"
down_revision = "0007_mapping_layer"
branch_labels = None
depends_on = None

ROLE = "edgewise_app"
TABLES = (
    "session_derivations",
    "response_derivations",
    "response_markets",
    "market_derivations",
    "market_snapshots",
    "venue_observations",
    "outcome_quotes",
    "derived_quotes",
    "quote_confirmations",
)


def upgrade() -> None:
    op.execute("""
      CREATE TABLE session_derivations (
        id bigserial PRIMARY KEY,
        session_id bigint NOT NULL REFERENCES collection_sessions(id) ON DELETE RESTRICT,
        derivation_version int NOT NULL,
        mode text NOT NULL CHECK (mode IN ('live','batch')),
        mapping_version int NOT NULL,
        transform_version int NOT NULL,
        identity_version int NOT NULL DEFAULT 2 CHECK (identity_version = 2),
        state text NOT NULL CHECK (state IN ('building','complete','abandoned')),
        started_at timestamptz NOT NULL,
        settled_at timestamptz,
        abandon_reason text,
        UNIQUE (session_id, derivation_version),
        UNIQUE (id, session_id),
        CHECK ((state = 'building') = (settled_at IS NULL)),
        CHECK ((state = 'abandoned') = (abandon_reason IS NOT NULL)),
        CHECK (settled_at IS NULL OR settled_at >= started_at)
      )
    """)
    op.execute("""
      CREATE TABLE response_derivations (
        derivation_id bigint NOT NULL,
        session_id bigint NOT NULL,
        poll_response_id bigint NOT NULL,
        status text NOT NULL CHECK (status IN ('derived','excluded')),
        exclusion_reason text,
        processed_at timestamptz NOT NULL,
        is_derived boolean GENERATED ALWAYS AS (status = 'derived') STORED,
        PRIMARY KEY (derivation_id, poll_response_id),
        UNIQUE (derivation_id, poll_response_id, is_derived),
        FOREIGN KEY (derivation_id, session_id)
          REFERENCES session_derivations (id, session_id) ON DELETE RESTRICT,
        FOREIGN KEY (poll_response_id, session_id)
          REFERENCES poll_responses (id, session_id) ON DELETE RESTRICT,
        CHECK ((status = 'excluded') = (exclusion_reason IS NOT NULL)),
        CHECK (exclusion_reason IS NULL OR exclusion_reason IN ('malformed_payload','no_markets_in_payload'))
      )
    """)
    op.execute("""
      CREATE TABLE response_markets (
        derivation_id bigint NOT NULL,
        poll_response_id bigint NOT NULL,
        provider_market_key text NOT NULL,
        venue_id bigint NOT NULL,
        parser_version int NOT NULL,
        enumerated_at timestamptz NOT NULL,
        is_resp_derived boolean NOT NULL CHECK (is_resp_derived),
        PRIMARY KEY (derivation_id, poll_response_id, provider_market_key),
        FOREIGN KEY (derivation_id, poll_response_id, is_resp_derived)
          REFERENCES response_derivations (derivation_id, poll_response_id, is_derived) ON DELETE RESTRICT,
        FOREIGN KEY (poll_response_id, venue_id)
          REFERENCES poll_responses (id, venue_id) ON DELETE RESTRICT
      )
    """)
    op.execute("""
      CREATE TABLE market_derivations (
        derivation_id bigint NOT NULL,
        poll_response_id bigint NOT NULL,
        provider_market_id bigint NOT NULL,
        provider_market_key text NOT NULL,
        venue_id bigint NOT NULL,
        status text NOT NULL CHECK (status IN ('derived','excluded')),
        exclusion_reason text,
        processed_at timestamptz NOT NULL,
        is_derived boolean GENERATED ALWAYS AS (status = 'derived') STORED,
        is_resp_derived boolean NOT NULL CHECK (is_resp_derived),
        PRIMARY KEY (derivation_id, poll_response_id, provider_market_id),
        UNIQUE (derivation_id, poll_response_id, provider_market_id, is_derived),
        CONSTRAINT fk_market_derivations_response_is_derived
          FOREIGN KEY (derivation_id, poll_response_id, is_resp_derived)
          REFERENCES response_derivations (derivation_id, poll_response_id, is_derived) ON DELETE RESTRICT,
        CONSTRAINT fk_market_derivations_enumerated_market
          FOREIGN KEY (derivation_id, poll_response_id, provider_market_key)
          REFERENCES response_markets (derivation_id, poll_response_id, provider_market_key) ON DELETE RESTRICT,
        FOREIGN KEY (provider_market_id, venue_id, provider_market_key)
          REFERENCES provider_markets (id, venue_id, provider_market_key) ON DELETE RESTRICT,
        FOREIGN KEY (poll_response_id, venue_id)
          REFERENCES poll_responses (id, venue_id) ON DELETE RESTRICT,
        FOREIGN KEY (provider_market_id, venue_id)
          REFERENCES provider_markets (id, venue_id) ON DELETE RESTRICT,
        CHECK ((status = 'excluded') = (exclusion_reason IS NOT NULL)),
        CHECK (exclusion_reason IS NULL OR exclusion_reason IN
          ('unmapped_market','ambiguous_mapping','incomplete_outcome_set','unsupported_price_format','mixed_timestamp_basis'))
      )
    """)
    op.execute("""
      CREATE TABLE market_snapshots (
        id bigserial PRIMARY KEY,
        derivation_id bigint NOT NULL,
        session_id bigint NOT NULL,
        poll_response_id bigint NOT NULL,
        provider_market_id bigint NOT NULL,
        venue_id bigint NOT NULL,
        provider_market_key text NOT NULL,
        event_id bigint NOT NULL,
        mapping_version int NOT NULL,
        transform_version int NOT NULL,
        is_derived boolean NOT NULL CHECK (is_derived),
        received_ts timestamptz NOT NULL,
        provider_ts timestamptz,
        has_provider_ts boolean GENERATED ALWAYS AS (provider_ts IS NOT NULL) STORED,
        provider_ts_or_epoch timestamptz GENERATED ALWAYS AS (coalesce(provider_ts, '-infinity'::timestamptz)) STORED,
        ordering_basis text NOT NULL CHECK (ordering_basis IN ('provider_ts','received_ts')),
        outcome_set_state text NOT NULL CHECK (outcome_set_state IN ('complete','incomplete')),
        exclusion_reason text,
        UNIQUE (derivation_id, poll_response_id, provider_market_id),
        UNIQUE (id, derivation_id),
        UNIQUE (id, venue_id),
        UNIQUE (id, event_id),
        UNIQUE (id, poll_response_id),
        UNIQUE (id, provider_market_id),
        UNIQUE (id, venue_id, provider_market_key),
        FOREIGN KEY (derivation_id, session_id)
          REFERENCES session_derivations (id, session_id) ON DELETE RESTRICT,
        FOREIGN KEY (poll_response_id, session_id)
          REFERENCES poll_responses (id, session_id) ON DELETE RESTRICT,
        FOREIGN KEY (poll_response_id, venue_id)
          REFERENCES poll_responses (id, venue_id) ON DELETE RESTRICT,
        CONSTRAINT fk_market_snapshots_derived_market
          FOREIGN KEY (derivation_id, poll_response_id, provider_market_id, is_derived)
          REFERENCES market_derivations (derivation_id, poll_response_id, provider_market_id, is_derived) ON DELETE RESTRICT,
        FOREIGN KEY (provider_market_id, venue_id, provider_market_key)
          REFERENCES provider_markets (id, venue_id, provider_market_key) ON DELETE RESTRICT,
        FOREIGN KEY (provider_market_id, event_id)
          REFERENCES provider_markets (id, event_id) ON DELETE RESTRICT,
        FOREIGN KEY (provider_market_id, mapping_version)
          REFERENCES provider_markets (id, mapping_version) ON DELETE RESTRICT,
        CHECK ((outcome_set_state = 'incomplete') = (exclusion_reason IS NOT NULL)),
        CHECK (exclusion_reason IS NULL OR exclusion_reason = 'incomplete_outcome_set'),
        CHECK (ordering_basis = CASE WHEN provider_ts IS NULL THEN 'received_ts' ELSE 'provider_ts' END)
      )
    """)
    op.execute("""
      CREATE TABLE venue_observations (
        id bigserial PRIMARY KEY,
        venue_id bigint NOT NULL REFERENCES venues(id) ON DELETE RESTRICT,
        provider_market_key text NOT NULL,
        canonical_outcome_id bigint NOT NULL REFERENCES canonical_outcomes(id) ON DELETE RESTRICT,
        provider_outcome_key text NOT NULL,
        provider_ts timestamptz,
        price_format text NOT NULL CHECK (price_format IN ('decimal','probability','american')),
        decimal_odds numeric(18,6),
        bid numeric(18,6),
        ask numeric(18,6),
        last numeric(18,6),
        volume numeric(24,6),
        depth numeric(24,6),
        quote_digest bytea NOT NULL CHECK (octet_length(quote_digest) = 32),
        identity_version int NOT NULL DEFAULT 2 CHECK (identity_version = 2),
        observation_identity bytea NOT NULL CHECK (octet_length(observation_identity) = 32),
        first_seen_response_id bigint NOT NULL REFERENCES poll_responses(id) ON DELETE RESTRICT,
        first_seen_at timestamptz NOT NULL,
        UNIQUE (identity_version, observation_identity),
        UNIQUE (id, venue_id, provider_market_key, canonical_outcome_id),
        CHECK (decimal_odds IS NULL OR decimal_odds > 1),
        CONSTRAINT venue_observations_usable_price CHECK (coalesce(
          (price_format = 'decimal' AND
            (decimal_odds > 1 OR bid > 1 OR ask > 1 OR last > 1)) OR
          (price_format = 'probability' AND
            ((bid > 0 AND bid < 1) OR (ask > 0 AND ask < 1) OR (last > 0 AND last < 1))) OR
          (price_format = 'american' AND
            ((abs(bid) >= 100 AND bid = trunc(bid)) OR
             (abs(ask) >= 100 AND ask = trunc(ask)) OR
             (abs(last) >= 100 AND last = trunc(last))))
        , false)),
        CHECK (bid IS NULL OR ask IS NULL OR bid <= ask)
      )
    """)
    op.execute("""
      CREATE TABLE outcome_quotes (
        market_snapshot_id bigint NOT NULL,
        canonical_outcome_id bigint NOT NULL,
        venue_observation_id bigint NOT NULL,
        venue_id bigint NOT NULL,
        provider_market_key text NOT NULL,
        provider_market_id bigint NOT NULL,
        provider_outcome_key text NOT NULL,
        event_id bigint NOT NULL,
        PRIMARY KEY (market_snapshot_id, canonical_outcome_id),
        FOREIGN KEY (market_snapshot_id, venue_id, provider_market_key)
          REFERENCES market_snapshots (id, venue_id, provider_market_key) ON DELETE RESTRICT,
        FOREIGN KEY (venue_observation_id, venue_id, provider_market_key, canonical_outcome_id)
          REFERENCES venue_observations (id, venue_id, provider_market_key, canonical_outcome_id) ON DELETE RESTRICT,
        FOREIGN KEY (market_snapshot_id, event_id)
          REFERENCES market_snapshots (id, event_id) ON DELETE RESTRICT,
        FOREIGN KEY (market_snapshot_id, provider_market_id)
          REFERENCES market_snapshots (id, provider_market_id) ON DELETE RESTRICT,
        FOREIGN KEY (canonical_outcome_id, event_id)
          REFERENCES canonical_outcomes (id, event_id) ON DELETE RESTRICT,
        CONSTRAINT fk_outcome_quotes_approved_mapping
          FOREIGN KEY (provider_market_id, provider_outcome_key, canonical_outcome_id)
          REFERENCES venue_outcome_map (provider_market_id, provider_outcome_key, canonical_outcome_id) ON DELETE RESTRICT
      )
    """)
    op.execute("""
      CREATE TABLE derived_quotes (
        market_snapshot_id bigint NOT NULL,
        canonical_outcome_id bigint NOT NULL,
        raw_implied numeric(18,12) NOT NULL CHECK (raw_implied > 0),
        overround numeric(18,12) NOT NULL CHECK (overround > 0),
        implied_probability numeric(18,12) NOT NULL CHECK (implied_probability > 0 AND implied_probability < 1),
        transform_version int NOT NULL,
        PRIMARY KEY (market_snapshot_id, canonical_outcome_id),
        FOREIGN KEY (market_snapshot_id, canonical_outcome_id)
          REFERENCES outcome_quotes (market_snapshot_id, canonical_outcome_id) ON DELETE RESTRICT
      )
    """)
    op.execute("""
      CREATE TABLE quote_confirmations (
        id bigserial PRIMARY KEY,
        derivation_id bigint NOT NULL,
        session_id bigint NOT NULL,
        market_snapshot_id bigint NOT NULL,
        canonical_outcome_id bigint NOT NULL,
        poll_response_id bigint NOT NULL,
        confirmed_at timestamptz NOT NULL,
        value_changed boolean NOT NULL,
        UNIQUE (market_snapshot_id, canonical_outcome_id),
        FOREIGN KEY (derivation_id, session_id)
          REFERENCES session_derivations (id, session_id) ON DELETE RESTRICT,
        FOREIGN KEY (market_snapshot_id, derivation_id)
          REFERENCES market_snapshots (id, derivation_id) ON DELETE RESTRICT,
        FOREIGN KEY (market_snapshot_id, poll_response_id)
          REFERENCES market_snapshots (id, poll_response_id) ON DELETE RESTRICT,
        FOREIGN KEY (market_snapshot_id, canonical_outcome_id)
          REFERENCES outcome_quotes (market_snapshot_id, canonical_outcome_id) ON DELETE RESTRICT
      )
    """)
    for table in TABLES:
        op.execute(f"REVOKE ALL ON {table} FROM {ROLE}")
        op.execute(f"GRANT SELECT ON {table} TO {ROLE}")


def downgrade() -> None:
    for table in reversed(TABLES):
        op.execute(f"REVOKE ALL ON {table} FROM {ROLE}")
    for table in reversed(TABLES):
        op.execute(f"DROP TABLE {table}")
