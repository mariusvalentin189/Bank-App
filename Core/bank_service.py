"""Banking operations: users, accounts, transfers, term deposits, history.

Every method checks its inputs, keeps money safe with a single database
transaction, and raises a BankError subclass with a message for the user.
"""

import calendar
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

from . import validators
from .errors import (
    AuthenticationError,
    InsufficientFundsError,
    NotFoundError,
    ValidationError,
)
from .models import (
    ACCOUNT_LABELS,
    ACCOUNT_TYPES,
    Account,
    TermDeposit,
    Transaction,
    User,
)
from .money import cents, parse_amount
from .products import product_for
from .security import generate_account_number, hash_password, verify_password

MAX_ACCOUNTS_PER_USER = 6
MAX_ACTIVE_DEPOSITS_PER_USER = 10
MAX_TRANSACTION_ROWS = 500
LOGIN_FAILED_MESSAGE = "Email or password is incorrect."


class BankService:
    def __init__(self, database):
        self._db = database

    # ------------------------------------------------------------------ users

    def register_user(
        self,
        first_name: str,
        last_name: str,
        cnp: str,
        phone: str,
        email: str,
        password: str,
        confirm_password: str,
    ) -> User:
        first = validators.validate_name(first_name, "First name")
        last = validators.validate_name(last_name, "Last name")
        cnp = validators.validate_cnp(cnp)
        phone = validators.validate_phone(phone)
        email = validators.validate_email(email)
        password = validators.validate_password(password, confirm_password)
        password_hash = hash_password(password)
        now = _now()

        with self._db.transaction() as conn:
            if conn.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
                raise ValidationError("An account with this email already exists.")
            if conn.execute("SELECT 1 FROM users WHERE cnp = ?", (cnp,)).fetchone():
                raise ValidationError("An account with this CNP already exists.")
            cursor = conn.execute(
                """INSERT INTO users
                   (first_name, last_name, cnp, phone, email, password_hash, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (first, last, cnp, phone, email, password_hash, now),
            )
            user_id = cursor.lastrowid
            self._create_account(conn, user_id, "Current", now)
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return _user_from_row(row)

    def authenticate(self, email: str, password: str) -> User:
        email = (email or "").strip().lower()
        password = password or ""
        if not email or not password:
            raise ValidationError("Enter your email and password.")
        with self._db.transaction() as conn:
            row = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if row is None or not verify_password(password, row["password_hash"]):
            raise AuthenticationError(LOGIN_FAILED_MESSAGE)
        return _user_from_row(row)

    def get_user(self, user_id: int) -> User:
        with self._db.transaction() as conn:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None:
            raise NotFoundError("User not found.")
        return _user_from_row(row)

    def change_password(
        self, user_id: int, current_password: str, new_password: str, confirm_password: str
    ) -> None:
        new_password = validators.validate_password(new_password, confirm_password)
        with self._db.transaction() as conn:
            row = conn.execute("SELECT password_hash FROM users WHERE id = ?", (user_id,)).fetchone()
            if row is None:
                raise NotFoundError("User not found.")
            if not verify_password(current_password or "", row["password_hash"]):
                raise ValidationError("Your current password is not correct.")
            if verify_password(new_password, row["password_hash"]):
                raise ValidationError("Choose a new password that is different from the current one.")
            conn.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (hash_password(new_password), user_id),
            )

    # --------------------------------------------------------------- accounts

    def get_accounts(self, user_id: int) -> list[Account]:
        with self._db.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM accounts WHERE user_id = ? ORDER BY id", (user_id,)
            ).fetchall()
        return [_account_from_row(row) for row in rows]

    def get_account(self, user_id: int, account_id: int) -> Account:
        with self._db.transaction() as conn:
            return self._require_account(conn, user_id, account_id)

    def open_account(self, user_id: int, account_type: str) -> Account:
        if account_type not in ACCOUNT_TYPES:
            raise ValidationError("Choose a valid account type.")
        now = _now()
        with self._db.transaction() as conn:
            count = conn.execute(
                "SELECT COUNT(*) FROM accounts WHERE user_id = ?", (user_id,)
            ).fetchone()[0]
            if count >= MAX_ACCOUNTS_PER_USER:
                raise ValidationError(f"You can have at most {MAX_ACCOUNTS_PER_USER} accounts.")
            account_id = self._create_account(conn, user_id, account_type, now)
            row = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
        return _account_from_row(row)

    def deposit(self, user_id: int, account_id: int, amount_input, note: str = "") -> Account:
        amount_cents = cents(parse_amount(amount_input))
        note = validators.validate_note(note)
        description = "Cash deposit" + (f" - {note}" if note else "")
        now = _now()

        with self._db.transaction() as conn:
            account = self._require_account(conn, user_id, account_id)
            new_balance = account.balance_cents + amount_cents
            self._update_balance(conn, account.id, new_balance)
            self._record_transaction(conn, account.id, "deposit", amount_cents, description, new_balance, now)
            row = conn.execute("SELECT * FROM accounts WHERE id = ?", (account.id,)).fetchone()
        return _account_from_row(row)

    def withdraw(self, user_id: int, account_id: int, amount_input, note: str = "") -> Account:
        amount_cents = cents(parse_amount(amount_input))
        note = validators.validate_note(note)
        description = "Cash withdrawal" + (f" - {note}" if note else "")
        now = _now()

        with self._db.transaction() as conn:
            account = self._require_account(conn, user_id, account_id)
            if amount_cents > account.balance_cents:
                raise InsufficientFundsError(
                    f"Not enough money. The available balance is {account.formatted_balance}."
                )
            new_balance = account.balance_cents - amount_cents
            self._update_balance(conn, account.id, new_balance)
            self._record_transaction(conn, account.id, "withdrawal", -amount_cents, description, new_balance, now)
            row = conn.execute("SELECT * FROM accounts WHERE id = ?", (account.id,)).fetchone()
        return _account_from_row(row)

    def transfer(
        self, user_id: int, from_account_id: int, to_account_input: str, amount_input, note: str = ""
    ) -> Account:
        target_number = validators.validate_account_number(to_account_input)
        amount_cents = cents(parse_amount(amount_input))
        note = validators.validate_note(note)
        now = _now()

        with self._db.transaction() as conn:
            source = self._require_account(conn, user_id, from_account_id)
            target_row = conn.execute(
                "SELECT * FROM accounts WHERE account_number = ?", (target_number,)
            ).fetchone()
            if target_row is None:
                raise NotFoundError("No account was found with that account number.")
            target = _account_from_row(target_row)
            if target.id == source.id:
                raise ValidationError("Choose a different account to send money to.")
            if amount_cents > source.balance_cents:
                raise InsufficientFundsError(
                    f"Not enough money. The available balance is {source.formatted_balance}."
                )

            if target.user_id == user_id:
                recipient = f"your {ACCOUNT_LABELS[target.account_type]} (...{target.last4})"
                sender = f"your {ACCOUNT_LABELS[source.account_type]} (...{source.last4})"
            else:
                recipient = self._user_name(conn, target.user_id)
                sender = self._user_name(conn, user_id)

            source_balance = source.balance_cents - amount_cents
            target_balance = target.balance_cents + amount_cents
            self._update_balance(conn, source.id, source_balance)
            self._update_balance(conn, target.id, target_balance)
            self._record_transaction(
                conn, source.id, "transfer_out", -amount_cents,
                f"Transfer to {recipient}" + (f" - {note}" if note else ""),
                source_balance, now,
            )
            self._record_transaction(
                conn, target.id, "transfer_in", amount_cents,
                f"Transfer from {sender}" + (f" - {note}" if note else ""),
                target_balance, now,
            )
            row = conn.execute("SELECT * FROM accounts WHERE id = ?", (source.id,)).fetchone()
        return _account_from_row(row)

    # ------------------------------------------------------------- history

    def list_transactions(
        self, user_id: int, account_id: int | None = None, limit: int = 100
    ) -> list[Transaction]:
        limit = max(1, min(int(limit), MAX_TRANSACTION_ROWS))
        with self._db.transaction() as conn:
            if account_id is not None:
                self._require_account(conn, user_id, account_id)
                rows = conn.execute(
                    """SELECT t.*, a.account_number, a.account_type
                       FROM transactions t JOIN accounts a ON a.id = t.account_id
                       WHERE t.account_id = ?
                       ORDER BY t.id DESC LIMIT ?""",
                    (account_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """SELECT t.*, a.account_number, a.account_type
                       FROM transactions t JOIN accounts a ON a.id = t.account_id
                       WHERE a.user_id = ?
                       ORDER BY t.id DESC LIMIT ?""",
                    (user_id, limit),
                ).fetchall()
        return [_transaction_from_row(row) for row in rows]

    # ------------------------------------------------------- term deposits

    def create_term_deposit(
        self, user_id: int, account_id: int, amount_input, term_months, today: date | None = None
    ) -> TermDeposit:
        product = product_for(term_months)
        amount_cents = cents(parse_amount(amount_input, minimum=product.min_amount))
        start = today or date.today()
        maturity = add_months(start, product.months)
        now = _now()

        with self._db.transaction() as conn:
            account = self._require_account(conn, user_id, account_id)
            active = conn.execute(
                "SELECT COUNT(*) FROM term_deposits WHERE user_id = ? AND status = 'active'",
                (user_id,),
            ).fetchone()[0]
            if active >= MAX_ACTIVE_DEPOSITS_PER_USER:
                raise ValidationError(
                    f"You can have at most {MAX_ACTIVE_DEPOSITS_PER_USER} active term deposits."
                )
            if amount_cents > account.balance_cents:
                raise InsufficientFundsError(
                    f"Not enough money. The available balance is {account.formatted_balance}."
                )

            new_balance = account.balance_cents - amount_cents
            self._update_balance(conn, account.id, new_balance)
            self._record_transaction(
                conn, account.id, "deposit_open", -amount_cents,
                f"Term deposit opened: {product.months} months at {product.formatted_rate}",
                new_balance, now,
            )
            cursor = conn.execute(
                """INSERT INTO term_deposits
                   (user_id, account_id, principal_cents, term_months, annual_rate,
                    start_date, maturity_date, status, payout_cents, settled_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 'active', NULL, NULL)""",
                (
                    user_id, account.id, amount_cents, product.months,
                    format(product.annual_rate, "f"), start.isoformat(), maturity.isoformat(),
                ),
            )
            row = self._deposit_row(conn, cursor.lastrowid)
        return _deposit_from_row(row)

    def list_term_deposits(self, user_id: int) -> list[TermDeposit]:
        with self._db.transaction() as conn:
            rows = conn.execute(
                """SELECT d.*, a.account_number
                   FROM term_deposits d JOIN accounts a ON a.id = d.account_id
                   WHERE d.user_id = ?
                   ORDER BY CASE WHEN d.status = 'active' THEN 0 ELSE 1 END,
                            d.maturity_date ASC, d.id DESC""",
                (user_id,),
            ).fetchall()
        return [_deposit_from_row(row) for row in rows]

    def settle_term_deposits(self, user_id: int, today: date | None = None) -> list[TermDeposit]:
        """Pay out every active deposit whose maturity date has been reached."""
        today_iso = (today or date.today()).isoformat()
        now = _now()
        settled: list[TermDeposit] = []

        with self._db.transaction() as conn:
            rows = conn.execute(
                """SELECT d.*, a.account_number
                   FROM term_deposits d JOIN accounts a ON a.id = d.account_id
                   WHERE d.user_id = ? AND d.status = 'active' AND d.maturity_date <= ?
                   ORDER BY d.id""",
                (user_id, today_iso),
            ).fetchall()
            for row in rows:
                deposit = _deposit_from_row(row)
                payout = deposit.expected_payout_cents
                account = self._require_account(conn, user_id, deposit.account_id)
                new_balance = account.balance_cents + payout
                self._update_balance(conn, account.id, new_balance)
                self._record_transaction(
                    conn, account.id, "deposit_payout", payout,
                    f"Term deposit paid out: {deposit.term_months} months at {deposit.rate:.2f}%",
                    new_balance, now,
                )
                conn.execute(
                    "UPDATE term_deposits SET status = 'matured', payout_cents = ?, settled_at = ? WHERE id = ?",
                    (payout, now, deposit.id),
                )
                settled.append(
                    replace(deposit, status="matured", payout_cents=payout, settled_at=now)
                )
        return settled

    def close_term_deposit_early(
        self, user_id: int, deposit_id: int, today: date | None = None
    ) -> TermDeposit:
        """Close an active deposit before maturity: the principal is returned, without interest."""
        today_iso = (today or date.today()).isoformat()
        now = _now()

        with self._db.transaction() as conn:
            row = conn.execute(
                """SELECT d.*, a.account_number
                   FROM term_deposits d JOIN accounts a ON a.id = d.account_id
                   WHERE d.id = ? AND d.user_id = ?""",
                (deposit_id, user_id),
            ).fetchone()
            if row is None:
                raise NotFoundError("Term deposit not found.")
            deposit = _deposit_from_row(row)
            if deposit.status != "active":
                raise ValidationError("This term deposit is already closed.")
            if deposit.maturity_date <= today_iso:
                raise ValidationError("This term deposit has matured. Refresh to get the payout.")

            account = self._require_account(conn, user_id, deposit.account_id)
            new_balance = account.balance_cents + deposit.principal_cents
            self._update_balance(conn, account.id, new_balance)
            self._record_transaction(
                conn, account.id, "deposit_refund", deposit.principal_cents,
                f"Term deposit closed early: {deposit.term_months} months (no interest)",
                new_balance, now,
            )
            conn.execute(
                "UPDATE term_deposits SET status = 'closed_early', payout_cents = ?, settled_at = ? WHERE id = ?",
                (deposit.principal_cents, now, deposit.id),
            )
        return replace(deposit, status="closed_early", payout_cents=deposit.principal_cents, settled_at=now)

    # -------------------------------------------------------------- internal

    def _create_account(self, conn, user_id: int, account_type: str, now: str) -> int:
        existing = {
            row["account_number"]
            for row in conn.execute("SELECT account_number FROM accounts").fetchall()
        }
        number = generate_account_number(existing)
        cursor = conn.execute(
            """INSERT INTO accounts (user_id, account_number, account_type, balance_cents, created_at)
               VALUES (?, ?, ?, 0, ?)""",
            (user_id, number, account_type, now),
        )
        return cursor.lastrowid

    def _require_account(self, conn, user_id: int, account_id: int) -> Account:
        row = conn.execute(
            "SELECT * FROM accounts WHERE id = ? AND user_id = ?", (account_id, user_id)
        ).fetchone()
        if row is None:
            raise NotFoundError("Account not found.")
        return _account_from_row(row)

    def _deposit_row(self, conn, deposit_id: int):
        return conn.execute(
            """SELECT d.*, a.account_number
               FROM term_deposits d JOIN accounts a ON a.id = d.account_id
               WHERE d.id = ?""",
            (deposit_id,),
        ).fetchone()

    def _update_balance(self, conn, account_id: int, balance_cents: int) -> None:
        conn.execute(
            "UPDATE accounts SET balance_cents = ? WHERE id = ?", (balance_cents, account_id)
        )

    def _record_transaction(
        self,
        conn,
        account_id: int,
        kind: str,
        amount_cents: int,
        description: str,
        balance_after_cents: int,
        created_at: str,
    ) -> None:
        conn.execute(
            """INSERT INTO transactions
               (account_id, kind, amount_cents, description, balance_after_cents, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (account_id, kind, amount_cents, description, balance_after_cents, created_at),
        )

    def _user_name(self, conn, user_id: int) -> str:
        row = conn.execute(
            "SELECT first_name, last_name FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if row is None:
            raise NotFoundError("User not found.")
        return f"{row['first_name']} {row['last_name']}"


# ------------------------------------------------------------------ helpers

def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def add_months(start: date, months: int) -> date:
    month_index = start.month - 1 + months
    year = start.year + month_index // 12
    month = month_index % 12 + 1
    day = min(start.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def _user_from_row(row) -> User:
    return User(
        id=row["id"],
        first_name=row["first_name"],
        last_name=row["last_name"],
        cnp=row["cnp"],
        phone=row["phone"],
        email=row["email"],
        created_at=row["created_at"],
    )


def _account_from_row(row) -> Account:
    return Account(
        id=row["id"],
        user_id=row["user_id"],
        account_number=row["account_number"],
        account_type=row["account_type"],
        balance_cents=row["balance_cents"],
        created_at=row["created_at"],
    )


def _transaction_from_row(row) -> Transaction:
    return Transaction(
        id=row["id"],
        account_id=row["account_id"],
        kind=row["kind"],
        amount_cents=row["amount_cents"],
        description=row["description"],
        balance_after_cents=row["balance_after_cents"],
        created_at=row["created_at"],
        account_number=row["account_number"],
        account_type=row["account_type"],
    )


def _deposit_from_row(row) -> TermDeposit:
    return TermDeposit(
        id=row["id"],
        user_id=row["user_id"],
        account_id=row["account_id"],
        account_number=row["account_number"],
        principal_cents=row["principal_cents"],
        term_months=row["term_months"],
        annual_rate=row["annual_rate"],
        start_date=row["start_date"],
        maturity_date=row["maturity_date"],
        status=row["status"],
        payout_cents=row["payout_cents"],
        settled_at=row["settled_at"],
    )
