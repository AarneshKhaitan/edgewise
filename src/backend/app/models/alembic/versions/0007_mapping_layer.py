"""Stable canonical entities and versioned provider mappings.

Revision ID: 0007_mapping_layer
Revises: 0006_venues_and_seed

The schema contains no mapping seeds. Mapping rows are controlled G2 artefacts; tests insert
synthetic rows only in disposable databases.
"""

from alembic import op

revision = "0007_mapping_layer"
down_revision = "0006_venues_and_seed"
branch_labels = None
depends_on = None

ROLE = "edgewise_app"
TABLES = ("events", "canonical_outcomes", "provider_markets", "venue_outcome_map")


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE events (
          id               bigserial PRIMARY KEY,
          slug             text NOT NULL UNIQUE,
          description      text NOT NULL,
          scheduled_start  timestamptz,
          settlement_basis text NOT NULL,
          created_at       timestamptz NOT NULL,
          retired_at       timestamptz
        )
        """
    )
    op.execute(
        """
        CREATE TABLE canonical_outcomes (
          id         bigserial PRIMARY KEY,
          event_id   bigint NOT NULL REFERENCES events(id) ON DELETE RESTRICT,
          slug       text NOT NULL,
          ordinal    int NOT NULL CHECK (ordinal >= 0),
          retired_at timestamptz,
          UNIQUE (event_id, slug),
          UNIQUE (event_id, ordinal),
          UNIQUE (id, event_id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE provider_markets (
          id                  bigserial PRIMARY KEY,
          venue_id            bigint NOT NULL REFERENCES venues(id) ON DELETE RESTRICT,
          provider_market_key text NOT NULL,
          event_id            bigint REFERENCES events(id) ON DELETE RESTRICT,
          mapping_version     int NOT NULL,
          mapping_state       text NOT NULL
                                CHECK (mapping_state IN ('mapped','unmapped','ambiguous')),
          ambiguity_reason    text,
          UNIQUE (venue_id, provider_market_key, mapping_version),
          UNIQUE (id, mapping_version),
          UNIQUE (id, venue_id),
          UNIQUE (id, event_id),
          UNIQUE (id, venue_id, provider_market_key),
          CHECK ((mapping_state = 'mapped') = (event_id IS NOT NULL)),
          CHECK ((mapping_state = 'ambiguous') = (ambiguity_reason IS NOT NULL))
        )
        """
    )
    op.execute(
        """
        CREATE TABLE venue_outcome_map (
          id                   bigserial PRIMARY KEY,
          provider_market_id   bigint NOT NULL,
          provider_outcome_key text NOT NULL,
          canonical_outcome_id bigint NOT NULL,
          event_id             bigint NOT NULL,
          mapping_version      int NOT NULL,
          UNIQUE (provider_market_id, provider_outcome_key),
          UNIQUE (provider_market_id, canonical_outcome_id),
          UNIQUE (provider_market_id, provider_outcome_key, canonical_outcome_id),
          CONSTRAINT fk_venue_outcome_map_market_version
            FOREIGN KEY (provider_market_id, mapping_version)
            REFERENCES provider_markets (id, mapping_version) ON DELETE RESTRICT,
          CONSTRAINT fk_venue_outcome_map_market_event
            FOREIGN KEY (provider_market_id, event_id)
            REFERENCES provider_markets (id, event_id) ON DELETE RESTRICT,
          CONSTRAINT fk_venue_outcome_map_outcome_event
            FOREIGN KEY (canonical_outcome_id, event_id)
            REFERENCES canonical_outcomes (id, event_id) ON DELETE RESTRICT
        )
        """
    )
    for table in TABLES:
        op.execute(f"REVOKE ALL ON {table} FROM {ROLE}")
        op.execute(f"GRANT SELECT ON {table} TO {ROLE}")


def downgrade() -> None:
    for table in reversed(TABLES):
        op.execute(f"REVOKE ALL ON {table} FROM {ROLE}")
        op.execute(f"DROP TABLE {table}")
