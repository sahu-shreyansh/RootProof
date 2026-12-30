"""Rootproof's own database. All of its SQL lives here, never in ``rootproof/core``.

The schema is the numbered SQL files in ``migrations/``. ``migrate`` applies the ones a database
doesn't have yet, each in its own transaction.
"""

from pathlib import Path

import psycopg
from psycopg import sql

MIGRATIONS = Path(__file__).parent / "migrations"
APP_ROLE = "rootproof_app"  # what Rootproof runs as; the migrations grant to it


class MigrationError(Exception):
    pass


def available(directory: Path = MIGRATIONS) -> list[tuple[int, Path]]:
    """The migrations in ``directory``, in order. They are numbered from 1 without gaps."""
    found = sorted((int(path.name.split("_")[0]), path) for path in directory.glob("*.sql"))
    if [version for version, _ in found] != list(range(1, len(found) + 1)):
        raise MigrationError("migrations must be numbered 0001, 0002 and so on")
    return found


def migrate(
    admin_url: str,
    app_password: str,
    directory: Path = MIGRATIONS,
    up_to: int | None = None,
) -> list[str]:
    """Bring the database up to date, and return the names of the migrations applied."""
    migrations = available(directory)
    applied = []
    with psycopg.connect(admin_url, autocommit=True) as conn:
        # One migration run at a time. The lock goes when the connection closes.
        conn.execute("SELECT pg_advisory_lock(hashtext('rootproof-migrate'))")
        _app_role(conn, app_password)
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations (version integer PRIMARY KEY,"
            " name text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now())"
        )
        done = {row[0] for row in conn.execute("SELECT version FROM schema_migrations")}
        if done - {version for version, _ in migrations}:
            raise MigrationError("the database is newer than this code")
        for version, path in migrations[:up_to]:
            if version in done:
                continue
            with conn.transaction():
                conn.execute(path.read_text(encoding="utf-8"))
                conn.execute(
                    "INSERT INTO schema_migrations (version, name) VALUES (%s, %s)",
                    (version, path.name),
                )
            applied.append(path.name)
    return applied


def _app_role(conn: psycopg.Connection, password: str) -> None:
    """Make the normal user, or give it the password it has now."""
    role = sql.Identifier(APP_ROLE)
    if not conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (APP_ROLE,)).fetchone():
        conn.execute(sql.SQL("CREATE ROLE {} LOGIN").format(role))
    conn.execute(sql.SQL("ALTER ROLE {} PASSWORD {}").format(role, sql.Literal(password)))
