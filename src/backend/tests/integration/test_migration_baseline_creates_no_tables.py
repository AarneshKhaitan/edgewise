import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

pytestmark = [pytest.mark.requires_services, pytest.mark.req("DATA-01", level="foundation")]

ROOT = Path(__file__).resolve().parents[2]


def _cfg() -> Config:
    return Config(str(ROOT / "alembic.ini"))


def _tables() -> set[str]:
    url = os.environ["EDGEWISE_DATABASE_URL"].replace("postgresql://", "postgresql+psycopg://", 1)
    engine = create_engine(url)
    try:
        return set(inspect(engine).get_table_names(schema="public"))
    finally:
        engine.dispose()


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    monkeypatch.chdir(ROOT)
    command.downgrade(_cfg(), "base")


def test_round_trip_twice():
    for _ in range(2):
        command.upgrade(_cfg(), "0001_baseline")
        command.downgrade(_cfg(), "base")


def test_baseline_creates_only_alembic_version():
    # Pinned to 0001_baseline, not head: stays true after G3a adds real tables.
    command.upgrade(_cfg(), "0001_baseline")
    assert _tables() == {"alembic_version"}
