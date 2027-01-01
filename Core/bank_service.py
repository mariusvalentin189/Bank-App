"""Banking operations: users, accounts, transfers, term deposits, history.

Every method checks its inputs, keeps money safe with a single database
transaction, and raises a BankError subclass with a message for the user.

Implements: daily spending limits, scheduled transfers that reserve the
money, password reset with a recovery code, account interest, live exchange
rates, CSV export and import, and monthly summaries.
"""

import calendar
import csv
import io
import secrets
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

from . import validators
from .exchange_rates import fetch_live_rates, pair_rate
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
    CURRENCIES,
    DEFAULT_CURRENCY,
    DEFAULT_DAILY_LIMIT_CENTS,
    MonthlySummaryRow,
    TermDeposit,
    Transaction,
    User,
    deposit_interest_cents,
)
from .money import cents, format_money, from_cents, parse_amount
from .products import product_for
from .security import generate_account_number, hash_password, hash_recovery_code, verify_password

MAX_ACCOUNTS_PER_USER = 6
MAX_ACTIVE_DEPOSITS_PER_USER = 10
MAX_TRANSACTION_ROWS = 500
LOGIN_FAILED_MESSAGE = "Email or password is incorrect."
INVALID_RECOVERY_CODE_MESSAGE = "Invalid or expired recovery code. Request a new one."
RECOVERY_CODE_LENGTH = 16
RECOVERY_CODE_TTL_HOURS = 24
MAX_IMPORT_ROWS = 1000
IMPORT_DESCRIPTION_MAX_LENGTH = 120


class BankService:
    def __init__(self, database, rate_fetcher=None):
        self._db = database
        # Callable that returns ({currency: units per 1 RON}, rate date text).
        self._rate_fetcher = rate_fetcher or fetch_live_rates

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
            self._create_account(conn, user_id, "Current", DEFAULT_CURRENCY, now)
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
                """UPDATE users
                   SET password_hash = ?, recovery_code = NULL, recovery_code_created_at = NULL
                   WHERE id = ?""",
                (hash_password(new_password), user_id),
            )

    # ------------------------------------------------------- password reset

    def generate_recovery_code(self, email: str) -> str | None:
        """Create a one-time recovery code that is valid for 24 hours.

        Returns the code, or None when no account has this email (so callers
        cannot use this call to find out which emails exist). Only a SHA-256
        hash of the code is stored in the database.
        """
        email = (email or "").strip().lower()
        with self._db.transaction() as conn:
            row = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
            if row is None:
                return None
            code = secrets.token_urlsafe(RECOVERY_CODE_LENGTH)
            conn.execute(
                "UPDATE users SET recovery_code = ?, recovery_code_created_at = ? WHERE id = ?",
                (hash_recovery_code(code), _now(), row["id"]),
            )
        return code

    def reset_password_with_recovery_code(
        self, recovery_code: str, new_password: str, confirm_password: str | None = None
    ) -> None:
        """Reset a password with a recovery code (no current password needed)."""
        code = (recovery_code or "").strip()
        if not code:
            raise ValidationError("Enter the recovery code.")
        new_password = validators.validate_password(new_password, confirm_password)
        now = datetime.now()
        with self._db.transaction() as conn:
            row = conn.execute(
                "SELECT id, recovery_code_created_at FROM users WHERE recovery_code = ?",
                (hash_recovery_code(code),),
            ).fetchone()
            if row is None:
                raise ValidationError(INVALID_RECOVERY_CODE_MESSAGE)
            try:
                created = datetime.fromisoformat(row["recovery_code_created_at"])
            except (TypeError, ValueError):
                raise ValidationError(INVALID_RECOVERY_CODE_MESSAGE) from None
            age = (now - created).total_seconds()
            if age < 0 or age > RECOVERY_CODE_TTL_HOURS * 3600:
                raise ValidationError(INVALID_RECOVERY_CODE_MESSAGE)
            conn.execute(
                """UPDATE users
                   SET password_hash = ?, recovery_code = NULL, recovery_code_created_at = NULL
                   WHERE id = ?""",
                (hash_password(new_password), row["id"]),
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

    def open_account(self, user_id: int, account_type: str, currency: str = DEFAULT_CURRENCY) -> Account:
        if account_type not in ACCOUNT_TYPES:
            raise ValidationError("Choose a valid account type.")
        if currency not in CURRENCIES:
            raise ValidationError("Choose a valid currency.")
        now = _now()
        with self._db.transaction() as conn:
            if conn.execute("SELECT 1 FROM users WHERE id = ?", (user_id,)).fetchone() is None:
                raise NotFoundError("User not found.")
            count = conn.execute(
                "SELECT COUNT(*) FROM accounts WHERE user_id = ?", (user_id,)
            ).fetchone()[0]
            if count >= MAX_ACCOUNTS_PER_USER:
                raise ValidationError(f"You can have at most {MAX_ACCOUNTS_PER_USER} accounts.")
            account_id = self._create_account(conn, user_id, account_type, currency, now)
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
            self._check_and_record_daily_spend(
                conn, user_id, amount_cents, "Withdrawal", account.currency
            )
            if amount_cents > account.balance_cents:
                raise InsufficientFundsError(
                    f"Not enough money. The available balance is {account.formatted_balance}."
                )
            new_balance = account.balance_cents - amount_cents
            self._update_balance(conn, account.id, new_balance)
            self._record_transaction(conn, account.id, "withdrawal", -amount_cents, description, new_balance, now)
            row = conn.execute("SELECT * FROM accounts WHERE id = ?", (account.id,)).fetchone()
        return _account_from_row(row)

    # ------------------------------------------------------ exchange rates

    def find_account(self, account_number_input: str) -> Account | None:
        """Look up an account by number for display, or return None."""
        try:
            number = validators.validate_account_number(account_number_input)
        except ValidationError:
            return None
        with self._db.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM accounts WHERE account_number = ?", (number,)
            ).fetchone()
        return _account_from_row(row) if row is not None else None

    def get_exchange_rate(self, from_currency: str, to_currency: str) -> Decimal:
        """Return the exchange rate from one currency to another."""
        with self._db.transaction() as conn:
            return self._rate(conn, from_currency, to_currency)

    def convert_amount(self, amount_cents: int, from_currency: str, to_currency: str) -> int:
        """Convert an amount in cents from one currency to another."""
        with self._db.transaction() as conn:
            return self._convert_cents(conn, amount_cents, from_currency, to_currency)

    def refresh_exchange_rates(self) -> str:
        """Fetch live exchange rates and save them. Returns the rate date text.

        Raises ValidationError when the live service cannot be used; the saved
        rates stay in place.
        """
        try:
            per_ron, rate_date = self._rate_fetcher()
        except ValidationError:
            raise
        except Exception as error:  # network errors, timeouts, bad JSON
            raise ValidationError(
                f"Could not fetch live exchange rates ({error}). The saved rates are still in use."
            ) from None

        values = {}
        for currency in CURRENCIES:
            try:
                value = Decimal(str(per_ron[currency]))
            except (KeyError, TypeError, ArithmeticError):
                raise ValidationError(
                    "The exchange rate service did not return every currency."
                ) from None
            if not value.is_finite() or value <= 0:
                raise ValidationError("The exchange rate service returned a bad rate.")
            values[currency] = value

        now = _now()
        # Store the rate date from the service, so the "updated on" label shows
        # the date of the rates, not the time of the request.
        updated_at = _rate_timestamp(rate_date) or now
        with self._db.transaction() as conn:
            for from_currency in CURRENCIES:
                for to_currency in CURRENCIES:
                    if from_currency == to_currency:
                        continue
                    rate = pair_rate(values, from_currency, to_currency)
                    conn.execute(
                        """INSERT INTO exchange_rates (from_currency, to_currency, rate, updated_at)
                           VALUES (?, ?, ?, ?)
                           ON CONFLICT(from_currency, to_currency)
                           DO UPDATE SET rate = excluded.rate, updated_at = excluded.updated_at""",
                        (from_currency, to_currency, format(rate, "f"), updated_at),
                    )
        return rate_date or now[:10]

    def get_rates_updated_at(self) -> str | None:
        """Return when the saved exchange rates were last updated, or None."""
        with self._db.transaction() as conn:
            row = conn.execute(
                "SELECT MAX(updated_at) AS updated_at FROM exchange_rates"
            ).fetchone()
        return row["updated_at"] if row is not None else None

    def _rate(self, conn, from_currency: str, to_currency: str) -> Decimal:
        """Exchange rate inside an open transaction."""
        if from_currency == to_currency:
            return Decimal("1")
        row = conn.execute(
            """SELECT rate FROM exchange_rates
               WHERE from_currency = ? AND to_currency = ?""",
            (from_currency, to_currency),
        ).fetchone()
        if row is None:
            raise ValidationError(f"No exchange rate for {from_currency} to {to_currency}.")
        return Decimal(row["rate"])

    def _convert_cents(self, conn, amount_cents: int, from_currency: str, to_currency: str) -> int:
        """Convert cents inside an open transaction."""
        if from_currency == to_currency:
            return amount_cents
        return cents(from_cents(amount_cents) * self._rate(conn, from_currency, to_currency))

    def transfer(
        self, user_id: int, from_account_id: int, to_account_input: str, amount_input, note: str = ""
    ) -> Account:
        target_number = validators.validate_account_number(to_account_input)
        amount_cents = cents(parse_amount(amount_input))
        note = validators.validate_note(note)
        now = _now()

        with self._db.transaction() as conn:
            source = self._require_account(conn, user_id, from_account_id)
            self._check_and_record_daily_spend(
                conn, user_id, amount_cents, "Transfer", source.currency
            )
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

            # Cross-currency transfer: convert the amount to the target currency.
            converted_amount_cents = self._convert_cents(
                conn, amount_cents, source.currency, target.currency
            )

            source_balance = source.balance_cents - amount_cents
            target_balance = target.balance_cents + converted_amount_cents
            self._update_balance(conn, source.id, source_balance)
            self._update_balance(conn, target.id, target_balance)
            self._record_transaction(
                conn, source.id, "transfer_out", -amount_cents,
                f"Transfer to {recipient}" + (f" - {note}" if note else ""),
                source_balance, now,
            )
            self._record_transaction(
                conn, target.id, "transfer_in", converted_amount_cents,
                f"Transfer from {sender}" + (f" - {note}" if note else ""),
                target_balance, now,
            )
            row = conn.execute("SELECT * FROM accounts WHERE id = ?", (source.id,)).fetchone()
        return _account_from_row(row)

    # ------------------------------------------------------ scheduled transfers

    def create_scheduled_transfer(
        self,
        user_id: int,
        from_account_id: int,
        to_account_number: str,
        amount_input,
        schedule_date: str,
        note: str = "",
    ) -> int:
        """Schedule a one-off transfer for a future date. Returns the new schedule id.

        The amount is set aside at once: it leaves the source balance and is
        kept until the schedule date. Cancelling returns it to the source
        account. The amount counts toward the daily spending limit at once.
        """
        to_account_number = validators.validate_account_number(to_account_number)
        amount_cents = cents(parse_amount(amount_input))
        note = validators.validate_note(note)
        now = _now()

        # Validate the schedule date is in the future.
        try:
            schedule = date.fromisoformat((schedule_date or "").strip())
        except (TypeError, ValueError):
            raise ValidationError("Enter a valid schedule date (YYYY-MM-DD).") from None
        if schedule <= date.today():
            raise ValidationError("The schedule date must be in the future.")
        schedule_date = schedule.isoformat()

        with self._db.transaction() as conn:
            source = self._require_account(conn, user_id, from_account_id)
            target_row = conn.execute(
                "SELECT * FROM accounts WHERE account_number = ?", (to_account_number,)
            ).fetchone()
            if target_row is None:
                raise NotFoundError("No account was found with that account number.")
            target = _account_from_row(target_row)
            if target.id == source.id:
                raise ValidationError("Choose a different account to send money to.")
            self._rate(conn, source.currency, target.currency)
            if amount_cents > source.balance_cents:
                raise InsufficientFundsError(
                    f"Not enough money. The available balance is {source.formatted_balance}."
                )
            self._check_and_record_daily_spend(
                conn, user_id, amount_cents, "Scheduled transfer", source.currency
            )
            cursor = conn.execute(
                """INSERT INTO scheduled_transfers
                   (user_id, from_account_id, to_account_number, amount_cents, note,
                    schedule_date, status, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)""",
                (
                    user_id, from_account_id, to_account_number, amount_cents, note,
                    schedule_date, now,
                ),
            )
            schedule_id = cursor.lastrowid
            # Reserve the money: take it from the source balance now.
            reserved_balance = source.balance_cents - amount_cents
            self._update_balance(conn, source.id, reserved_balance)
            self._record_transaction(
                conn, source.id, "transfer_reserved", -amount_cents,
                f"Scheduled transfer reserved for ...{target.last4} on {schedule_date}" +
                (f" - {note}" if note else ""),
                reserved_balance, now,
            )
        return schedule_id

    def list_scheduled_transfers(self, user_id: int) -> list:
        """List all scheduled transfers for a user, newest first."""
        with self._db.transaction() as conn:
            rows = conn.execute(
                """SELECT s.*, a.account_number AS from_account_number,
                          a.currency AS from_currency
                   FROM scheduled_transfers s
                   JOIN accounts a ON a.id = s.from_account_id
                   WHERE s.user_id = ?
                   ORDER BY s.schedule_date ASC, s.id DESC""",
                (user_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def execute_scheduled_transfers(self, user_id: int, today: date | None = None) -> list:
        """Run pending scheduled transfers whose date has arrived. Returns executed transfers.

        The money was already set aside when the transfer was scheduled, so
        running it only credits the receiver. If the destination account no
        longer exists, the reserved money goes back to the source account and
        the scheduled transfer is marked as failed.
        """
        today_iso = (today or date.today()).isoformat()
        now = _now()
        executed: list = []

        with self._db.transaction() as conn:
            rows = conn.execute(
                """SELECT s.*, a.account_number AS from_account_number,
                          a.currency AS from_currency
                   FROM scheduled_transfers s
                   JOIN accounts a ON a.id = s.from_account_id
                   WHERE s.user_id = ? AND s.status = 'pending' AND s.schedule_date <= ?
                   ORDER BY s.id""",
                (user_id, today_iso),
            ).fetchall()
            for row in rows:
                transfer = dict(row)
                amount_cents = transfer["amount_cents"]
                to_row = conn.execute(
                    "SELECT * FROM accounts WHERE account_number = ?",
                    (transfer["to_account_number"],),
                ).fetchone()
                if to_row is None or to_row["id"] == transfer["from_account_id"]:
                    self._refund_scheduled(conn, transfer, now, "Scheduled transfer returned")
                    self._mark_scheduled_failed(conn, transfer["id"])
                    continue
                to_account = _account_from_row(to_row)
                try:
                    converted_cents = self._convert_cents(
                        conn, amount_cents, transfer["from_currency"], to_account.currency
                    )
                except ValidationError:
                    self._refund_scheduled(conn, transfer, now, "Scheduled transfer returned")
                    self._mark_scheduled_failed(conn, transfer["id"])
                    continue
                new_target_balance = to_account.balance_cents + converted_cents
                self._update_balance(conn, to_account.id, new_target_balance)
                self._record_transaction(
                    conn, to_account.id, "transfer_in", converted_cents,
                    f"Scheduled transfer from ...{transfer['from_account_number'][-4:]}" +
                    (f" - {transfer['note']}" if transfer["note"] else ""),
                    new_target_balance, now,
                )
                conn.execute(
                    "UPDATE scheduled_transfers SET status = 'executed', executed_at = ? WHERE id = ?",
                    (now, transfer["id"]),
                )
                executed.append(dict(transfer, status="executed", executed_at=now))

        return executed

    def _mark_scheduled_failed(self, conn, transfer_id: int) -> None:
        conn.execute(
            "UPDATE scheduled_transfers SET status = 'failed' WHERE id = ?", (transfer_id,)
        )

    def _refund_scheduled(self, conn, transfer: dict, now: str, label: str) -> None:
        """Return reserved money to the source account of a cancelled or failed transfer."""
        row = conn.execute(
            "SELECT * FROM accounts WHERE id = ?", (transfer["from_account_id"],)
        ).fetchone()
        if row is None:
            return
        account = _account_from_row(row)
        new_balance = account.balance_cents + transfer["amount_cents"]
        self._update_balance(conn, account.id, new_balance)
        self._record_transaction(
            conn, account.id, "transfer_refund", transfer["amount_cents"],
            f"{label} for ...{transfer['to_account_number'][-4:]}" +
            (f" - {transfer['note']}" if transfer["note"] else ""),
            new_balance, now,
        )
        # Give back the part of today's spending limit that the reservation used.
        spend_cents = self._convert_cents(
            conn, transfer["amount_cents"], account.currency, DEFAULT_CURRENCY
        )
        conn.execute(
            """UPDATE users SET daily_spent_cents = MAX(0, daily_spent_cents - ?)
               WHERE id = ? AND daily_spent_date = ?""",
            (spend_cents, transfer["user_id"], date.today().isoformat()),
        )

    def cancel_scheduled_transfer(self, user_id: int, transfer_id: int) -> None:
        """Cancel a pending scheduled transfer and return the reserved money."""
        now = _now()
        with self._db.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM scheduled_transfers WHERE id = ? AND user_id = ?",
                (transfer_id, user_id),
            ).fetchone()
            if row is None:
                raise NotFoundError("Scheduled transfer not found.")
            if row["status"] != "pending":
                raise ValidationError("Only pending scheduled transfers can be cancelled.")
            self._refund_scheduled(conn, dict(row), now, "Scheduled transfer cancelled")
            conn.execute(
                "UPDATE scheduled_transfers SET status = 'cancelled' WHERE id = ?",
                (transfer_id,),
            )

    # ------------------------------------------------------------- history

    def list_transactions(
        self, user_id: int, account_id: int | None = None, limit: int = 100
    ) -> list[Transaction]:
        limit = max(1, min(int(limit), MAX_TRANSACTION_ROWS))
        with self._db.transaction() as conn:
            if account_id is not None:
                self._require_account(conn, user_id, account_id)
                rows = conn.execute(
                    """SELECT t.*, a.account_number, a.account_type, a.currency
                       FROM transactions t JOIN accounts a ON a.id = t.account_id
                       WHERE t.account_id = ?
                       ORDER BY t.id DESC LIMIT ?""",
                    (account_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """SELECT t.*, a.account_number, a.account_type, a.currency
                       FROM transactions t JOIN accounts a ON a.id = t.account_id
                       WHERE a.user_id = ?
                       ORDER BY t.id DESC LIMIT ?""",
                    (user_id, limit),
                ).fetchall()
        return [_transaction_from_row(row) for row in rows]

    # ------------------------------------------------------- CSV export

    def export_transactions_csv(self, user_id: int, account_id: int | None = None) -> str:
        """Export a user's transactions (newest first) as CSV text.

        Amounts are in the currency of each account. The export covers up to
        MAX_TRANSACTION_ROWS rows, the same limit as the activity page.
        """
        transactions = self.list_transactions(user_id, account_id, limit=MAX_TRANSACTION_ROWS)
        output = io.StringIO()
        writer = csv.writer(output, lineterminator="\n")
        writer.writerow(
            ["Date", "Account", "Account Type", "Currency", "Description", "Amount", "Balance"]
        )
        for tx in transactions:
            writer.writerow(
                [
                    tx.when,
                    tx.account_label,
                    tx.account_type,
                    tx.currency,
                    _csv_safe(tx.description),
                    format(from_cents(tx.amount_cents), "f"),
                    format(from_cents(tx.balance_after_cents), "f"),
                ]
            )
        return output.getvalue()

    # ------------------------------------------------------- term deposits

    def create_term_deposit(
        self, user_id: int, account_id: int, amount_input, term_months, today: date | None = None
    ) -> TermDeposit:
        """Open a term deposit from an account. The product minimum applies in
        the currency of that account, and the payout stays in the same currency."""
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
                """SELECT d.*, a.account_number, a.currency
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
                """SELECT d.*, a.account_number, a.currency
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
                """SELECT d.*, a.account_number, a.currency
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

    def _create_account(self, conn, user_id: int, account_type: str, currency: str, now: str) -> int:
        existing = {
            row["account_number"]
            for row in conn.execute("SELECT account_number FROM accounts").fetchall()
        }
        number = generate_account_number(existing)
        cursor = conn.execute(
            """INSERT INTO accounts
               (user_id, account_number, account_type, currency, balance_cents, created_at, last_interest_date)
               VALUES (?, ?, ?, ?, 0, ?, ?)""",
            (user_id, number, account_type, currency, now, now[:10]),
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
            """SELECT d.*, a.account_number, a.currency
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

    # ------------------------------------------------------ daily spending

    def _reset_daily_spent_if_needed(self, conn, user_id: int) -> None:
        """Reset daily_spent_cents if the stored date is not today."""
        today = date.today().isoformat()
        row = conn.execute(
            "SELECT daily_spent_cents, daily_spent_date FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        if row is None:
            raise NotFoundError("User not found.")
        if row["daily_spent_date"] != today:
            conn.execute(
                "UPDATE users SET daily_spent_cents = 0, daily_spent_date = ? WHERE id = ?",
                (today, user_id),
            )

    def _check_and_record_daily_spend(
        self, conn, user_id: int, amount_cents: int, operation: str, currency: str = DEFAULT_CURRENCY
    ) -> None:
        """Ensure the operation stays within the daily limit, then record it.

        The limit is kept in RON, so spending in another currency is converted
        to its RON value first.
        """
        limit_row = conn.execute(
            "SELECT daily_spend_limit_cents FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        limit_cents = limit_row["daily_spend_limit_cents"] if limit_row else DEFAULT_DAILY_LIMIT_CENTS
        spend_cents = self._convert_cents(conn, amount_cents, currency, DEFAULT_CURRENCY)

        self._reset_daily_spent_if_needed(conn, user_id)
        spent_row = conn.execute(
            "SELECT daily_spent_cents FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        spent_cents = spent_row["daily_spent_cents"] if spent_row else 0

        if spent_cents + spend_cents > limit_cents:
            remaining = max(0, limit_cents - spent_cents)
            raise ValidationError(
                f"{operation} would exceed your daily spending limit. "
                f"You can still spend {format_money(remaining)} today."
            )

        conn.execute(
            "UPDATE users SET daily_spent_cents = daily_spent_cents + ? WHERE id = ?",
            (spend_cents, user_id),
        )

    def get_daily_spending(self, user_id: int) -> dict:
        """Return today's spending and limit for a user, in RON."""
        with self._db.transaction() as conn:
            self._reset_daily_spent_if_needed(conn, user_id)
            row = conn.execute(
                "SELECT daily_spent_cents, daily_spend_limit_cents FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
        if row is None:
            raise NotFoundError("User not found.")
        remaining_cents = max(0, row["daily_spend_limit_cents"] - row["daily_spent_cents"])
        return {
            "spent_cents": row["daily_spent_cents"],
            "limit_cents": row["daily_spend_limit_cents"],
            "spent": format_money(row["daily_spent_cents"]),
            "limit": format_money(row["daily_spend_limit_cents"]),
            "remaining_cents": remaining_cents,
            "remaining": format_money(remaining_cents),
        }

    def set_daily_spend_limit(self, user_id: int, limit_cents: int) -> None:
        """Change the user's daily spending limit in RON cents (0 or more)."""
        if isinstance(limit_cents, bool) or not isinstance(limit_cents, int) or limit_cents < 0:
            raise ValidationError("The daily spending limit must be zero or more.")
        with self._db.transaction() as conn:
            row = conn.execute("SELECT 1 FROM users WHERE id = ?", (user_id,)).fetchone()
            if row is None:
                raise NotFoundError("User not found.")
            conn.execute(
                "UPDATE users SET daily_spend_limit_cents = ? WHERE id = ?",
                (limit_cents, user_id),
            )

    # ------------------------------------------------------- account interest

    def apply_account_interest(self, user_id: int, today: date | None = None) -> list[dict]:
        """Pay simple interest for every full month since the last interest date.

        Current and Savings accounts earn interest (see ACCOUNT_INTEREST_RATES)
        on the balance at the moment of payment. Interest is added in the
        currency of the account, with one transaction per account. Returns a
        list of {"account", "interest_cents", "months"} for paid accounts.
        """
        today = today or date.today()
        now = _now()
        credited: list[dict] = []
        with self._db.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM accounts WHERE user_id = ? ORDER BY id", (user_id,)
            ).fetchall()
            for row in rows:
                account = _account_from_row(row)
                if not account.last_interest_date:
                    continue
                try:
                    start = date.fromisoformat(account.last_interest_date)
                except ValueError:
                    continue
                months = _full_months(start, today)
                if months < 1:
                    continue
                interest_cents = deposit_interest_cents(
                    account.balance_cents, account.interest_rate, months
                )
                if interest_cents > 0:
                    new_balance = account.balance_cents + interest_cents
                    self._update_balance(conn, account.id, new_balance)
                    unit = "month" if months == 1 else "months"
                    self._record_transaction(
                        conn, account.id, "interest", interest_cents,
                        f"Interest: {account.type_label} at {account.interest_rate:.2f}% for {months} {unit}",
                        new_balance, now,
                    )
                    credited.append(
                        {"account": account, "interest_cents": interest_cents, "months": months}
                    )
                conn.execute(
                    "UPDATE accounts SET last_interest_date = ? WHERE id = ?",
                    (add_months(start, months).isoformat(), account.id),
                )
        return credited

    # ------------------------------------------------------- CSV import

    def import_transactions_csv(self, user_id: int, account_id: int, csv_text: str) -> int:
        """Import deposits and withdrawals into one account from CSV text.

        The file needs a header with Date, Description, and Amount. Dates are
        YYYY-MM-DD. A positive amount adds money, a negative amount takes
        money out. All rows are checked first: either every row is imported or
        none is. Imported rows are history, so they do not count toward the
        daily spending limit. Returns the number of imported rows.
        """
        entries = _parse_import_rows(csv_text)
        with self._db.transaction() as conn:
            account = self._require_account(conn, user_id, account_id)
            balance = account.balance_cents
            for line, when_date, description, signed_cents in entries:
                if balance + signed_cents < 0:
                    raise InsufficientFundsError(
                        f"Row {line}: not enough money. The balance is "
                        f"{format_money(balance, currency=account.currency)}."
                    )
                balance += signed_cents
                kind = "import_in" if signed_cents > 0 else "import_out"
                self._record_transaction(
                    conn, account.id, kind, signed_cents, f"Imported: {description}",
                    balance, f"{when_date}T00:00:00",
                )
            self._update_balance(conn, account.id, balance)
        return len(entries)

    # ------------------------------------------------------- monthly summary

    def monthly_summary(self, user_id: int, year: int, month: int) -> list[MonthlySummaryRow]:
        """Return money in, money out, net, and count for one month, per currency."""
        if not 1 <= month <= 12:
            raise ValidationError("Choose a valid month.")
        prefix = f"{int(year):04d}-{int(month):02d}"
        with self._db.transaction() as conn:
            rows = conn.execute(
                """SELECT a.currency AS currency,
                          SUM(CASE WHEN t.amount_cents > 0 THEN t.amount_cents ELSE 0 END) AS money_in,
                          SUM(CASE WHEN t.amount_cents < 0 THEN -t.amount_cents ELSE 0 END) AS money_out,
                          COUNT(*) AS count
                   FROM transactions t JOIN accounts a ON a.id = t.account_id
                   WHERE a.user_id = ? AND substr(t.created_at, 1, 7) = ?
                   GROUP BY a.currency
                   ORDER BY a.currency""",
                (user_id, prefix),
            ).fetchall()
        return [
            MonthlySummaryRow(
                currency=row["currency"],
                money_in_cents=row["money_in"] or 0,
                money_out_cents=row["money_out"] or 0,
                count=row["count"],
            )
            for row in rows
        ]

# ------------------------------------------------------------------ helpers

def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _rate_timestamp(rate_date: str) -> str | None:
    """Turn an ISO date from the rate service into a stored timestamp."""
    try:
        return f"{date.fromisoformat(rate_date).isoformat()}T00:00:00"
    except (TypeError, ValueError):
        return None


def add_months(start: date, months: int) -> date:
    month_index = start.month - 1 + months
    year = start.year + month_index // 12
    month = month_index % 12 + 1
    day = min(start.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def _full_months(start: date, today: date) -> int:
    """Number of complete months from start to today."""
    if today <= start:
        return 0
    months = (today.year - start.year) * 12 + (today.month - start.month)
    if add_months(start, months) > today:
        months -= 1
    return max(0, months)


def _parse_import_rows(csv_text: str) -> list[tuple[int, str, str, int]]:
    """Check the CSV text for import. Return (line, date, description, cents) rows."""
    text = (csv_text or "").lstrip("\ufeff")
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        raise ValidationError("The CSV file is empty.")
    header = [cell.strip().lower() for cell in rows[0]]
    try:
        date_col = header.index("date")
        description_col = header.index("description")
        amount_col = header.index("amount")
    except ValueError:
        raise ValidationError(
            "The CSV file needs a header row with Date, Description, and Amount."
        ) from None

    entries: list[tuple[int, str, str, int]] = []
    for line, row in enumerate(rows[1:], start=2):
        if not any(cell.strip() for cell in row):
            continue
        if len(entries) >= MAX_IMPORT_ROWS:
            raise ValidationError(f"The CSV file has too many rows ({MAX_IMPORT_ROWS} at most).")
        if len(row) <= max(date_col, description_col, amount_col):
            raise ValidationError(f"Row {line}: expected a value for Date, Description, and Amount.")
        try:
            when = date.fromisoformat(row[date_col].strip())
        except ValueError:
            raise ValidationError(f"Row {line}: enter a valid date (YYYY-MM-DD).") from None
        description = row[description_col].strip()
        if not description:
            raise ValidationError(f"Row {line}: enter a description.")
        if len(description) > IMPORT_DESCRIPTION_MAX_LENGTH:
            raise ValidationError(
                f"Row {line}: the description is too long "
                f"({IMPORT_DESCRIPTION_MAX_LENGTH} characters at most)."
            )
        amount_text = row[amount_col].strip().replace(" ", "")
        is_out = amount_text.startswith("-")
        try:
            amount_cents = cents(parse_amount(amount_text.lstrip("+-")))
        except ValidationError as error:
            raise ValidationError(f"Row {line}: {error}") from None
        entries.append(
            (line, when.isoformat(), description, -amount_cents if is_out else amount_cents)
        )
    if not entries:
        raise ValidationError("The CSV file has no rows to import.")
    return entries


def _csv_safe(text: str) -> str:
    """Stop spreadsheet apps from treating a text cell as a formula."""
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def _user_from_row(row) -> User:
    return User(
        id=row["id"],
        first_name=row["first_name"],
        last_name=row["last_name"],
        cnp=row["cnp"],
        phone=row["phone"],
        email=row["email"],
        created_at=row["created_at"],
        daily_spent_cents=row["daily_spent_cents"],
        daily_spent_date=row["daily_spent_date"],
        daily_spend_limit_cents=row["daily_spend_limit_cents"],
    )


def _account_from_row(row) -> Account:
    return Account(
        id=row["id"],
        user_id=row["user_id"],
        account_number=row["account_number"],
        account_type=row["account_type"],
        currency=row["currency"],
        balance_cents=row["balance_cents"],
        created_at=row["created_at"],
        last_interest_date=row["last_interest_date"],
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
        currency=row["currency"],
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
        currency=row["currency"],
    )
