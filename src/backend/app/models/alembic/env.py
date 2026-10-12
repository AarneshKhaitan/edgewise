from alembic import context
from sqlalchemy import create_engine

from app.core.config import load_settings

target_metadata = None  # no application tables in Phase 1; G3a owns the first schema


def _url() -> str:
    url = load_settings().database_url
    if not url:
        raise RuntimeError("EDGEWISE_DATABASE_URL is not set")
    return url.replace("postgresql://", "postgresql+psycopg://", 1)


def run_migrations_online() -> None:
    engine = create_engine(_url())
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, target_metadata=target_metadata)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        # Alembic's Engine otherwise retains an idle pooled connection.  Tests clone a migrated
        # disposable database as a PostgreSQL template, which requires that template to have no
        # active sessions.
        engine.dispose()


run_migrations_online()
