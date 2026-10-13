"""The three evaluation writes the API serves, each one granted procedure (record §8.1, §18).

The API holds no write path of its own: `edgewise_app` has no INSERT, UPDATE or DELETE on any
evaluation table, so these calls are the whole of what a request can change. Each refusal the
database raises maps to a fixed message; the database's own text never reaches a response.

The fixture implementation answers every write as unavailable — fixtures are read-only by design.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Literal, Protocol

import psycopg

from app.evaluation.metrics import METHOD_VERSION

CASE_METHOD = "analyst-import-v1"  # import-first (UC12): cases arrive labelled, the API stores them

Kind = Literal["validation", "conflict", "not_found", "forbidden"]


@dataclass
class Refused(Exception):
    kind: Kind
    message: str


class StoreUnavailable(Exception):
    """The evaluation store could not be reached. Detail is for the log, never a response."""


class EvaluationCommands(Protocol):
    async def create_dataset(self, analyst: int, name: str, cases: list[dict]) -> str: ...

    async def freeze_dataset(self, dataset_id: str, expected_cases: int) -> None: ...

    async def create_backtest(self, analyst: int, dataset_id: str, note: str | None) -> str: ...


class FixtureEvaluationCommands:
    async def create_dataset(self, analyst: int, name: str, cases: list[dict]) -> str:
        raise StoreUnavailable("fixture mode serves no writes")

    async def freeze_dataset(self, dataset_id: str, expected_cases: int) -> None:
        raise StoreUnavailable("fixture mode serves no writes")

    async def create_backtest(self, analyst: int, dataset_id: str, note: str | None) -> str:
        raise StoreUnavailable("fixture mode serves no writes")


BIGINT_MAX = 9223372036854775807


def _id(value: str) -> int | None:
    return int(value) if value.isdigit() and 0 < int(value) <= BIGINT_MAX else None


def _message(exc: psycopg.Error) -> str:
    return exc.diag.message_primary or ""


class PostgresEvaluationCommands:
    def __init__(self, database_url: str):
        self._url = database_url.replace("postgresql+psycopg://", "postgresql://", 1)

    def _call(self, sql: str, params: tuple) -> object:
        try:
            with psycopg.connect(self._url, connect_timeout=2, autocommit=True) as conn:
                row = conn.execute(sql, params).fetchone()
        except (psycopg.OperationalError, psycopg.InterfaceError) as exc:
            raise StoreUnavailable(type(exc).__name__) from None
        return None if row is None else row[0]

    # --- datasets -------------------------------------------------------------------------------

    def _create_dataset(self, analyst: int, name: str, cases: list[dict]) -> str:
        if any(_id(c["discrepancy_id"]) is None for c in cases):
            raise Refused("validation", "A case names a discrepancy that does not exist.")
        if len({c["discrepancy_id"] for c in cases}) != len(cases):
            raise Refused("validation", "A discrepancy appears in more than one case.")
        try:
            return str(
                self._call(
                    "SELECT create_eval_dataset(%s, %s, %s, %s::jsonb)",
                    (name, analyst, CASE_METHOD, json.dumps(cases)),
                )
            )
        except psycopg.errors.ForeignKeyViolation:
            raise Refused("validation", "A case names a discrepancy that does not exist.") from None
        except psycopg.errors.UniqueViolation as exc:
            if exc.diag.constraint_name == "eval_cases_one_case_per_episode_revision":
                raise Refused(
                    "validation", "Two cases belong to the same episode revision."
                ) from None
            raise Refused("validation", "A dataset with this name already exists.") from None
        except psycopg.errors.CheckViolation:
            raise Refused("validation", "A case is missing a field IN-04 requires.") from None

    def _freeze_dataset(self, dataset_id: str, expected_cases: int) -> None:
        did = _id(dataset_id)
        if did is None:
            raise Refused("not_found", "No such resource.")
        try:
            self._call("SELECT freeze_eval_dataset(%s, %s)", (did, expected_cases))
        except psycopg.errors.NoDataFound:
            raise Refused("not_found", "No such resource.") from None
        except psycopg.errors.UniqueViolation:
            raise Refused("conflict", "The dataset is already frozen.") from None
        except psycopg.errors.CheckViolation:
            raise Refused(
                "validation", "The dataset's case count is not the count that was shown."
            ) from None

    # --- runs -----------------------------------------------------------------------------------

    def _create_backtest(self, analyst: int, dataset_id: str, note: str | None) -> str:
        did = _id(dataset_id)
        if did is None:
            raise Refused("validation", "The dataset does not exist.")
        # PROC-06 runs inside the procedure, before any row is written. The method references are
        # pinned from the cases' own discrepancies, so nothing resolves a "current" method later.
        pins = (
            "SELECT create_backtest_run(%s, %s, %s, "
            "coalesce((SELECT string_agg(DISTINCT d.detector_method, ',') FROM eval_cases c "
            "JOIN discrepancies d ON d.id = c.discrepancy_id WHERE c.dataset_id = %s), 'none'), "
            "coalesce((SELECT string_agg(DISTINCT d.threshold_ref, ',') FROM eval_cases c "
            "JOIN discrepancies d ON d.id = c.discrepancy_id WHERE c.dataset_id = %s), 'none'), %s)"
        )
        try:
            return str(self._call(pins, (analyst, did, note, did, did, METHOD_VERSION)))
        except psycopg.errors.NoDataFound:
            raise Refused("validation", "The dataset does not exist.") from None
        except psycopg.errors.CheckViolation as exc:
            text = _message(exc)
            if "not frozen" in text:
                raise Refused("validation", "The dataset is not frozen.") from None
            if "no cases" in text:
                raise Refused("validation", "The dataset has no cases.") from None
            raise Refused(
                "validation", "A case has no sealed session with a complete derivation."
            ) from None

    async def create_dataset(self, analyst: int, name: str, cases: list[dict]) -> str:
        return await asyncio.to_thread(self._create_dataset, analyst, name, cases)

    async def freeze_dataset(self, dataset_id: str, expected_cases: int) -> None:
        await asyncio.to_thread(self._freeze_dataset, dataset_id, expected_cases)

    async def create_backtest(self, analyst: int, dataset_id: str, note: str | None) -> str:
        return await asyncio.to_thread(self._create_backtest, analyst, dataset_id, note)
