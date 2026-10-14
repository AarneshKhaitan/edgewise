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
# Wave 4 MR-A (record §2.2, decision 2): the role the explanation worker connects as. It writes the
# append-only evidence and artifact relations directly and everything else through the definer
# procedures of record §17.11.
WORKER_ROLE = "edgewise_worker"


class Mechanism(StrEnum):
    LOCK = "guarded-by-lock"
    TRIGGER = "guarded-by-trigger"
    CONSTRAINT = "guarded-by-constraint"
    PRIVILEGE = "guarded-by-privilege"
    UNRESTRICTED = "unrestricted-by-design"
    PROCEDURE = "guarded-by-procedure"  # a check inside a SECURITY DEFINER procedure (Wave 4)
    META_TEST = "guarded-by-meta-test"  # a build-time catalog reconciliation (Wave 4, §8.2)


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
    # Wave 4 MR-A (record §17.12): the API reads the explanation layer and writes none of it
    **{
        table: frozenset({"SELECT"})
        for table in (
            "analysts",
            "llm_prices",
            "explanation_request_packets",
            "llm_response_artifacts",
            "budget_ledger",
            "budget_daily_usage",
            "evidence_items",
            "evidence_snapshots",
            "evidence_snapshot_items",
            "explanation_job_transitions",
            "explanation_jobs",
            "explanation_job_evidence",
            "explanation_attempts",
            "explanation_attempt_results",
            "budget_reservations",
            "budget_reservation_settlements",
            "explanations",
            "explanation_evidence",
            # Wave 4 MR-C (record §18.10)
            "eval_datasets",
            "eval_cases",
            "backtest_runs",
            "run_input_manifests",
            "run_input_sessions",
            "run_case_inputs",
            "run_case_results",
            "backtest_results",
        )
    },
    # The lease is readable column by column only: capability_sha256 is never readable (A-28).
    "run_leases": frozenset(),
    # Revision 2.14 row 5: the capture queue, written only through its four definer procedures
    "capture_requests": frozenset({"SELECT"}),
    # Revision 2.14 row 9: reachability probes, written only through record_venue_probe
    "venue_probes": frozenset({"SELECT"}),
}

# What edgewise_worker may hold, on every relation it holds anything on (record §17.12). Absent
# means nothing. The procedures are its only route to jobs, attempts, money and explanations.
WORKER_PRIVILEGES: dict[str, frozenset[str]] = {
    **{
        table: frozenset({"SELECT"})
        for table, held in APP_PRIVILEGES.items()
        if table
        in {
            "analysts",
            "llm_prices",
            "budget_ledger",
            "budget_daily_usage",
            "explanation_job_transitions",
            "explanation_jobs",
            "explanation_job_evidence",
            "explanation_attempts",
            "explanation_attempt_results",
            "budget_reservations",
            "budget_reservation_settlements",
            "explanations",
            "explanation_evidence",
            "episodes",
            "episode_revisions",
            "discrepancies",
            "eval_datasets",
            "eval_cases",
            "backtest_runs",
            "run_input_manifests",
            "run_input_sessions",
            "run_case_inputs",
            "run_case_results",
            "backtest_results",
        }
    },
    **{
        table: frozenset({"SELECT", "INSERT"})
        for table in (
            "evidence_items",
            "evidence_snapshots",
            "evidence_snapshot_items",
            "explanation_request_packets",
            "llm_response_artifacts",
        )
    },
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
    # --- Wave 4 MR-A (WAVE-04-ACCEPTANCE §4–§6, §17) ---
    "analysts": {
        "INSERT": (
            Guard(
                Mechanism.CONSTRAINT,
                "kind decides identity; one system analyst; unique Clerk id; privileged is an "
                "active human",
                ("88", "89", "206"),
            ),
            Guard(Mechanism.PRIVILEGE, "neither application role may write analysts", ("90",)),
        ),
        "UPDATE": (
            Guard(Mechanism.TRIGGER, "identity is immutable", ("207",)),
            Guard(Mechanism.CONSTRAINT, "privileged is an active human", ("88",)),
            Guard(Mechanism.PRIVILEGE, "is_privileged is not client-writable", ("90",)),
        ),
        "DELETE": (
            Guard(Mechanism.TRIGGER, "no analyst is ever deleted", ("207",)),
            Guard(Mechanism.PRIVILEGE, "neither application role may write analysts", ("90",)),
        ),
    },
    "llm_prices": {
        "INSERT": (
            Guard(Mechanism.CONSTRAINT, "the price key pins provider, model and rates"),
            Guard(Mechanism.PRIVILEGE, "a price is recorded by the operator under D5"),
        ),
        "UPDATE": (Guard(Mechanism.TRIGGER, "a price change is a new price_ref", ("128",)),),
        "DELETE": (Guard(Mechanism.TRIGGER, "a price change is a new price_ref", ("128",)),),
    },
    "explanation_request_packets": {
        "INSERT": (
            Guard(
                Mechanism.CONSTRAINT,
                "retained bytes are non-empty; payload_ref is generated from the digest",
                ("183",),
            ),
        ),
        "UPDATE": (Guard(Mechanism.TRIGGER, "retained artifacts are append-only", ("185",)),),
        "DELETE": (Guard(Mechanism.TRIGGER, "retained artifacts are append-only", ("185",)),),
    },
    "llm_response_artifacts": {
        "INSERT": (
            Guard(Mechanism.CONSTRAINT, "payload_ref is generated from the digest", ("189",)),
        ),
        "UPDATE": (Guard(Mechanism.TRIGGER, "retained artifacts are append-only", ("185",)),),
        "DELETE": (Guard(Mechanism.TRIGGER, "retained artifacts are append-only", ("185",)),),
    },
    "budget_ledger": {
        "INSERT": (
            Guard(
                Mechanism.CONSTRAINT, "one system ledger, one account ledger per analyst", ("109",)
            ),
            Guard(Mechanism.PRIVILEGE, "ledgers are operator configuration"),
        ),
        "UPDATE": (
            Guard(
                Mechanism.CONSTRAINT,
                "reserved + spent <= cap, under the row lock",
                ("92", "111"),
            ),
            Guard(Mechanism.PRIVILEGE, "moved only by the definer procedures"),
        ),
        "DELETE": (
            Guard(Mechanism.CONSTRAINT, "ON DELETE RESTRICT from jobs, reservations and usage"),
            Guard(Mechanism.PRIVILEGE, "ledgers are operator configuration"),
        ),
    },
    "budget_daily_usage": {
        "INSERT": (
            Guard(Mechanism.CONSTRAINT, "one row per budget and UTC day", ("130",)),
            Guard(Mechanism.PRIVILEGE, "created only by reserve_on_ledger"),
        ),
        "UPDATE": (
            Guard(Mechanism.CONSTRAINT, "calls_used <= calls_cap, under the row lock", ("129",)),
            Guard(Mechanism.PRIVILEGE, "incremented only by reserve_on_ledger"),
        ),
        "DELETE": (Guard(Mechanism.PRIVILEGE, "usage history is never deleted by the app"),),
    },
    "evidence_items": {
        "INSERT": (
            Guard(Mechanism.CONSTRAINT, "available_at is the later of publication and sight"),
        ),
        "UPDATE": (Guard(Mechanism.TRIGGER, "evidence items are append-only", ("164",)),),
        "DELETE": (Guard(Mechanism.TRIGGER, "evidence items are append-only", ("164",)),),
    },
    "evidence_snapshots": {
        "INSERT": (
            Guard(Mechanism.CONSTRAINT, "the (id, cutoff_at) and (id, is_bound) keys"),
            Guard(Mechanism.TRIGGER, "item_count reconciled at commit", ("190",)),
        ),
        "UPDATE": (Guard(Mechanism.TRIGGER, "frozen once bound; count reconciled", ("82", "192")),),
        "DELETE": (Guard(Mechanism.TRIGGER, "snapshots are never deleted", ("82",)),),
    },
    "evidence_snapshot_items": {
        "INSERT": (
            Guard(Mechanism.LOCK, "items freeze once the snapshot is bound", ("83",)),
            Guard(
                Mechanism.CONSTRAINT,
                "BR-07: available_at within the cutoff, not understated",
                ("80", "81"),
            ),
            Guard(Mechanism.TRIGGER, "count reconciled at commit", ("191",)),
        ),
        "UPDATE": (Guard(Mechanism.TRIGGER, "items freeze once the snapshot is bound", ("83",)),),
        "DELETE": (
            Guard(Mechanism.TRIGGER, "items freeze once bound; count reconciled", ("83", "191")),
        ),
    },
    "explanation_job_transitions": {
        "INSERT": (
            Guard(Mechanism.TRIGGER, "the matrix is policy, written by the migration", ("182",)),
            Guard(Mechanism.PRIVILEGE, "no application role writes policy", ("182",)),
        ),
        "UPDATE": (
            Guard(Mechanism.TRIGGER, "the matrix is policy, written by the migration", ("182",)),
            Guard(Mechanism.PRIVILEGE, "no application role writes policy", ("182",)),
        ),
        "DELETE": (
            Guard(Mechanism.TRIGGER, "the matrix is policy, written by the migration", ("182",)),
            Guard(Mechanism.PRIVILEGE, "no application role writes policy", ("182",)),
        ),
    },
    "explanation_jobs": {
        "INSERT": (
            Guard(Mechanism.TRIGGER, "born queued with no retries", ("208",)),
            Guard(
                Mechanism.CONSTRAINT,
                "one live job per revision; cutoffs; defer reasons; scoped budget slots",
                ("74", "76", "79", "96", "110"),
            ),
            Guard(Mechanism.PRIVILEGE, "created only through create_live_explanation_job"),
        ),
        "UPDATE": (
            Guard(
                Mechanism.TRIGGER,
                "the transition matrix, done preconditions, bounded retry, terminal freeze",
                ("171", "172", "173", "181"),
            ),
            Guard(Mechanism.PRIVILEGE, "state moves only through the procedures"),
        ),
        "DELETE": (
            Guard(Mechanism.TRIGGER, "a terminal job is never deleted", ("173",)),
            Guard(Mechanism.PRIVILEGE, "no application role deletes jobs"),
        ),
    },
    "explanation_job_evidence": {
        "INSERT": (
            Guard(
                Mechanism.CONSTRAINT,
                "one frozen snapshot and one counted packet per job, at the job's cutoff",
                ("93", "94", "162"),
            ),
            Guard(Mechanism.PRIVILEGE, "written only by bind_job_evidence"),
        ),
        "UPDATE": (Guard(Mechanism.TRIGGER, "the binding is append-only", ("161",)),),
        "DELETE": (Guard(Mechanism.TRIGGER, "the binding is append-only", ("161",)),),
    },
    "explanation_attempts": {
        "INSERT": (
            Guard(
                Mechanism.CONSTRAINT,
                "the bound is exact; price, packet and binding keys",
                ("138", "139", "140", "141", "160", "184"),
            ),
            Guard(Mechanism.PRIVILEGE, "begun only through begin_attempt"),
        ),
        "UPDATE": (Guard(Mechanism.TRIGGER, "attempts are append-only", ("78",)),),
        "DELETE": (Guard(Mechanism.TRIGGER, "attempts are append-only", ("78",)),),
    },
    "explanation_attempt_results": {
        "INSERT": (
            Guard(
                Mechanism.CONSTRAINT,
                "zero-or-one per attempt; cost derived; labels follow figures; bodies retained",
                (
                    "103",
                    "104",
                    "125",
                    "126",
                    "127",
                    "142",
                    "143",
                    "154",
                    "174",
                    "186",
                    "187",
                    "188",
                    "189",
                ),
            ),
            Guard(Mechanism.PRIVILEGE, "written only through settle_attempt"),
        ),
        "UPDATE": (Guard(Mechanism.TRIGGER, "results are append-only"),),
        "DELETE": (Guard(Mechanism.TRIGGER, "results are append-only"),),
    },
    "budget_reservations": {
        "INSERT": (
            Guard(Mechanism.LOCK, "no reservation under an unreconciled fault", ("153",)),
            Guard(Mechanism.CONSTRAINT, "one per attempt, at the attempt's bound", ("105", "106")),
        ),
        "UPDATE": (Guard(Mechanism.TRIGGER, "reservations are append-only"),),
        "DELETE": (Guard(Mechanism.TRIGGER, "reservations are append-only"),),
    },
    "budget_reservation_settlements": {
        "INSERT": (
            Guard(
                Mechanism.CONSTRAINT,
                "once only; charge within the reservation; the disposition rule",
                ("107", "108", "124", "150", "151", "152"),
            ),
            Guard(Mechanism.PRIVILEGE, "written only through settle_attempt"),
        ),
        "UPDATE": (Guard(Mechanism.TRIGGER, "settlements are append-only"),),
        "DELETE": (Guard(Mechanism.TRIGGER, "settlements are append-only"),),
    },
    "explanations": {
        "INSERT": (
            Guard(
                Mechanism.CONSTRAINT,
                "only for a done job, an ok result and the bound snapshot; VAL-05",
                ("75", "77", "95", "155", "170"),
            ),
            Guard(Mechanism.TRIGGER, "citation count reconciled at commit", ("169",)),
            Guard(Mechanism.PRIVILEGE, "written only by commit_explanation", ("180",)),
        ),
        "UPDATE": (
            Guard(Mechanism.TRIGGER, "explanations are append-only"),
            Guard(Mechanism.PRIVILEGE, "written only by commit_explanation", ("180",)),
        ),
        "DELETE": (
            Guard(Mechanism.TRIGGER, "explanations are append-only"),
            Guard(Mechanism.PRIVILEGE, "written only by commit_explanation", ("180",)),
        ),
    },
    "explanation_evidence": {
        "INSERT": (
            Guard(
                Mechanism.CONSTRAINT,
                "the explanation, its snapshot, membership, availability and cutoff",
                ("165", "166", "167", "179"),
            ),
            Guard(Mechanism.TRIGGER, "count and contiguous ordinals at commit", ("177", "178")),
            Guard(Mechanism.PRIVILEGE, "written only by commit_explanation", ("180",)),
        ),
        "UPDATE": (
            Guard(Mechanism.TRIGGER, "citations are append-only", ("168",)),
            Guard(Mechanism.PRIVILEGE, "written only by commit_explanation", ("180",)),
        ),
        "DELETE": (
            Guard(Mechanism.TRIGGER, "citations are append-only", ("168",)),
            Guard(Mechanism.PRIVILEGE, "written only by commit_explanation", ("180",)),
        ),
    },
    # --- Wave 4 MR-C (WAVE-04-ACCEPTANCE §7, §18) ---
    "eval_datasets": {
        "INSERT": (
            Guard(Mechanism.CONSTRAINT, "frozen fields agree; unique slug"),
            Guard(Mechanism.PRIVILEGE, "created only through create_eval_dataset"),
        ),
        "UPDATE": (
            Guard(
                Mechanism.TRIGGER, "draft -> frozen only; a frozen dataset is immutable", ("87",)
            ),
            Guard(Mechanism.PRIVILEGE, "frozen only through freeze_eval_dataset", ("212",)),
        ),
        "DELETE": (
            Guard(Mechanism.TRIGGER, "a frozen dataset is never deleted", ("87",)),
            Guard(Mechanism.CONSTRAINT, "ON DELETE RESTRICT from cases and runs"),
        ),
    },
    "eval_cases": {
        "INSERT": (
            Guard(Mechanism.LOCK, "no case joins a frozen dataset", ("86",)),
            Guard(Mechanism.CONSTRAINT, "IN-04 fields; the key is the discrepancy", ("210",)),
        ),
        "UPDATE": (Guard(Mechanism.TRIGGER, "a frozen dataset's cases are immutable", ("86",)),),
        "DELETE": (Guard(Mechanism.TRIGGER, "a frozen dataset's cases are immutable", ("86",)),),
    },
    "backtest_runs": {
        "INSERT": (
            Guard(Mechanism.CONSTRAINT, "a frozen dataset; terminal fields agree", ("211",)),
            Guard(Mechanism.PRIVILEGE, "created only through create_backtest_run"),
        ),
        "UPDATE": (
            Guard(
                Mechanism.TRIGGER,
                "the lifecycle, a final manifest, no lease at a terminal state, terminal freeze",
                ("119", "120", "121", "199"),
            ),
            Guard(Mechanism.PRIVILEGE, "moved only by the definer procedures"),
        ),
        "DELETE": (
            Guard(
                Mechanism.TRIGGER, "only an explicitly disposable queued or aborted run", ("122",)
            ),
            Guard(Mechanism.PRIVILEGE, "no application role deletes runs"),
        ),
    },
    "run_input_manifests": {
        "INSERT": (Guard(Mechanism.CONSTRAINT, "final fields agree"),),
        "UPDATE": (Guard(Mechanism.TRIGGER, "a final manifest is immutable", ("123",)),),
        "DELETE": (Guard(Mechanism.TRIGGER, "a final manifest is never deleted", ("123",)),),
    },
    "run_input_sessions": {
        "INSERT": (
            Guard(Mechanism.LOCK, "membership freezes with the manifest", ("136",)),
            Guard(Mechanism.CONSTRAINT, "a sealed session and a complete derivation", ("84", "97")),
        ),
        "UPDATE": (
            Guard(Mechanism.TRIGGER, "membership freezes with the manifest", ("136", "137")),
        ),
        "DELETE": (Guard(Mechanism.TRIGGER, "membership freezes with the manifest", ("136",)),),
    },
    "run_leases": {
        "INSERT": (
            Guard(Mechanism.CONSTRAINT, "one current lease per run", ("98",)),
            Guard(Mechanism.PRIVILEGE, "acquired only through acquire_run_lease", ("146", "157")),
        ),
        "UPDATE": (Guard(Mechanism.TRIGGER, "supersede once; identity immutable", ("91", "99")),),
        "DELETE": (Guard(Mechanism.TRIGGER, "leases are append-only", ("91",)),),
    },
    "run_case_inputs": {
        "INSERT": (
            Guard(Mechanism.LOCK, "under the current lease", ("116",)),
            Guard(
                Mechanism.CONSTRAINT,
                "the job is this run's, its bound snapshot, at the case's own cutoff",
                ("102", "112", "113", "114"),
            ),
        ),
        "UPDATE": (Guard(Mechanism.TRIGGER, "case inputs are append-only"),),
        "DELETE": (Guard(Mechanism.TRIGGER, "case inputs are append-only"),),
    },
    "run_case_results": {
        "INSERT": (
            Guard(Mechanism.LOCK, "under the current lease", ("116",)),
            Guard(Mechanism.CONSTRAINT, "only for a bound case identity", ("115",)),
        ),
        "UPDATE": (Guard(Mechanism.TRIGGER, "case results are append-only"),),
        "DELETE": (Guard(Mechanism.TRIGGER, "case results are append-only"),),
    },
    "backtest_results": {
        "INSERT": (
            Guard(Mechanism.LOCK, "under the current lease", ("100",)),
            Guard(Mechanism.CONSTRAINT, "unavailable, never zero", ("101",)),
        ),
        "UPDATE": (Guard(Mechanism.TRIGGER, "results are append-only"),),
        "DELETE": (Guard(Mechanism.TRIGGER, "results are append-only"),),
    },
    # --- revision 2.14 row 5: capture sessions requested from the dashboard ---
    "capture_requests": {
        "INSERT": (
            Guard(Mechanism.CONSTRAINT, "one open request; bounded length; state fields agree"),
            Guard(Mechanism.PRIVILEGE, "created only through request_capture_session"),
        ),
        "UPDATE": (
            Guard(Mechanism.CONSTRAINT, "state fields agree; done needs its session"),
            Guard(
                Mechanism.PRIVILEGE,
                "moved only by claim_capture_request, attach_capture_session and "
                "finish_capture_request",
            ),
        ),
        "DELETE": (Guard(Mechanism.PRIVILEGE, "no application role deletes a request"),),
    },
    # --- revision 2.14 row 9: venue reachability probes ---
    "venue_probes": {
        "INSERT": (
            Guard(Mechanism.CONSTRAINT, "reachable exactly when no failure; a known failure kind"),
            Guard(Mechanism.PRIVILEGE, "recorded only through record_venue_probe"),
        ),
        "UPDATE": (Guard(Mechanism.TRIGGER, "probes are append-only"),),
        "DELETE": (Guard(Mechanism.TRIGGER, "probes are append-only"),),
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
    race: bool = False  # the record's Race column says yes (Wave 4 declares it per path)

    @property
    def needs_race_test(self) -> bool:
        # Race column of each record: Wave 2's 23 and 47; Wave 3's 52 and 64 (§9).
        return self.race or Mechanism.LOCK in self.mechanisms or self.id in {"23", "47", "52", "64"}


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
        # --- Wave 4 MR-A (WAVE-04-ACCEPTANCE §9; 206-209 added by revision 2.11) ---
        PathSpec(
            "74", "a second live explanation job for one episode revision", (Mechanism.CONSTRAINT,)
        ),
        PathSpec("75", "an explanation for a job that is not done", (Mechanism.CONSTRAINT,)),
        PathSpec(
            "76", "a deferred job with no reason, or an unlisted reason", (Mechanism.CONSTRAINT,)
        ),
        PathSpec(
            "77", "unresolved with a confidence, or supported without one", (Mechanism.CONSTRAINT,)
        ),
        PathSpec("78", "UPDATE/DELETE explanation_attempts", (Mechanism.TRIGGER,)),
        PathSpec(
            "79",
            "run_cutoff_at disagreeing with run_id, or a job with no cutoff",
            (Mechanism.CONSTRAINT,),
        ),
        PathSpec(
            "80", "a snapshot item available after the snapshot cutoff", (Mechanism.CONSTRAINT,)
        ),
        PathSpec("81", "a snapshot item understating its available_at", (Mechanism.CONSTRAINT,)),
        PathSpec("82", "UPDATE/DELETE a bound evidence snapshot", (Mechanism.TRIGGER,), race=True),
        PathSpec(
            "83", "INSERT/UPDATE/DELETE items of a bound snapshot", (Mechanism.LOCK,), race=True
        ),
        PathSpec("88", "a privileged analyst that is not an active human", (Mechanism.CONSTRAINT,)),
        PathSpec(
            "89",
            "a second analyst for one clerk_user_id or system_key, or a second system analyst",
            (Mechanism.CONSTRAINT,),
        ),
        PathSpec(
            "90", "INSERT/UPDATE/DELETE analysts as either application role", (Mechanism.PRIVILEGE,)
        ),
        PathSpec(
            "92",
            "reserve beyond a ledger's cap or its daily-call ceiling",
            (Mechanism.CONSTRAINT,),
            race=True,
        ),
        PathSpec(
            "93", "bind a snapshot whose cutoff differs from its job's", (Mechanism.CONSTRAINT,)
        ),
        PathSpec("94", "bind a second snapshot to one job", (Mechanism.CONSTRAINT,)),
        PathSpec(
            "95",
            "commit an explanation citing a snapshot not bound to the job",
            (Mechanism.CONSTRAINT,),
        ),
        PathSpec(
            "96", "a historical job whose cutoff is after its run's cutoff", (Mechanism.CONSTRAINT,)
        ),
        PathSpec("103", "a result for an attempt that does not exist", (Mechanism.CONSTRAINT,)),
        PathSpec("104", "a second result for one attempt", (Mechanism.CONSTRAINT,)),
        PathSpec(
            "105",
            "a reservation whose amount disagrees with its attempt's bound",
            (Mechanism.CONSTRAINT,),
        ),
        PathSpec("106", "a second reservation for one attempt", (Mechanism.CONSTRAINT,)),
        PathSpec(
            "107",
            "a reclaimed settlement releasing less, or a mismatched amount",
            (Mechanism.CONSTRAINT,),
        ),
        PathSpec("108", "a second settlement for one reservation", (Mechanism.CONSTRAINT,)),
        PathSpec(
            "109",
            "a second system ledger, or a second account ledger for one analyst",
            (Mechanism.CONSTRAINT,),
        ),
        PathSpec(
            "110", "a job budget slot naming a ledger of the other scope", (Mechanism.CONSTRAINT,)
        ),
        PathSpec(
            "111",
            "reserve beyond the per-account cap while the system ledger has room",
            (Mechanism.CONSTRAINT,),
            race=True,
        ),
        PathSpec("124", "a settlement charging more than its reservation", (Mechanism.CONSTRAINT,)),
        PathSpec(
            "125",
            "a provider_reported_cents its usage and rates do not derive",
            (Mechanism.CONSTRAINT,),
        ),
        PathSpec(
            "126",
            "a result priced with rates that are not its price_ref's",
            (Mechanism.CONSTRAINT,),
        ),
        PathSpec(
            "127",
            "a result priced under a different price_ref than its attempt",
            (Mechanism.CONSTRAINT,),
        ),
        PathSpec("128", "UPDATE/DELETE an llm_prices row", (Mechanism.TRIGGER,)),
        PathSpec(
            "129", "a daily-usage increment past that day's cap", (Mechanism.CONSTRAINT,), race=True
        ),
        PathSpec(
            "130",
            "a second daily-usage row for one budget and day",
            (Mechanism.CONSTRAINT,),
            race=True,
        ),
        PathSpec(
            "138",
            "an attempt whose reserved_cents is not its derived bound",
            (Mechanism.CONSTRAINT,),
        ),
        PathSpec(
            "139",
            "an attempt whose provider/model disagree with its price row",
            (Mechanism.CONSTRAINT,),
        ),
        PathSpec("140", "an attempt whose rates are not its price_ref's", (Mechanism.CONSTRAINT,)),
        PathSpec(
            "141",
            "an attempt whose input count is not its packet's recorded count",
            (Mechanism.CONSTRAINT,),
        ),
        PathSpec("142", "reasoning_tokens exceeding output_tokens", (Mechanism.CONSTRAINT,)),
        PathSpec("143", "a result mislabelled against its own figures", (Mechanism.CONSTRAINT,)),
        PathSpec(
            "150",
            "a capped settlement without a note, the reservation charge, or the true figure",
            (Mechanism.CONSTRAINT,),
        ),
        PathSpec(
            "151",
            "a settled charge other than the provider figure, or a reclaimed one with a figure",
            (Mechanism.CONSTRAINT,),
        ),
        PathSpec("152", "a settlement figure that is not its result's", (Mechanism.CONSTRAINT,)),
        PathSpec(
            "153",
            "a reservation against a ledger with an unreconciled fault",
            (Mechanism.LOCK,),
            race=True,
        ),
        PathSpec(
            "154", "ok over the reservation, or over_bound within it", (Mechanism.CONSTRAINT,)
        ),
        PathSpec("155", "an explanation on an over_bound attempt", (Mechanism.CONSTRAINT,)),
        PathSpec(
            "160",
            "an attempt sending a packet other than its job's bound packet",
            (Mechanism.CONSTRAINT,),
        ),
        PathSpec("161", "UPDATE/DELETE an explanation_job_evidence row", (Mechanism.TRIGGER,)),
        PathSpec("162", "a binding to a snapshot that is not frozen", (Mechanism.CONSTRAINT,)),
        PathSpec(
            "163",
            "binding a snapshot whose cutoff differs, checked under its lock",
            (Mechanism.PROCEDURE,),
            race=True,
        ),
        PathSpec("164", "UPDATE/DELETE an evidence item", (Mechanism.TRIGGER,)),
        PathSpec(
            "165", "a citation naming no explanation, or another snapshot", (Mechanism.CONSTRAINT,)
        ),
        PathSpec("166", "a citation of an item absent from the snapshot", (Mechanism.CONSTRAINT,)),
        PathSpec(
            "167",
            "a citation misstating availability, or later than the cutoff",
            (Mechanism.CONSTRAINT,),
        ),
        PathSpec("168", "UPDATE/DELETE a citation", (Mechanism.TRIGGER,)),
        PathSpec(
            "169",
            "an explanation whose citation_count disagrees with its rows",
            (Mechanism.TRIGGER,),
        ),
        PathSpec("170", "a supported classification with no citation", (Mechanism.CONSTRAINT,)),
        PathSpec("171", "a job transition absent from the matrix", (Mechanism.TRIGGER,)),
        PathSpec(
            "172", "done without an ok result or without an explanation", (Mechanism.TRIGGER,)
        ),
        PathSpec(
            "173",
            "UPDATE/DELETE a terminal job; an unincremented or excess retry",
            (Mechanism.TRIGGER,),
        ),
        PathSpec("174", "an ok result with no usage or cost", (Mechanism.CONSTRAINT,)),
        PathSpec(
            "175", "binding evidence to a job that is not queued", (Mechanism.PROCEDURE,), race=True
        ),
        PathSpec(
            "176", "binding a second snapshot or packet to a job", (Mechanism.PROCEDURE,), race=True
        ),
        PathSpec("177", "a citation added after commit, breaking the count", (Mechanism.TRIGGER,)),
        PathSpec("178", "citation ordinals that are not contiguous", (Mechanism.TRIGGER,)),
        PathSpec(
            "179", "a citation for a job with no committed explanation", (Mechanism.CONSTRAINT,)
        ),
        PathSpec(
            "180",
            "INSERT/UPDATE/DELETE explanations or citations as an application role",
            (Mechanism.PRIVILEGE,),
        ),
        PathSpec(
            "181",
            "retry_count changed off running -> queued, or by more than one",
            (Mechanism.TRIGGER,),
        ),
        PathSpec("182", "INSERT/UPDATE/DELETE the job transition matrix", (Mechanism.TRIGGER,)),
        PathSpec(
            "183",
            "a packet claiming zero bytes, or a write to its payload_ref",
            (Mechanism.CONSTRAINT,),
        ),
        PathSpec("184", "an attempt citing a packet never registered", (Mechanism.CONSTRAINT,)),
        PathSpec(
            "185", "UPDATE/DELETE a request packet or response artifact", (Mechanism.TRIGGER,)
        ),
        PathSpec(
            "186", "a body-reading outcome with no retained response", (Mechanism.CONSTRAINT,)
        ),
        PathSpec("187", "reported usage with no retained response", (Mechanism.CONSTRAINT,)),
        PathSpec("188", "a timeout carrying a response artifact", (Mechanism.CONSTRAINT,)),
        PathSpec("189", "a result citing a response with no artifact row", (Mechanism.CONSTRAINT,)),
        PathSpec(
            "190",
            "a snapshot whose declared item_count disagrees with its rows",
            (Mechanism.TRIGGER,),
        ),
        PathSpec(
            "191", "adding or deleting an item without adjusting item_count", (Mechanism.TRIGGER,)
        ),
        PathSpec(
            "192", "raising item_count with no matching membership change", (Mechanism.TRIGGER,)
        ),
        PathSpec(
            "206",
            "an analyst whose kind disagrees with its identity columns",
            (Mechanism.CONSTRAINT,),
        ),
        PathSpec(
            "207", "UPDATE of analyst identity, or DELETE of any analyst", (Mechanism.TRIGGER,)
        ),
        PathSpec(
            "208",
            "an explanation job created other than queued with no retries",
            (Mechanism.TRIGGER,),
        ),
        PathSpec(
            "209",
            "any procedure on a run-scoped job without the current capability",
            (Mechanism.PROCEDURE,),
        ),
        # --- Wave 4 MR-C (WAVE-04-ACCEPTANCE §9; 210-212 added by revision 2.12) ---
        PathSpec("84", "pin a derivation that is not complete", (Mechanism.CONSTRAINT,)),
        PathSpec(
            "85",
            "mark a run completed while a case is unsettled",
            (Mechanism.PROCEDURE,),
            race=True,
        ),
        PathSpec(
            "86", "UPDATE/DELETE cases of a frozen dataset, or INSERT into one", (Mechanism.LOCK,)
        ),
        PathSpec("87", "frozen -> draft, or any change to a frozen dataset", (Mechanism.TRIGGER,)),
        PathSpec(
            "91",
            "INSERT/UPDATE/DELETE leases other than appending or superseding",
            (Mechanism.TRIGGER,),
        ),
        PathSpec("97", "pin a complete derivation of an unsealed session", (Mechanism.CONSTRAINT,)),
        PathSpec("98", "a second current lease for one run", (Mechanism.CONSTRAINT,)),
        PathSpec("99", "supersede an already superseded lease", (Mechanism.TRIGGER,)),
        PathSpec(
            "100", "a backtest result under a non-current epoch", (Mechanism.LOCK,), race=True
        ),
        PathSpec("101", "a zero or absent denominator with a value", (Mechanism.CONSTRAINT,)),
        PathSpec(
            "102",
            "a case cutoff after the run's, or a snapshot at another cutoff",
            (Mechanism.CONSTRAINT,),
        ),
        PathSpec("112", "a case citing a job of another run", (Mechanism.CONSTRAINT,)),
        PathSpec(
            "113", "a case whose snapshot is not the job's bound snapshot", (Mechanism.CONSTRAINT,)
        ),
        PathSpec("114", "a second case bound to one job within a run", (Mechanism.CONSTRAINT,)),
        PathSpec("115", "a case result for a never-bound identity", (Mechanism.CONSTRAINT,)),
        PathSpec(
            "116", "a case input or result under a non-current epoch", (Mechanism.LOCK,), race=True
        ),
        PathSpec(
            "117",
            "a run-scoped job created under a non-current epoch",
            (Mechanism.LOCK,),
            race=True,
        ),
        PathSpec("118", "a job whose run cutoff disagrees with its run's", (Mechanism.CONSTRAINT,)),
        PathSpec(
            "119",
            "running or a terminal state without a final manifest",
            (Mechanism.TRIGGER,),
            race=True,
        ),
        PathSpec("120", "a run transition outside the lifecycle", (Mechanism.TRIGGER,)),
        PathSpec("121", "UPDATE/DELETE a terminal run", (Mechanism.TRIGGER,)),
        PathSpec("122", "DELETE a run that is not disposable", (Mechanism.TRIGGER,)),
        PathSpec("123", "rewrite, unfinalize or delete a final manifest", (Mechanism.TRIGGER,)),
        PathSpec(
            "131",
            "attempt initiation on a run-scoped job under a lost lease",
            (Mechanism.TRIGGER,),
            race=True,
        ),
        PathSpec(
            "132",
            "reservation creation on a run-scoped job under a lost lease",
            (Mechanism.TRIGGER,),
            race=True,
        ),
        PathSpec(
            "133",
            "an attempt result or settlement under a lost lease",
            (Mechanism.TRIGGER,),
            race=True,
        ),
        PathSpec(
            "134", "a run-scoped job transition under a lost lease", (Mechanism.TRIGGER,), race=True
        ),
        PathSpec(
            "135",
            "a fenced write by a worker that is not the current capability holder",
            (Mechanism.PROCEDURE,),
            race=True,
        ),
        PathSpec(
            "136",
            "INSERT/UPDATE/DELETE membership of a final manifest",
            (Mechanism.LOCK,),
            race=True,
        ),
        PathSpec("137", "moving membership out of a final manifest", (Mechanism.TRIGGER,)),
        PathSpec(
            "144",
            "reading run_leases.capability_sha256 as an application role",
            (Mechanism.PRIVILEGE,),
        ),
        PathSpec(
            "145",
            "a direct write to a fenced table as the application role",
            (Mechanism.PRIVILEGE,),
        ),
        PathSpec(
            "146", "executing acquire_run_lease as the application role", (Mechanism.PRIVILEGE,)
        ),
        PathSpec(
            "147",
            "a fenced procedure with a guessed or absent capability",
            (Mechanism.PROCEDURE,),
            race=True,
        ),
        PathSpec(
            "148",
            "a fenced procedure with a superseded epoch's capability",
            (Mechanism.PROCEDURE,),
            race=True,
        ),
        PathSpec(
            "149", "UPDATE of explanation_jobs as the application role", (Mechanism.PRIVILEGE,)
        ),
        PathSpec(
            "156",
            "acquiring a lease on a run that is not running",
            (Mechanism.PROCEDURE,),
            race=True,
        ),
        PathSpec("157", "acquire_run_lease as edgewise_app", (Mechanism.PRIVILEGE,)),
        PathSpec(
            "158",
            "CREATE in the application schema as either application role",
            (Mechanism.PRIVILEGE,),
        ),
        PathSpec(
            "159",
            "a direct write to ledgers, jobs or fenced tables as edgewise_worker",
            (Mechanism.PRIVILEGE,),
        ),
        PathSpec(
            "193",
            "sweep_orphans() while a session, job, attempt, reservation or run lease could write",
            (Mechanism.PROCEDURE,),
            race=True,
        ),
        PathSpec(
            "194",
            "sweep_orphans() deleting a blob referenced from any registered column",
            (Mechanism.PROCEDURE,),
        ),
        PathSpec(
            "195", "sweep_orphans() deleting a blob younger than min_age", (Mechanism.PROCEDURE,)
        ),
        PathSpec(
            "196",
            "a payload-reference column not registered in the sweep/restore inventory",
            (Mechanism.META_TEST,),
        ),
        PathSpec(
            "197",
            "a registered payload-reference column that no longer exists",
            (Mechanism.META_TEST,),
        ),
        PathSpec("198", "sweep_orphans() run as the application role", (Mechanism.PRIVILEGE,)),
        PathSpec(
            "199",
            "a terminal transition while the run holds a current lease",
            (Mechanism.TRIGGER,),
            race=True,
        ),
        PathSpec(
            "200",
            "terminalize_run with a guessed, absent or superseded capability",
            (Mechanism.PROCEDURE,),
            race=True,
        ),
        PathSpec(
            "201",
            "terminalize_run to completed with an unsettled case or no final manifest",
            (Mechanism.PROCEDURE,),
        ),
        PathSpec("202", "terminalize_run on a run that is not running", (Mechanism.PROCEDURE,)),
        PathSpec(
            "203", "any run-worker write after terminalization", (Mechanism.TRIGGER,), race=True
        ),
        PathSpec(
            "204",
            "an unsettled case in another run refusing completion (regression)",
            (Mechanism.PROCEDURE,),
        ),
        PathSpec(
            "205",
            "a function locking run_leases before backtest_runs",
            (Mechanism.PROCEDURE,),
            race=True,
        ),
        PathSpec("210", "an eval case whose key is not its discrepancy", (Mechanism.CONSTRAINT,)),
        PathSpec("211", "a run for a dataset that is not frozen", (Mechanism.CONSTRAINT,)),
        PathSpec(
            "212",
            "freezing with a stale case count, or freezing twice",
            (Mechanism.PROCEDURE,),
            race=True,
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
    },
    # Wave 3: the third mechanism class. Closing requires the close fields (§3.5 CHECKs).
    ("episodes", "state"): {
        "open": StateRule(frozenset()),
        "closed": StateRule(
            frozenset({"open"}), terminal=True, entry_predicate="closed_requires_close_fields"
        ),
    },
    # Wave 4 MR-A (record §4.1a): the matrix in explanation_job_transitions, made machine-readable.
    ("explanation_jobs", "state"): {
        "queued": StateRule(frozenset({"running"})),  # created queued; the retry returns here
        "running": StateRule(frozenset({"queued"})),
        "done": StateRule(
            frozenset({"running"}), terminal=True, entry_predicate="done_requires_ok_result"
        ),
        "failed": StateRule(frozenset({"running"}), terminal=True),
        "deferred": StateRule(frozenset({"queued", "running"}), terminal=True),
    },
    # Wave 4 MR-C (record §18.3, run_lifecycle): runs enter queued with their manifest; running and
    # every terminal state but aborted need a final manifest; only a queued run may be aborted.
    ("backtest_runs", "state"): {
        "queued": StateRule(frozenset()),
        "running": StateRule(
            frozenset({"queued"}), entry_predicate="running_requires_a_final_manifest"
        ),
        "completed": StateRule(frozenset({"running"}), terminal=True),
        "partial": StateRule(frozenset({"running"}), terminal=True),
        "failed": StateRule(frozenset({"running"}), terminal=True),
        "aborted": StateRule(frozenset({"queued"}), terminal=True),
    },
    # Wave 4 MR-C (record §18.2, eval_dataset_lifecycle): draft -> frozen, one-way, with its digest.
    ("eval_datasets", "state"): {
        "draft": StateRule(frozenset()),
        "frozen": StateRule(
            frozenset({"draft"}), terminal=True, entry_predicate="frozen_requires_its_digest"
        ),
    },
}
