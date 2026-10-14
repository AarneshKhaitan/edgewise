"""Where the readers, the verifier and the clock are chosen -- the one place.

A reader is picked by configuration (`EDGEWISE_*_READER`), never by environment. Wave 2 enables
the Postgres discrepancy reader; feed-health remains fixture-backed. No route changes.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from fastapi import Depends, Request

from app.api.auth import (
    Principal,
    Verifier,
    require_privileged,
    require_provisioned,
    resolve_principal,
)
from app.api.capture_requests import CaptureRequests, FixtureCaptureRequests
from app.api.fixture_readers import (
    FixtureDiscrepancyReader,
    FixtureEvaluationReader,
    FixtureFeedHealthReader,
    FixtureSessionReader,
)
from app.api.postgres_readers import (
    PostgresDiscrepancyReader,
    PostgresEvaluationReader,
    PostgresFeedHealthReader,
    PostgresSessionReader,
)
from app.api.readers import DiscrepancyReader, EvaluationReader, FeedHealthReader, SessionReader
from app.core.config import Settings
from app.evaluation.commands import (
    EvaluationCommands,
    FixtureEvaluationCommands,
    PostgresEvaluationCommands,
)
from app.ingest.capture_queue import PostgresCaptureRequests

Clock = Callable[[], datetime]


def utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass
class Dependencies:
    discrepancies: DiscrepancyReader
    feed_health: FeedHealthReader
    sessions: SessionReader
    verifier: Verifier | None
    clock: Clock
    evaluation: EvaluationReader
    commands: EvaluationCommands
    capture: CaptureRequests | None = None


def build_dependencies(
    settings: Settings,
    *,
    discrepancies: DiscrepancyReader | None = None,
    feed_health: FeedHealthReader | None = None,
    sessions: SessionReader | None = None,
    verifier: Verifier | None = None,
    clock: Clock | None = None,
    evaluation: EvaluationReader | None = None,
    commands: EvaluationCommands | None = None,
    capture: CaptureRequests | None = None,
) -> Dependencies:
    """Explicit arguments win (tests and, later, composition roots); otherwise configuration."""
    directory = Path(settings.fixtures_dir) if settings.fixtures_dir else None
    if discrepancies is None:
        if settings.discrepancy_reader == "postgres":
            discrepancies = PostgresDiscrepancyReader(settings.database_url or "")
        else:
            discrepancies = FixtureDiscrepancyReader.from_directory(directory)
    if feed_health is None:
        if settings.feed_health_reader == "postgres":
            feed_health = PostgresFeedHealthReader(
                settings.database_url or "", settings.health_policy_path
            )
        else:
            feed_health = FixtureFeedHealthReader.from_directory(directory)
    if sessions is None:
        if settings.session_reader == "postgres":
            sessions = PostgresSessionReader(settings.database_url or "")
        else:
            sessions = FixtureSessionReader.from_directory(directory)
    # Wave 4: the evaluation reader, and the one write seam -- granted procedures, called from
    # app/evaluation/commands.py, selected together so a fixture reader never fronts real writes.
    if evaluation is None or commands is None:
        if settings.evaluation_reader == "postgres":
            evaluation = evaluation or PostgresEvaluationReader(settings.database_url or "")
            commands = commands or PostgresEvaluationCommands(settings.database_url or "")
        else:
            evaluation = evaluation or FixtureEvaluationReader(directory)
            commands = commands or FixtureEvaluationCommands()
    # Revision 2.14 row 5: the capture queue follows the session reader it feeds.
    if capture is None:
        if settings.session_reader == "postgres":
            capture = PostgresCaptureRequests(settings.database_url or "")
        else:
            capture = FixtureCaptureRequests(directory)
    return Dependencies(
        discrepancies,
        feed_health,
        sessions,
        verifier,
        clock or utc_now,
        evaluation,
        commands,
        capture,
    )


# --- FastAPI dependencies --------------------------------------------------------------------------------


def get_dependencies(request: Request) -> Dependencies:
    return request.app.state.deps


def get_principal(request: Request, deps: Dependencies = Depends(get_dependencies)) -> Principal:
    """Who is calling. Raises 501 when auth is required and no verifier exists, 401 when the
    token is absent or does not verify. Runs before any query validation."""
    return resolve_principal(
        request.app.state.settings, deps.verifier, request.headers.get("authorization")
    )


def get_provisioned(principal: Principal = Depends(get_principal)) -> Principal:
    return require_provisioned(principal)


def get_privileged(principal: Principal = Depends(get_principal)) -> Principal:
    return require_privileged(principal)
