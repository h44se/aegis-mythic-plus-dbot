import sqlite3
from contextlib import closing

import pytest

from aegis_mythic_plus_dbot.database import CURRENT_SCHEMA_VERSION
from aegis_mythic_plus_dbot.healthcheck import check_database


def test_healthcheck_accepts_current_application_schema() -> None:
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.execute("CREATE TABLE schema_version(version INTEGER NOT NULL)")
        connection.execute(
            "INSERT INTO schema_version VALUES (?)", (CURRENT_SCHEMA_VERSION,)
        )
        connection.commit()

        check_database(connection)


def test_healthcheck_rejects_unsupported_application_schema() -> None:
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.execute("CREATE TABLE schema_version(version INTEGER NOT NULL)")
        connection.execute(
            "INSERT INTO schema_version VALUES (?)", (CURRENT_SCHEMA_VERSION + 1,)
        )
        connection.commit()

        with pytest.raises(ValueError, match="newer than supported"):
            check_database(connection)
