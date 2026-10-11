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
    "session_derivations": frozenset({"SELECT"}),
    "response_derivations": frozenset({"SELECT"}),
    "response_markets": frozenset({"SELECT"}),
    "market_derivations": frozenset({"SELECT"}),
    "market_snapshots": frozenset({"SELECT"}),
    "venue_observations": frozenset({"SELECT"}),
    "outcome_quotes": frozenset({"SELECT"}),
    "derived_quotes": frozenset({"SELECT"}),
    "quote_confirmations": frozenset({"SELECT"}),
    "detector_scopes": frozenset({"SELECT"}),
    "detector_inputs": frozenset({"SELECT"}),
    "detector_checkpoints": frozenset({"SELECT"}),
    "discrepancies": frozenset({"SELECT"}),
    "discrepancy_quotes": frozenset({"SELECT"}),
    "detector_input_quotes": frozenset({"SELECT"}),
    "episodes": frozenset({"SELECT"}),  # Wave 3: written by the detector, read by the API
    "episode_revisions": frozenset({"SELECT"}),
    "detector_scope_finalizations": frozenset({"SELECT"}),
    # Wave 3 §4: written only through evaluate_feed_health (SECURITY DEFINER), read by the API
    "feed_health_events": frozenset({"SELECT"}),
    "feed_health_state": frozenset({"SELECT"}),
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
    "session_derivations": {
        "INSERT": (
            Guard(Mechanism.TRIGGER, "starts building and matches the session operating mode"),
        ),
        "UPDATE": (
            Guard(
                Mechanism.TRIGGER,
                "completion predicate, legal terminal transitions, immutable provenance",
                ("23", "24"),
            ),
        ),
        "DELETE": (Guard(Mechanism.TRIGGER, "derivation records are retained"),),
    },
    "response_derivations": {
        "INSERT": (
            Guard(Mechanism.LOCK, "derivation must be building"),
            Guard(Mechanism.CONSTRAINT, "response and derivation share a session"),
        ),
        "UPDATE": (Guard(Mechanism.TRIGGER, "derived accounting is immutable", ("19",)),),
        "DELETE": (Guard(Mechanism.TRIGGER, "derived accounting is immutable", ("19",)),),
    },
    "response_markets": {
        "INSERT": (
            Guard(Mechanism.LOCK, "enumeration requires a building derivation"),
            Guard(Mechanism.CONSTRAINT, "parent response is derived and venue agrees"),
        ),
        "UPDATE": (
            Guard(Mechanism.TRIGGER, "parser-versioned enumeration is append-only", ("45",)),
        ),
        "DELETE": (
            Guard(Mechanism.TRIGGER, "parser-versioned enumeration is append-only", ("45",)),
        ),
    },
    "market_derivations": {
        "INSERT": (
            Guard(Mechanism.LOCK, "accounting requires a building derivation"),
            Guard(
                Mechanism.CONSTRAINT,
                "enumeration, response and provider-market provenance",
                ("37", "38", "44"),
            ),
        ),
        "UPDATE": (Guard(Mechanism.TRIGGER, "market accounting is immutable", ("19",)),),
        "DELETE": (Guard(Mechanism.TRIGGER, "market accounting is immutable", ("19",)),),
    },
    "market_snapshots": {
        "INSERT": (
            Guard(Mechanism.LOCK, "snapshot requires a building derivation", ("17",)),
            Guard(
                Mechanism.CONSTRAINT,
                "response, market, venue, mapping and session provenance",
                ("32", "33", "40"),
            ),
        ),
        "UPDATE": (Guard(Mechanism.TRIGGER, "market snapshots are immutable", ("19",)),),
        "DELETE": (Guard(Mechanism.TRIGGER, "market snapshots are immutable", ("19",)),),
    },
    "venue_observations": {
        "INSERT": (
            Guard(
                Mechanism.CONSTRAINT,
                "identity is globally unique and digest/value constraints apply",
                ("27",),
            ),
        ),
        "UPDATE": (Guard(Mechanism.TRIGGER, "stable venue observations are immutable", ("19",)),),
        "DELETE": (Guard(Mechanism.TRIGGER, "stable venue observations are immutable", ("19",)),),
    },
    "outcome_quotes": {
        "INSERT": (
            Guard(Mechanism.LOCK, "membership requires a building derivation", ("18",)),
            Guard(
                Mechanism.CONSTRAINT,
                "snapshot, observation and approved mapping agree",
                ("32", "35", "46"),
            ),
        ),
        "UPDATE": (Guard(Mechanism.TRIGGER, "outcome memberships are immutable", ("19",)),),
        "DELETE": (Guard(Mechanism.TRIGGER, "outcome memberships are immutable", ("19",)),),
    },
    "derived_quotes": {
        "INSERT": (
            Guard(Mechanism.LOCK, "derived quote requires a building derivation", ("18",)),
            Guard(Mechanism.CONSTRAINT, "quote requires its outcome membership", ("26",)),
            Guard(Mechanism.TRIGGER, "complete outcome set required", ("28",)),
        ),
        "UPDATE": (Guard(Mechanism.TRIGGER, "derived quotes are immutable", ("19",)),),
        "DELETE": (Guard(Mechanism.TRIGGER, "derived quotes are immutable", ("19",)),),
    },
    "quote_confirmations": {
        "INSERT": (
            Guard(Mechanism.LOCK, "confirmation requires a building derivation", ("16",)),
            Guard(
                Mechanism.CONSTRAINT,
                "snapshot, outcome and originating response agree",
                ("32", "42"),
            ),
        ),
        "UPDATE": (Guard(Mechanism.TRIGGER, "quote confirmations are immutable", ("19",)),),
        "DELETE": (Guard(Mechanism.TRIGGER, "quote confirmations are immutable", ("19",)),),
    },
    "detector_scopes": {
        "INSERT": (Guard(Mechanism.CONSTRAINT, "partial live/replay unique indexes", ("47",)),),
        "UPDATE": (
            Guard(Mechanism.TRIGGER, "scope identity is immutable", ("36",)),
            Guard(Mechanism.PRIVILEGE, "worker-only writes"),
        ),
        "DELETE": (
            Guard(Mechanism.TRIGGER, "scope identity is immutable", ("36",)),
            Guard(Mechanism.PRIVILEGE, "worker-only writes"),
        ),
    },
    "detector_inputs": {
        "INSERT": (
            Guard(Mechanism.TRIGGER, "dense next-sequence claim", ("29",)),
            Guard(Mechanism.CONSTRAINT, "snapshot claim and derivation provenance", ("30", "34")),
        ),
        "UPDATE": (Guard(Mechanism.TRIGGER, "input claims are immutable"),),
        "DELETE": (Guard(Mechanism.TRIGGER, "input claims are immutable"),),
    },
    "detector_checkpoints": {
        "INSERT": (Guard(Mechanism.CONSTRAINT, "one checkpoint per scope", ("47",)),),
        "UPDATE": (
            Guard(Mechanism.TRIGGER, "dense checkpoint advance follows an input claim", ("29",)),
            Guard(Mechanism.PRIVILEGE, "worker-only writes"),
        ),
        "DELETE": (
            Guard(Mechanism.TRIGGER, "checkpoint cannot be deleted"),
            Guard(Mechanism.PRIVILEGE, "worker-only writes"),
        ),
    },
    "discrepancies": {
        "INSERT": (
            Guard(
                Mechanism.CONSTRAINT,
                "recorded input, scope mode, own-scope episode and an existing revision required",
                ("41", "43", "55", "67"),
            ),
        ),
        "UPDATE": (Guard(Mechanism.TRIGGER, "discrepancy evidence is immutable"),),
        "DELETE": (Guard(Mechanism.TRIGGER, "discrepancy evidence is immutable"),),
    },
    "discrepancy_quotes": {
        "INSERT": (
            Guard(
                Mechanism.CONSTRAINT,
                "compared quote provenance",
            ),
        ),
        "UPDATE": (Guard(Mechanism.TRIGGER, "quote evidence is immutable"),),
        "DELETE": (Guard(Mechanism.TRIGGER, "quote evidence is immutable"),),
    },
    "detector_input_quotes": {
        "INSERT": (Guard(Mechanism.PRIVILEGE, "worker-only writes"),),
        "UPDATE": (Guard(Mechanism.TRIGGER, "input comparison evidence is immutable"),),
        "DELETE": (Guard(Mechanism.TRIGGER, "input comparison evidence is immutable"),),
    },
    # --- Wave 3 (WAVE-03-ACCEPTANCE §3) ---
    "episodes": {
        "INSERT": (
            Guard(
                Mechanism.CONSTRAINT,
                "one open episode per scope/event/outcome; state fields agree; outcome belongs "
                "to the event; is_live follows the scope",
                ("51", "61", "62", "70"),
            ),
            Guard(Mechanism.PRIVILEGE, "detector-only writes"),
        ),
        "UPDATE": (
            Guard(
                Mechanism.TRIGGER,
                "close-gated: mutable while open, frozen once closed; identity immutable",
                ("52", "54"),
            ),
            Guard(
                Mechanism.CONSTRAINT, "state, closed_at, closed_seq, close_reason agree", ("61",)
            ),
        ),
        "DELETE": (
            Guard(Mechanism.TRIGGER, "episodes cannot be deleted", ("53",)),
            Guard(Mechanism.CONSTRAINT, "ON DELETE RESTRICT from discrepancies and revisions"),
        ),
    },
    "episode_revisions": {
        "INSERT": (
            Guard(
                Mechanism.CONSTRAINT,
                "revision 1 is the opening; (episode, revision) is the key",
                ("66",),
            ),
            Guard(Mechanism.PRIVILEGE, "detector-only writes"),
        ),
        "UPDATE": (Guard(Mechanism.TRIGGER, "revisions are immutable", ("65",)),),
        "DELETE": (
            Guard(Mechanism.TRIGGER, "revisions are immutable", ("65",)),
            Guard(Mechanism.CONSTRAINT, "ON DELETE RESTRICT from discrepancies", ("67",)),
        ),
    },
    "detector_scope_finalizations": {
        "INSERT": (
            Guard(Mechanism.CONSTRAINT, "one finalization per scope"),
            Guard(Mechanism.PRIVILEGE, "detector-only writes"),
        ),
        "UPDATE": (Guard(Mechanism.TRIGGER, "finalization is append-only", ("65",)),),
        "DELETE": (Guard(Mechanism.TRIGGER, "finalization is append-only", ("65",)),),
    },
    # --- Wave 3 feed health (WAVE-03-ACCEPTANCE §4) ---
    "feed_health_events": {
        "INSERT": (
            Guard(
                Mechanism.CONSTRAINT,
                "real transitions only, except a same-state policy_change; policy_ref is id@hash",
                ("58",),
            ),
            Guard(Mechanism.PRIVILEGE, "written only through the evaluator"),
        ),
        "UPDATE": (Guard(Mechanism.TRIGGER, "the health history is append-only", ("57",)),),
        "DELETE": (Guard(Mechanism.TRIGGER, "the health history is append-only", ("57",)),),
    },
    "feed_health_state": {
        "INSERT": (
            Guard(
                Mechanism.CONSTRAINT,
                "bound to its exact event; unknown without a session; rate equals its counts",
                ("59", "60", "68", "69", "71", "72"),
            ),
            Guard(Mechanism.PRIVILEGE, "written only through the evaluator"),
        ),
        "UPDATE": (
            Guard(
                Mechanism.PRIVILEGE,
                "the application role cannot update the projection; the evaluator can",
                ("56",),
            ),
            Guard(Mechanism.CONSTRAINT, "the same CHECKs and four-column FK on every update"),
        ),
        "DELETE": (Guard(Mechanism.PRIVILEGE, "the application role holds no DELETE"),),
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
        # Race column of each record: Wave 2's 23 and 47; Wave 3's 52 and 64 (§9).
        return Mechanism.LOCK in self.mechanisms or self.id in {"23", "47", "52", "64"}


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
        PathSpec(
            "16", "INSERT quote_confirmations outside a building derivation", (Mechanism.LOCK,)
        ),
        PathSpec("17", "INSERT market_snapshots outside a building derivation", (Mechanism.LOCK,)),
        PathSpec(
            "18",
            "INSERT outcome_quotes or derived_quotes outside a building derivation",
            (Mechanism.LOCK,),
        ),
        PathSpec("19", "UPDATE/DELETE any derived artefact", (Mechanism.TRIGGER,)),
        PathSpec(
            "23",
            "complete only when all five response and market clauses hold",
            (Mechanism.TRIGGER,),
        ),
        PathSpec("24", "UPDATE/DELETE terminal derivation", (Mechanism.TRIGGER,)),
        PathSpec(
            "25", "mix mapping versions in a provider outcome mapping", (Mechanism.CONSTRAINT,)
        ),
        PathSpec(
            "26", "INSERT a derived quote without an outcome membership", (Mechanism.CONSTRAINT,)
        ),
        PathSpec("27", "duplicate stable venue-observation identity", (Mechanism.CONSTRAINT,)),
        PathSpec("28", "de-vig an incomplete outcome set", (Mechanism.TRIGGER,)),
        PathSpec("32", "cross-session derived provenance", (Mechanism.CONSTRAINT,)),
        PathSpec("33", "snapshot under excluded market accounting", (Mechanism.CONSTRAINT,)),
        PathSpec(
            "35",
            "membership venue/market/outcome differs from its observation",
            (Mechanism.CONSTRAINT,),
        ),
        PathSpec("37", "market and response venue differ", (Mechanism.CONSTRAINT,)),
        PathSpec("38", "market accounting under excluded response", (Mechanism.CONSTRAINT,)),
        PathSpec("39", "mapping outcome belongs to another event", (Mechanism.CONSTRAINT,)),
        PathSpec("40", "snapshot venue differs from response venue", (Mechanism.CONSTRAINT,)),
        PathSpec(
            "42", "confirmation response differs from snapshot response", (Mechanism.CONSTRAINT,)
        ),
        PathSpec("44", "account a market absent from parser enumeration", (Mechanism.CONSTRAINT,)),
        PathSpec("45", "UPDATE/DELETE parser market enumeration", (Mechanism.TRIGGER,)),
        PathSpec(
            "46",
            "membership outcome differs from approved provider-outcome map",
            (Mechanism.CONSTRAINT,),
        ),
        PathSpec("48", "venue observation has no price component", (Mechanism.CONSTRAINT,)),
        PathSpec(
            "49",
            "Wave 2 venue observation uses identity version other than 2",
            (Mechanism.CONSTRAINT,),
        ),
        PathSpec(
            "50",
            "extend parser enumeration after market accounting starts",
            (Mechanism.TRIGGER,),
        ),
        PathSpec("29", "dense checkpoint and input sequence advance", (Mechanism.TRIGGER,)),
        PathSpec("30", "claim each snapshot exactly once in a scope", (Mechanism.CONSTRAINT,)),
        PathSpec(
            "34",
            "detector input snapshot belongs to a different derivation",
            (Mechanism.CONSTRAINT,),
        ),
        PathSpec("36", "repoint an immutable detector scope", (Mechanism.TRIGGER,)),
        PathSpec("41", "discrepancy at an unrecorded detector sequence", (Mechanism.CONSTRAINT,)),
        PathSpec(
            "43", "discrepancy live/replay label differs from its scope", (Mechanism.CONSTRAINT,)
        ),
        PathSpec(
            "47", "create-then-lock first worker race, live and replay", (Mechanism.CONSTRAINT,)
        ),
        # --- Wave 3 (WAVE-03-ACCEPTANCE §9) ---
        PathSpec(
            "51", "a second open episode for one scope/event/outcome", (Mechanism.CONSTRAINT,)
        ),
        PathSpec("52", "UPDATE a closed episode", (Mechanism.TRIGGER,)),
        PathSpec("53", "DELETE any episode", (Mechanism.TRIGGER,)),
        PathSpec("54", "UPDATE an episode's identity columns", (Mechanism.TRIGGER,)),
        PathSpec(
            "55", "a discrepancy whose episode belongs to another scope", (Mechanism.CONSTRAINT,)
        ),
        PathSpec(
            "61",
            "episode state disagrees with closed_at/closed_seq/close_reason, or unlisted reason",
            (Mechanism.CONSTRAINT,),
        ),
        PathSpec("62", "episode is_live disagrees with its scope", (Mechanism.CONSTRAINT,)),
        PathSpec("64", "INSERT a detector input for a finalized scope", (Mechanism.TRIGGER,)),
        PathSpec(
            "65",
            "UPDATE/DELETE episode revisions or scope finalizations",
            (Mechanism.TRIGGER,),
        ),
        PathSpec(
            "66",
            "revision 1 not episode_opened, or a later revision claiming episode_opened",
            (Mechanism.CONSTRAINT,),
        ),
        PathSpec(
            "67", "a discrepancy naming a revision that does not exist", (Mechanism.CONSTRAINT,)
        ),
        PathSpec("70", "an episode outcome that belongs to another event", (Mechanism.CONSTRAINT,)),
        PathSpec(
            "73",
            "create a detector scope or process a batch while the backfill holds the lock",
            (Mechanism.LOCK,),
        ),
        # --- Wave 3 feed health (WAVE-03-ACCEPTANCE §9) ---
        PathSpec("56", "UPDATE feed_health_state as the application role", (Mechanism.PRIVILEGE,)),
        PathSpec("57", "UPDATE/DELETE feed_health_events", (Mechanism.TRIGGER,)),
        PathSpec(
            "58",
            "a same-state health event whose reason is not policy_change",
            (Mechanism.CONSTRAINT,),
        ),
        PathSpec(
            "59",
            "a projection with no session and a state other than unknown",
            (Mechanism.CONSTRAINT,),
        ),
        PathSpec(
            "60", "a projection with nothing parsed and a non-null rate", (Mechanism.CONSTRAINT,)
        ),
        PathSpec(
            "63", "concurrent evaluators writing two transitions for one venue", (Mechanism.LOCK,)
        ),
        PathSpec(
            "68",
            "a projection naming another venue's event, or one disagreeing on state or policy",
            (Mechanism.CONSTRAINT,),
        ),
        PathSpec(
            "69", "a projection remembering a success with no session", (Mechanism.CONSTRAINT,)
        ),
        PathSpec(
            "71",
            "a rejection_rate unequal to its own numerator / denominator",
            (Mechanism.CONSTRAINT,),
        ),
        PathSpec("72", "markets parsed with a null rejection_rate", (Mechanism.CONSTRAINT,)),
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
    },
    # Wave 3: the third mechanism class. Closing requires the close fields (§3.5 CHECKs).
    ("episodes", "state"): {
        "open": StateRule(frozenset()),
        "closed": StateRule(
            frozenset({"open"}), terminal=True, entry_predicate="closed_requires_close_fields"
        ),
    },
}
