"""C-6: the committed ERD is the schema at the latest migration.

The diagram is generated, then compared. Editing it by hand, or changing a migration without
regenerating it, fails here -- so it cannot quietly become a drawing of a schema that no longer exists.
"""

from pathlib import Path

import pytest

from app.models.erd import render
from tests.support.db import connect

pytestmark = [pytest.mark.requires_services, pytest.mark.req("DATA-01", level="foundation")]

ERD = Path(__file__).resolve().parents[4] / "docs" / "design" / "ERD.md"


def _normal(text: str) -> str:
    return text.replace("\r\n", "\n").rstrip("\n")


@pytest.fixture(scope="module")
def generated(database_at) -> str:
    with connect(database_at("head"), autocommit=True) as conn:
        return render(conn)


def test_the_committed_erd_is_exactly_what_the_migrated_schema_generates(generated):
    assert ERD.exists(), (
        "run: python -m app.models.erd --database-url <migrated scratch db> > docs/design/ERD.md"
    )
    assert _normal(ERD.read_text(encoding="utf-8")) == _normal(generated), (
        "docs/design/ERD.md is stale: regenerate it from a freshly migrated database"
    )


def test_the_diagram_describes_every_application_table_and_the_keys_that_matter(generated):
    for table in (
        "collection_sessions",
        "providers",
        "poll_attempts",
        "poll_attempt_results",
        "poll_responses",
        "venues",
        "events",
        "canonical_outcomes",
        "provider_markets",
        "venue_outcome_map",
    ):
        assert f"    {table} {{" in generated
    assert "alembic_version" not in generated.split("```mermaid")[1]
    # The composite key that makes a response exist only for a successful result.
    assert (
        'poll_attempt_results ||--o{ poll_responses : "attempt_id, session_id, is_ok"' in generated
    )
    assert 'collection_sessions ||--o{ poll_attempts : "session_id"' in generated
    assert "boolean is_ok" in generated and '"generated"' in generated
    assert "session_capture_counts" in generated  # the read model is named
    assert "venue_capture_counts" in generated  # per-venue MON-01 input read model


def test_the_generator_is_deterministic(database_at):
    url = database_at("head")
    with connect(url, autocommit=True) as a, connect(url, autocommit=True) as b:
        assert render(a) == render(b)
