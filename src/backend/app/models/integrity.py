"""The integrity registry: what is guarded, how, and which privileges the application holds.

This module is data. The meta-tests in tests/meta read it and fail the build when a relation
exists that it does not describe, so adding a table without a disposition is a build failure
rather than a review comment (Build Plan section 23).

Rule (Record section 4): every operation on every relation that EXISTS in the current
migrations has a disposition. Later MRs that add a relation add its entries and its tests.
Paths for relations that do not exist yet are deliberately absent: a registry listing them
would assert protection no test could exercise.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

# The role the application connects as. Migrations run as the owning role.
APP_ROLE = "edgewise_app"


class Mechanism(StrEnum):
    LOCK = "guarded-by-lock"
    TRIGGER = "guarded-by-trigger"
    CONSTRAINT = "guarded-by-constraint"
    PRIVILEGE = "guarded-by-privilege"
    UNRESTRICTED = "unrestricted-by-design"


# Privileges the application role may hold on each application relation. Anything not listed
# here, on any relation that exists, is a violation: a new table cannot quietly arrive
# writable. Migration 0005 grants exactly this, and a test asserts the grants equal it.
APP_PRIVILEGES: dict[str, frozenset[str]] = {
    "collection_sessions": frozenset({"SELECT", "INSERT", "UPDATE"}),  # the state machine
    "poll_attempts": frozenset({"SELECT", "INSERT"}),
    "poll_attempt_results": frozenset({"SELECT", "INSERT"}),
    "poll_responses": frozenset({"SELECT", "INSERT"}),
    "providers": frozenset({"SELECT"}),  # configuration, not application data
    "venues": frozenset({"SELECT"}),  # B1-controlled configuration, not application data
    "events": frozenset({"SELECT"}),  # canonical entities are controlled mapping data
    "canonical_outcomes": frozenset({"SELECT"}),
    "provider_markets": frozenset({"SELECT"}),
    "venue_outcome_map": frozenset({"SELECT"}),
}
TABLE_PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")


@dataclass(frozen=True)
class Guard:
    mechanism: Mechanism
    reason: str  # what enforces it, or why it is unrestricted
    paths: tuple[str, ...] = ()  # registry path ids whose tests evidence this disposition


OPERATIONS = ("INSERT", "UPDATE", "DELETE")

# --- Dispositions: every operation on every relation that exists ------------------------------------
#
# GUARDED[table][operation] is a non-empty tuple of Guards. The meta-tests check that each claim
# is true of the live schema (a TRIGGER disposition needs a trigger for that operation, a LOCK a
# BEFORE INSERT trigger that takes FOR SHARE, a PRIVILEGE a missing grant), not merely declared.

GUARDED: dict[str, dict[str, tuple[Guard, ...]]] = {
    "collection_sessions": {
        "INSERT": (
            Guard(Mechanism.TRIGGER, "created planned; every other state is reached by transition"),
            Guard(Mechanism.CONSTRAINT, "per-state field CHECKs, planned_end > planned_start"),
        ),
        "UPDATE": (
            Guard(
                Mechanism.TRIGGER,
                "transition matrix, write-once timestamps, terminal immutability, sealing precondition",
                ("15f",),
            ),
            Guard(Mechanism.CONSTRAINT, "per-state field CHECKs, generated is_sealed"),
        ),
        "DELETE": (
            Guard(Mechanism.TRIGGER, "only a session that never started may be removed"),
            Guard(Mechanism.PRIVILEGE, "the application role has no DELETE"),
        ),
    },
    "providers": {
        "INSERT": (Guard(Mechanism.PRIVILEGE, "configuration, not application data", ("22c",)),),
        "UPDATE": (
            Guard(
                Mechanism.TRIGGER,
                "slug is immutable: configuration and fixtures reference it",
                ("22b",),
            ),
            Guard(Mechanism.PRIVILEGE, "the application role has no UPDATE", ("22c",)),
        ),
        "DELETE": (
            Guard(Mechanism.CONSTRAINT, "ON DELETE RESTRICT from poll_attempts"),
            Guard(Mechanism.PRIVILEGE, "the application role has no DELETE", ("22c",)),
        ),
    },
    "venues": {
        "INSERT": (
            Guard(Mechanism.PRIVILEGE, "venue scope is seeded only with B1/B13 evidence", ("22d",)),
        ),
        "UPDATE": (
            Guard(
                Mechanism.PRIVILEGE,
                "venue identity and failure domain are controlled configuration",
                ("22d",),
            ),
        ),
        "DELETE": (
            Guard(Mechanism.CONSTRAINT, "ON DELETE RESTRICT from poll_attempts"),
            Guard(Mechanism.PRIVILEGE, "venue configuration is not deleted by the app", ("22d",)),
        ),
    },
    "events": {
        "INSERT": (Guard(Mechanism.PRIVILEGE, "controlled canonical data", ("31",)),),
        "UPDATE": (Guard(Mechanism.PRIVILEGE, "controlled canonical data", ("31",)),),
        "DELETE": (Guard(Mechanism.PRIVILEGE, "controlled canonical data", ("31",)),),
    },
    "canonical_outcomes": {
        "INSERT": (Guard(Mechanism.PRIVILEGE, "controlled canonical data", ("31",)),),
        "UPDATE": (Guard(Mechanism.PRIVILEGE, "controlled canonical data", ("31",)),),
        "DELETE": (Guard(Mechanism.PRIVILEGE, "controlled canonical data", ("31",)),),
    },
    "provider_markets": {
        "INSERT": (Guard(Mechanism.PRIVILEGE, "G2-controlled mapping artefact", ("31",)),),
        "UPDATE": (Guard(Mechanism.PRIVILEGE, "G2-controlled mapping artefact", ("31",)),),
        "DELETE": (Guard(Mechanism.PRIVILEGE, "G2-controlled mapping artefact", ("31",)),),
    },
    "venue_outcome_map": {
        "INSERT": (Guard(Mechanism.PRIVILEGE, "G2-controlled mapping artefact", ("31",)),),
        "UPDATE": (Guard(Mechanism.PRIVILEGE, "G2-controlled mapping artefact", ("31",)),),
        "DELETE": (Guard(Mechanism.PRIVILEGE, "G2-controlled mapping artefact", ("31",)),),
    },
    "poll_attempts": {
        "INSERT": (
            Guard(Mechanism.LOCK, "assert_session_active(): new work, active only", ("15",)),
        ),
        "UPDATE": (Guard(Mechanism.TRIGGER, "append-only", ("14",)),),
        "DELETE": (Guard(Mechanism.TRIGGER, "append-only", ("14",)),),
    },
    "poll_attempt_results": {
        "INSERT": (
            Guard(Mechanism.LOCK, "assert_session_not_sealed(): finishing accepted work", ("15b",)),
            Guard(
                Mechanism.CONSTRAINT,
                "composite FK shares session_id; status and outcome CHECKs",
                ("15d", "15g"),
            ),
        ),
        "UPDATE": (Guard(Mechanism.TRIGGER, "append-only", ("15c",)),),
        "DELETE": (Guard(Mechanism.TRIGGER, "append-only", ("15c",)),),
    },
    "poll_responses": {
        "INSERT": (
            Guard(Mechanism.LOCK, "assert_session_not_sealed(): finishing accepted work", ("13",)),
            Guard(
                Mechanism.CONSTRAINT,
                "composite FK on (attempt_id, session_id, is_ok); ref/digest CHECK",
                ("15e",),
            ),
        ),
        "UPDATE": (
            Guard(
                Mechanism.TRIGGER,
                "append-only: payload_ref and body_sha256 cannot be repointed",
                ("12", "20"),
            ),
        ),
        "DELETE": (Guard(Mechanism.TRIGGER, "append-only", ("12",)),),
    },
}

# Relations that are deliberately outside the guard registry, each with the reason.
EXEMPT: dict[str, str] = {
    "alembic_version": "Alembic bookkeeping, written only by the migration runner as the owning "
    "role; the application role holds no privilege on it",
}


# --- Paths: the in-scope integrity paths of the acceptance record, section 4 ----------------------------


@dataclass(frozen=True)
class PathSpec:
    id: str
    summary: str
    mechanisms: tuple[Mechanism, ...]

    @property
    def needs_race_test(self) -> bool:
        return Mechanism.LOCK in self.mechanisms


PATHS: dict[str, PathSpec] = {
    p.id: p
    for p in (
        PathSpec("11", "UPDATE/DELETE raw captures of a non-active session", (Mechanism.TRIGGER,)),
        PathSpec("12", "UPDATE/DELETE poll_responses", (Mechanism.TRIGGER,)),
        PathSpec("13", "INSERT poll_responses after seal", (Mechanism.LOCK,)),
        PathSpec("14", "UPDATE/DELETE poll_attempts", (Mechanism.TRIGGER,)),
        PathSpec("15", "INSERT poll_attempts outside active", (Mechanism.LOCK,)),
        PathSpec("15b", "INSERT poll_attempt_results after seal", (Mechanism.LOCK,)),
        PathSpec("15c", "UPDATE/DELETE poll_attempt_results", (Mechanism.TRIGGER,)),
        PathSpec(
            "15d",
            "INSERT a result or response whose attempt belongs to another session",
            (Mechanism.CONSTRAINT,),
        ),
        PathSpec(
            "15e", "INSERT a response for a result whose outcome is not ok", (Mechanism.CONSTRAINT,)
        ),
        PathSpec(
            "15f", "seal a session holding an ok result with no response", (Mechanism.TRIGGER,)
        ),
        PathSpec(
            "15g", "INSERT a result whose status contradicts its outcome", (Mechanism.CONSTRAINT,)
        ),
        PathSpec(
            "20", "repoint a payload_ref or body_sha256", (Mechanism.TRIGGER, Mechanism.CONSTRAINT)
        ),
        PathSpec("21", "delete payload bytes", (Mechanism.PRIVILEGE,)),
        PathSpec("22", "TRUNCATE any relation", (Mechanism.PRIVILEGE,)),
        PathSpec("22b", "UPDATE providers.slug", (Mechanism.TRIGGER,)),
        PathSpec(
            "22c", "INSERT/UPDATE/DELETE providers as the application role", (Mechanism.PRIVILEGE,)
        ),
        PathSpec(
            "22d", "INSERT/UPDATE/DELETE venues as the application role", (Mechanism.PRIVILEGE,)
        ),
        PathSpec(
            "31",
            "INSERT/UPDATE/DELETE canonical and mapping rows as the application role",
            (Mechanism.PRIVILEGE,),
        ),
    )
}


# --- State machines -----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class StateRule:
    origins: frozenset[str]  # legal origin states; empty means reachable by INSERT alone
    terminal: bool = False
    gc_eligible: bool = False  # a deletion right, so it must come with an entry predicate
    entry_predicate: str | None = None  # name of the precondition on entering this state


STATE_MACHINES: dict[tuple[str, str], dict[str, StateRule]] = {
    ("collection_sessions", "state"): {
        "planned": StateRule(frozenset()),
        "active": StateRule(frozenset({"planned"})),
        "closing": StateRule(frozenset({"active"})),
        "draining": StateRule(frozenset({"closing"})),
        "sealed": StateRule(
            frozenset({"draining"}),
            terminal=True,
            entry_predicate="sealed_requires_every_ok_response",
        ),
        "failed": StateRule(frozenset({"active", "closing", "draining"}), terminal=True),
    }
}
