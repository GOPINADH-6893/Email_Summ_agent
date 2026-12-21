from __future__ import annotations

import psycopg

from app.core.config import get_settings
from app.db.session import init_db
from app.graphs.meeting_agent_graph import get_checkpointer


def bootstrap_postgres() -> None:
    settings = get_settings()
    if settings.database_url.startswith("postgresql"):
        target_db = settings.psycopg_conninfo.rsplit("/", 1)[1].split("?")[0]
        try:
            with psycopg.connect(settings.psycopg_conninfo, autocommit=True) as _:
                print(f"Connected to PostgreSQL database '{target_db}'.")
        except psycopg.OperationalError:
            # Local Windows Postgres: database may not exist yet -> create it via /postgres
            base_url = settings.psycopg_conninfo.rsplit("/", 1)[0] + "/postgres"
            with psycopg.connect(base_url, autocommit=True) as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (target_db,))
                    if cur.fetchone() is None:
                        cur.execute(f'CREATE DATABASE "{target_db}"')
                        print(f"Created database '{target_db}'.")

    init_db()
    print("SQLAlchemy application tables initialized.")

    with get_checkpointer() as cp:
        print(f"LangGraph checkpointer ready: {type(cp).__name__}")


if __name__ == "__main__":
    bootstrap_postgres()
