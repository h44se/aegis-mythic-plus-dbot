"""Local container healthcheck for the bot process and SQLite database."""

import os
import sqlite3
from pathlib import Path

from aegis_mythic_plus_dbot.database import validate_schema_version


def check_database(connection: sqlite3.Connection) -> None:
    connection.execute("PRAGMA schema_version").fetchone()
    versions = [
        row[0] for row in connection.execute("SELECT version FROM schema_version")
    ]
    validate_schema_version(versions)
    connection.execute("BEGIN IMMEDIATE")
    connection.rollback()


def main() -> None:
    command = Path("/proc/1/cmdline").read_bytes().replace(b"\0", b" ")
    if b"aegis-bot" not in command:
        raise SystemExit("PID 1 is not the aegis-bot process")

    database_path = Path(os.environ["AEGIS_DATABASE_PATH"])
    if not database_path.is_file():
        raise SystemExit(f"database does not exist: {database_path}")

    database_uri = f"{database_path.resolve().as_uri()}?mode=rw"
    try:
        with sqlite3.connect(database_uri, uri=True, timeout=5) as connection:
            check_database(connection)
    except (sqlite3.Error, ValueError) as error:
        raise SystemExit(f"database check failed: {error}") from error


if __name__ == "__main__":
    main()
