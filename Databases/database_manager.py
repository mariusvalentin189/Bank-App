"""SQLite connection and transaction handling.

The database file lives at Databases/bank.db next to the project. Set the
environment variable BANK_APP_DB to use a different file (the tests use a
temporary database).
"""

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = PROJECT_ROOT / "Databases" / "bank.db"
SCHEMA_PATH = Path(__file__).resolve().parent / "users_database.sql"


class DatabaseManager:
    def __init__(self, db_path: str | Path | None = None):
        if db_path is not None:
            path = Path(db_path)
        elif os.environ.get("BANK_APP_DB"):
            path = Path(os.environ["BANK_APP_DB"])
        else:
            path = DEFAULT_DB_PATH

        self.db_path = path
        if str(path) != ":memory:":
            path.parent.mkdir(parents=True, exist_ok=True)

        self._conn = sqlite3.connect(str(path), isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))

    @contextmanager
    def transaction(self):
        """Yield the connection inside a transaction. Commits on success, rolls back on error."""
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            yield self._conn
        except BaseException:
            self._conn.execute("ROLLBACK")
            raise
        else:
            self._conn.execute("COMMIT")

    def close(self) -> None:
        self._conn.close()
