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
        self._migrate_schema()

    def _migrate_schema(self) -> None:
        """Add columns that existing databases may be missing."""
        existing = {
            row["name"]
            for row in self._conn.execute("PRAGMA table_info(accounts)").fetchall()
        }
        if "currency" not in existing:
            self._conn.execute(
                "ALTER TABLE accounts ADD COLUMN currency TEXT NOT NULL DEFAULT 'RON' CHECK (currency IN ('RON', 'EUR', 'USD'))"
            )
        if "last_interest_date" not in existing:
            self._conn.execute("ALTER TABLE accounts ADD COLUMN last_interest_date TEXT")
        self._conn.execute(
            """UPDATE accounts SET last_interest_date = substr(created_at, 1, 10)
               WHERE last_interest_date IS NULL"""
        )
        existing_users = {
            row["name"]
            for row in self._conn.execute("PRAGMA table_info(users)").fetchall()
        }
        for column, definition in (
            ("recovery_code", "TEXT"),
            ("recovery_code_created_at", "TEXT"),
            ("daily_spent_cents", "INTEGER NOT NULL DEFAULT 0 CHECK (daily_spent_cents >= 0)"),
            ("daily_spent_date", "TEXT"),
            ("daily_spend_limit_cents", "INTEGER NOT NULL DEFAULT 500000 CHECK (daily_spend_limit_cents >= 0)"),
        ):
            if column not in existing_users:
                self._conn.execute(
                    f"ALTER TABLE users ADD COLUMN {column} {definition}"
                )
        # Created after the migration so old databases without recovery_code work too.
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_users_recovery_code ON users(recovery_code)"
        )

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        """Read a small app setting, for example the chosen theme."""
        row = self._conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row is not None else default

    def set_setting(self, key: str, value: str) -> None:
        with self.transaction() as conn:
            conn.execute(
                """INSERT INTO settings (key, value) VALUES (?, ?)
                   ON CONFLICT(key) DO UPDATE SET value = excluded.value""",
                (key, value),
            )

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
