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
}
TABLE_PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")


@dataclass(frozen=True)
class Guard:
    mechanism: Mechanism
    reason: str  # what enforces it, or why it is unrestricted
    paths: tuple[str, ...] = ()  # registry path ids whose tests evidence this disposition
