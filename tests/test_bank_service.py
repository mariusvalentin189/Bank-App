import sqlite3
import tempfile
import unittest
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from datetime import datetime

from Core.bank_service import MAX_ACCOUNTS_PER_USER, BankService, _csv_safe, add_months
from Core.errors import (
    AuthenticationError,
    InsufficientFundsError,
    NotFoundError,
    ValidationError,
)
from Databases.database_manager import DatabaseManager

TODAY = date(2026, 12, 27)


class BankServiceTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db = DatabaseManager(Path(self._tmp.name) / "test.db")
        self.bank = BankService(self.db)

    def tearDown(self):
        self.db.close()
        self._tmp.cleanup()

    def register(self, email="ana@example.com", cnp="1234567890123", **overrides):
        data = dict(
            first_name="Ana",
            last_name="Popescu",
            cnp=cnp,
            phone="0712345678",
            email=email,
            password="secret12",
            confirm_password="secret12",
        )
        data.update(overrides)
        return self.bank.register_user(**data)

    def current_account(self, user):
        return self.bank.get_accounts(user.id)[0]


class RegistrationTests(BankServiceTestCase):
    def test_register_creates_user_and_current_account(self):
        user = self.register(email="  Ana@Example.com ", first_name=" Ana ")
        self.assertEqual(user.full_name, "Ana Popescu")
        self.assertEqual(user.email, "ana@example.com")
        self.assertEqual(user.initials, "AP")
        self.assertEqual(user.masked_cnp, "123456*****23")

        accounts = self.bank.get_accounts(user.id)
        self.assertEqual(len(accounts), 1)
        self.assertEqual(accounts[0].account_type, "Current")
        self.assertEqual(accounts[0].balance_cents, 0)
        self.assertEqual(len(accounts[0].account_number), 16)

    def test_password_is_not_stored_as_text(self):
        self.register()
        with self.db.transaction() as conn:
            row = conn.execute("SELECT password_hash FROM users").fetchone()
        self.assertNotIn("secret12", row["password_hash"])

    def test_duplicate_email_and_cnp_are_rejected(self):
        self.register()
        with self.assertRaises(ValidationError):
            self.register(email="ANA@example.com", cnp="9999999999999")
        with self.assertRaises(ValidationError):
            self.register(email="other@example.com", cnp="1234567890123")

    def test_invalid_registration_data_is_rejected(self):
        cases = [
            {"first_name": ""},
            {"phone": "12345"},
            {"email": "nope"},
            {"password": "short1", "confirm_password": "short1"},
            {"confirm_password": "different1"},
            {"cnp": "123"},
        ]
        for override in cases:
            with self.assertRaises(ValidationError, msg=str(override)):
                self.register(**override)
        with self.db.transaction() as conn:
            count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        self.assertEqual(count, 0)


class LoginTests(BankServiceTestCase):
    def test_login_works_with_correct_credentials(self):
        user = self.register()
        logged_in = self.bank.authenticate(" ANA@example.com ", "secret12")
        self.assertEqual(logged_in.id, user.id)

    def test_login_fails_with_generic_message(self):
        user = self.register()
        with self.assertRaises(AuthenticationError) as wrong_password:
            self.bank.authenticate(user.email, "wrong1234")
        with self.assertRaises(AuthenticationError) as unknown_email:
            self.bank.authenticate("nobody@example.com", "secret12")
        self.assertEqual(str(wrong_password.exception), str(unknown_email.exception))

    def test_login_requires_both_fields(self):
        with self.assertRaises(ValidationError):
            self.bank.authenticate("", "")
        with self.assertRaises(ValidationError):
            self.bank.authenticate("ana@example.com", "")

    def test_change_password(self):
        user = self.register()
        with self.assertRaises(ValidationError):
            self.bank.change_password(user.id, "wrong123", "newpass99", "newpass99")
        with self.assertRaises(ValidationError):
            self.bank.change_password(user.id, "secret12", "secret12", "secret12")
        with self.assertRaises(ValidationError):
            self.bank.change_password(user.id, "secret12", "newpass99", "newpass98")
        self.bank.change_password(user.id, "secret12", "newpass99", "newpass99")
        with self.assertRaises(AuthenticationError):
            self.bank.authenticate(user.email, "secret12")
        self.assertEqual(self.bank.authenticate(user.email, "newpass99").id, user.id)


class AccountTests(BankServiceTestCase):
    def test_open_additional_account(self):
        user = self.register()
        savings = self.bank.open_account(user.id, "Savings")
        self.assertEqual(savings.account_type, "Savings")
        self.assertEqual(len(self.bank.get_accounts(user.id)), 2)
        with self.assertRaises(ValidationError):
            self.bank.open_account(user.id, "Crypto")
        for _ in range(MAX_ACCOUNTS_PER_USER - 2):
            self.bank.open_account(user.id, "Savings")
        with self.assertRaises(ValidationError):
            self.bank.open_account(user.id, "Savings")

    def test_deposit_and_withdraw(self):
        user = self.register()
        account = self.current_account(user)
        account = self.bank.deposit(user.id, account.id, "250.50", "birthday gift")
        self.assertEqual(account.balance_cents, 25050)
        self.assertEqual(account.formatted_balance, "250.50 RON")

        account = self.bank.withdraw(user.id, account.id, "50,50")
        self.assertEqual(account.balance_cents, 20000)

        history = self.bank.list_transactions(user.id, account.id)
        self.assertEqual([t.kind for t in history], ["withdrawal", "deposit"])
        self.assertEqual(history[1].description, "Cash deposit - birthday gift")
        self.assertEqual(history[1].formatted_amount, "+250.50 RON")
        self.assertEqual(history[0].formatted_amount, "-50.50 RON")
        self.assertEqual(history[0].balance_after_cents, 20000)

    def test_withdraw_more_than_balance_is_rejected(self):
        user = self.register()
        account = self.current_account(user)
        self.bank.deposit(user.id, account.id, "100")
        with self.assertRaises(InsufficientFundsError):
            self.bank.withdraw(user.id, account.id, "100.01")
        self.assertEqual(self.bank.get_account(user.id, account.id).balance_cents, 10000)
        self.assertEqual(len(self.bank.list_transactions(user.id)), 1)

    def test_invalid_amounts_do_not_change_balance(self):
        user = self.register()
        account = self.current_account(user)
        for bad in ("0", "-10", "abc", "1.001", ""):
            with self.assertRaises(ValidationError, msg=bad):
                self.bank.deposit(user.id, account.id, bad)
        self.assertEqual(self.bank.get_account(user.id, account.id).balance_cents, 0)
        self.assertEqual(self.bank.list_transactions(user.id), [])

    def test_cannot_touch_another_users_account(self):
        first = self.register(email="first@example.com", cnp="1234567890123")
        second = self.register(email="second@example.com", cnp="9999999999999")
        other_account = self.current_account(second)
        with self.assertRaises(NotFoundError):
            self.bank.deposit(first.id, other_account.id, "10")
        with self.assertRaises(NotFoundError):
            self.bank.get_account(first.id, other_account.id)
        with self.assertRaises(NotFoundError):
            self.bank.list_transactions(first.id, other_account.id)


class TransferTests(BankServiceTestCase):
    def setUp(self):
        super().setUp()
        self.ana = self.register(email="ana@example.com", cnp="1234567890123")
        self.bogdan = self.register(
            email="bogdan@example.com", cnp="9999999999999",
            first_name="Bogdan", last_name="Ionescu", phone="0722222222",
        )
        self.ana_current = self.current_account(self.ana)
        self.ana_savings = self.bank.open_account(self.ana.id, "Savings")
        self.bogdan_current = self.current_account(self.bogdan)
        self.bank.deposit(self.ana.id, self.ana_current.id, "500")

    def test_transfer_between_own_accounts(self):
        result = self.bank.transfer(
            self.ana.id, self.ana_current.id, self.ana_savings.formatted_number, "125.25", "savings"
        )
        self.assertEqual(result.balance_cents, 37475)
        savings = self.bank.get_account(self.ana.id, self.ana_savings.id)
        self.assertEqual(savings.balance_cents, 12525)

        latest = self.bank.list_transactions(self.ana.id)
        self.assertEqual(latest[0].description, "Transfer from your Current account (...%s) - savings" % self.ana_current.last4)
        self.assertEqual(latest[1].description, "Transfer to your Savings account (...%s) - savings" % self.ana_savings.last4)
        self.assertEqual(latest[0].amount_cents, 12525)
        self.assertEqual(latest[1].amount_cents, -12525)
        self.assertEqual(latest[1].balance_after_cents, 37475)

    def test_transfer_to_another_user(self):
        self.bank.transfer(self.ana.id, self.ana_current.id, self.bogdan_current.account_number, "200", "dinner")
        self.assertEqual(self.bank.get_account(self.ana.id, self.ana_current.id).balance_cents, 30000)
        self.assertEqual(self.bank.get_account(self.bogdan.id, self.bogdan_current.id).balance_cents, 20000)
        bogdan_history = self.bank.list_transactions(self.bogdan.id)
        self.assertEqual(bogdan_history[0].description, "Transfer from Ana Popescu - dinner")
        self.assertEqual(bogdan_history[0].kind, "transfer_in")

    def test_transfer_validation(self):
        with self.assertRaises(ValidationError):
            self.bank.transfer(self.ana.id, self.ana_current.id, self.ana_current.account_number, "10")
        with self.assertRaises(NotFoundError):
            self.bank.transfer(self.ana.id, self.ana_current.id, "4012345678901234", "10")
        with self.assertRaises(ValidationError):
            self.bank.transfer(self.ana.id, self.ana_current.id, "123", "10")
        with self.assertRaises(InsufficientFundsError):
            self.bank.transfer(self.ana.id, self.ana_current.id, self.ana_savings.account_number, "500.01")

    def test_failed_transfer_changes_nothing(self):
        with self.assertRaises(InsufficientFundsError):
            self.bank.transfer(self.ana.id, self.ana_current.id, self.bogdan_current.account_number, "999.99")
        self.assertEqual(self.bank.get_account(self.ana.id, self.ana_current.id).balance_cents, 50000)
        self.assertEqual(self.bank.get_account(self.bogdan.id, self.bogdan_current.id).balance_cents, 0)
        self.assertEqual(len(self.bank.list_transactions(self.ana.id)), 1)


class HistoryTests(BankServiceTestCase):
    def test_history_order_and_filter(self):
        user = self.register()
        current = self.current_account(user)
        savings = self.bank.open_account(user.id, "Savings")
        self.bank.deposit(user.id, current.id, "100")
        self.bank.deposit(user.id, savings.id, "50")
        self.bank.withdraw(user.id, current.id, "20")

        all_rows = self.bank.list_transactions(user.id)
        self.assertEqual(len(all_rows), 3)
        self.assertEqual(all_rows[0].kind, "withdrawal")

        savings_rows = self.bank.list_transactions(user.id, savings.id)
        self.assertEqual(len(savings_rows), 1)
        self.assertEqual(savings_rows[0].account_type, "Savings")

        self.assertEqual(len(self.bank.list_transactions(user.id, limit=2)), 2)


class TermDepositTests(BankServiceTestCase):
    def setUp(self):
        super().setUp()
        self.user = self.register()
        self.account = self.current_account(self.user)
        self.bank.deposit(self.user.id, self.account.id, "2000")

    def test_create_term_deposit(self):
        deposit = self.bank.create_term_deposit(self.user.id, self.account.id, "1000", 12, today=TODAY)
        self.assertEqual(deposit.principal_cents, 100000)
        self.assertEqual(deposit.annual_rate, "5.00")
        self.assertEqual(deposit.start_date, "2026-12-27")
        self.assertEqual(deposit.maturity_date, "2027-12-27")
        self.assertEqual(deposit.status, "active")
        self.assertEqual(deposit.expected_interest_cents, 5000)
        self.assertEqual(deposit.expected_payout_cents, 105000)
        self.assertEqual(deposit.status_label, "Active")

        account = self.bank.get_account(self.user.id, self.account.id)
        self.assertEqual(account.balance_cents, 100000)
        latest = self.bank.list_transactions(self.user.id)[0]
        self.assertEqual(latest.kind, "deposit_open")
        self.assertEqual(latest.description, "Term deposit opened: 12 months at 5.00%")

    def test_term_deposit_validation(self):
        with self.assertRaises(ValidationError):
            self.bank.create_term_deposit(self.user.id, self.account.id, "99.99", 12, today=TODAY)
        with self.assertRaises(ValidationError):
            self.bank.create_term_deposit(self.user.id, self.account.id, "100", 5, today=TODAY)
        with self.assertRaises(InsufficientFundsError):
            self.bank.create_term_deposit(self.user.id, self.account.id, "2000.01", 6, today=TODAY)
        self.assertEqual(self.bank.get_account(self.user.id, self.account.id).balance_cents, 200000)

    def test_month_end_maturity_date(self):
        deposit = self.bank.create_term_deposit(
            self.user.id, self.account.id, "100", 3, today=date(2026, 11, 30)
        )
        self.assertEqual(deposit.maturity_date, "2027-02-28")

    def test_early_close_returns_principal_only(self):
        deposit = self.bank.create_term_deposit(self.user.id, self.account.id, "1000", 12, today=TODAY)
        with self.assertRaises(NotFoundError):
            self.bank.close_term_deposit_early(self.user.id + 999, deposit.id, today=TODAY)
        closed = self.bank.close_term_deposit_early(self.user.id, deposit.id, today=TODAY)
        self.assertEqual(closed.status, "closed_early")
        self.assertEqual(closed.payout_cents, 100000)
        self.assertEqual(self.bank.get_account(self.user.id, self.account.id).balance_cents, 200000)
        with self.assertRaises(ValidationError):
            self.bank.close_term_deposit_early(self.user.id, deposit.id, today=TODAY)

    def test_settle_at_maturity_pays_principal_and_interest(self):
        deposit = self.bank.create_term_deposit(self.user.id, self.account.id, "1000", 6, today=TODAY)
        not_due = TODAY + timedelta(days=1)
        self.assertEqual(self.bank.settle_term_deposits(self.user.id, today=not_due), [])

        settled = self.bank.settle_term_deposits(self.user.id, today=date(2027, 6, 27))
        self.assertEqual(len(settled), 1)
        self.assertEqual(settled[0].status, "matured")
        self.assertEqual(settled[0].payout_cents, 101875)  # 1000 + 18.75 interest
        self.assertEqual(self.bank.get_account(self.user.id, self.account.id).balance_cents, 201875)

        latest = self.bank.list_transactions(self.user.id)[0]
        self.assertEqual(latest.kind, "deposit_payout")
        self.assertEqual(latest.amount_cents, 101875)

        self.assertEqual(self.bank.settle_term_deposits(self.user.id, today=date(2027, 6, 28)), [])
        with self.assertRaises(ValidationError):
            self.bank.close_term_deposit_early(self.user.id, deposit.id, today=date(2027, 6, 28))

    def test_list_term_deposits_keeps_active_first(self):
        first = self.bank.create_term_deposit(self.user.id, self.account.id, "100", 3, today=TODAY)
        second = self.bank.create_term_deposit(self.user.id, self.account.id, "200", 12, today=TODAY)
        self.bank.close_term_deposit_early(self.user.id, first.id, today=TODAY)
        deposits = self.bank.list_term_deposits(self.user.id)
        self.assertEqual([d.id for d in deposits], [second.id, first.id])
        self.assertEqual(deposits[0].status_label, "Active")
        self.assertEqual(deposits[1].status_label, "Closed early")


class CurrencyTests(BankServiceTestCase):
    def setUp(self):
        super().setUp()
        self.user = self.register()
        self.ron = self.current_account(self.user)
        self.eur = self.bank.open_account(self.user.id, "Savings", "EUR")
        self.bank.deposit(self.user.id, self.ron.id, "1000")
        self.bank.deposit(self.user.id, self.eur.id, "100")

    def test_open_account_currency(self):
        usd = self.bank.open_account(self.user.id, "Current", "USD")
        self.assertEqual(usd.currency, "USD")
        self.assertEqual(usd.formatted_balance, "0.00 USD")
        with self.assertRaises(ValidationError):
            self.bank.open_account(self.user.id, "Current", "GBP")
        with self.assertRaises(NotFoundError):
            self.bank.open_account(self.user.id + 999, "Current", "RON")

    def test_rates_and_conversion(self):
        self.assertEqual(self.bank.get_exchange_rate("RON", "RON"), Decimal("1"))
        self.assertEqual(self.bank.get_exchange_rate("RON", "EUR"), Decimal("0.2015"))
        self.assertEqual(self.bank.convert_amount(10000, "RON", "RON"), 10000)
        self.assertEqual(self.bank.convert_amount(10000, "RON", "EUR"), 2015)
        self.assertEqual(self.bank.convert_amount(1000, "EUR", "USD"), 1075)  # 10.745 -> 10.75

    def test_transfer_from_ron_to_eur_converts(self):
        self.bank.transfer(self.user.id, self.ron.id, self.eur.account_number, "100")
        self.assertEqual(self.bank.get_account(self.user.id, self.ron.id).balance_cents, 90000)
        self.assertEqual(self.bank.get_account(self.user.id, self.eur.id).balance_cents, 12015)

        latest = self.bank.list_transactions(self.user.id)
        self.assertEqual(latest[0].currency, "EUR")
        self.assertEqual(latest[0].formatted_amount, "+20.15 EUR")
        self.assertEqual(latest[1].currency, "RON")
        self.assertEqual(latest[1].formatted_amount, "-100.00 RON")

    def test_transfer_from_eur_to_ron_converts(self):
        self.bank.transfer(self.user.id, self.eur.id, self.ron.account_number, "10")
        self.assertEqual(self.bank.get_account(self.user.id, self.eur.id).balance_cents, 9000)
        # 10 EUR * 4.9636 = 49.636 RON -> 49.64 RON
        self.assertEqual(self.bank.get_account(self.user.id, self.ron.id).balance_cents, 104964)

    def test_transfer_to_other_user_in_other_currency(self):
        other = self.register(email="other@example.com", cnp="9999999999999")
        other_eur = self.bank.open_account(other.id, "Current", "EUR")
        self.bank.transfer(self.user.id, self.ron.id, other_eur.account_number, "100")
        self.assertEqual(self.bank.get_account(other.id, other_eur.id).balance_cents, 2015)
        self.assertEqual(self.bank.list_transactions(other.id)[0].currency, "EUR")

    def test_term_deposit_keeps_account_currency(self):
        deposit = self.bank.create_term_deposit(self.user.id, self.eur.id, "100", 12, today=TODAY)
        self.assertEqual(deposit.currency, "EUR")
        self.assertEqual(deposit.formatted_principal, "100.00 EUR")
        self.assertEqual(deposit.formatted_payout, "105.00 EUR")
        self.assertEqual(deposit.formatted_interest, "5.00 EUR")
        self.assertEqual(self.bank.get_account(self.user.id, self.eur.id).balance_cents, 0)

        settled = self.bank.settle_term_deposits(self.user.id, today=date(2027, 12, 27))
        self.assertEqual(settled[0].formatted_payout, "105.00 EUR")
        self.assertEqual(self.bank.get_account(self.user.id, self.eur.id).balance_cents, 10500)
        self.assertEqual(self.bank.list_transactions(self.user.id)[0].formatted_amount, "+105.00 EUR")

    def test_deposit_and_withdraw_keep_currency(self):
        account = self.bank.deposit(self.user.id, self.eur.id, "25.50", "gift")
        self.assertEqual(account.formatted_balance, "125.50 EUR")
        latest = self.bank.list_transactions(self.user.id)[0]
        self.assertEqual(latest.formatted_amount, "+25.50 EUR")
        self.assertEqual(latest.formatted_balance, "125.50 EUR")


class DailyLimitTests(BankServiceTestCase):
    def setUp(self):
        super().setUp()
        self.user = self.register()
        self.ron = self.current_account(self.user)
        self.bank.deposit(self.user.id, self.ron.id, "10000")

    def test_default_limit_applies_to_withdrawals(self):
        self.bank.withdraw(self.user.id, self.ron.id, "5000")
        with self.assertRaises(ValidationError) as error:
            self.bank.withdraw(self.user.id, self.ron.id, "0.01")
        self.assertIn("daily spending limit", str(error.exception))
        spending = self.bank.get_daily_spending(self.user.id)
        self.assertEqual(spending["spent_cents"], 500000)
        self.assertEqual(spending["remaining_cents"], 0)
        self.assertEqual(self.bank.get_account(self.user.id, self.ron.id).balance_cents, 500000)

    def test_failed_withdraw_does_not_use_limit(self):
        small = self.bank.open_account(self.user.id, "Savings")
        self.bank.deposit(self.user.id, small.id, "10")
        with self.assertRaises(InsufficientFundsError):
            self.bank.withdraw(self.user.id, small.id, "11")
        self.assertEqual(self.bank.get_daily_spending(self.user.id)["spent_cents"], 0)

    def test_transfer_counts_towards_limit(self):
        savings = self.bank.open_account(self.user.id, "Savings")
        self.bank.transfer(self.user.id, self.ron.id, savings.account_number, "3000")
        with self.assertRaises(ValidationError):
            self.bank.withdraw(self.user.id, self.ron.id, "2000.01")
        self.bank.withdraw(self.user.id, self.ron.id, "2000")
        self.assertEqual(self.bank.get_daily_spending(self.user.id)["spent_cents"], 500000)

    def test_spending_in_eur_counts_at_ron_value(self):
        eur = self.bank.open_account(self.user.id, "Savings", "EUR")
        self.bank.deposit(self.user.id, eur.id, "100")
        self.bank.withdraw(self.user.id, eur.id, "10")
        # 10 EUR * 4.9636 = 49.64 RON
        self.assertEqual(self.bank.get_daily_spending(self.user.id)["spent_cents"], 4964)

    def test_set_limit_and_remaining_never_negative(self):
        self.bank.set_daily_spend_limit(self.user.id, 10000)  # 100.00 RON
        self.bank.withdraw(self.user.id, self.ron.id, "80")
        self.assertEqual(self.bank.get_daily_spending(self.user.id)["remaining_cents"], 2000)
        self.bank.set_daily_spend_limit(self.user.id, 500)  # lower than what was spent
        spending = self.bank.get_daily_spending(self.user.id)
        self.assertEqual(spending["remaining_cents"], 0)
        self.assertEqual(spending["remaining"], "0.00 RON")
        with self.assertRaises(ValidationError):
            self.bank.withdraw(self.user.id, self.ron.id, "1")
        with self.assertRaises(ValidationError):
            self.bank.set_daily_spend_limit(self.user.id, -1)
        with self.assertRaises(ValidationError):
            self.bank.set_daily_spend_limit(self.user.id, "100")
        with self.assertRaises(NotFoundError):
            self.bank.set_daily_spend_limit(self.user.id + 999, 100)

    def test_set_limit_zero_blocks_spending(self):
        self.bank.set_daily_spend_limit(self.user.id, 0)
        with self.assertRaises(ValidationError):
            self.bank.withdraw(self.user.id, self.ron.id, "1")
        self.assertEqual(self.bank.get_daily_spending(self.user.id)["limit"], "0.00 RON")

    def test_user_model_has_limit_and_spending(self):
        self.bank.set_daily_spend_limit(self.user.id, 12345)
        self.bank.withdraw(self.user.id, self.ron.id, "5")
        user = self.bank.get_user(self.user.id)
        self.assertEqual(user.daily_spend_limit_cents, 12345)
        self.assertEqual(user.daily_spent_cents, 500)


class ScheduledTransferTests(BankServiceTestCase):
    def setUp(self):
        super().setUp()
        self.ana = self.register(email="ana@example.com", cnp="1234567890123")
        self.bogdan = self.register(
            email="bogdan@example.com", cnp="9999999999999",
            first_name="Bogdan", last_name="Ionescu", phone="0722222222",
        )
        self.ana_ron = self.current_account(self.ana)
        self.ana_eur = self.bank.open_account(self.ana.id, "Savings", "EUR")
        self.bogdan_ron = self.current_account(self.bogdan)
        self.bank.deposit(self.ana.id, self.ana_ron.id, "1000")
        self.tomorrow = date.today() + timedelta(days=1)

    def schedule(self, target, amount="100", note=""):
        return self.bank.create_scheduled_transfer(
            self.ana.id, self.ana_ron.id, target, amount, self.tomorrow.isoformat(), note
        )

    def test_create_reserves_the_money(self):
        schedule_id = self.schedule(self.ana_eur.account_number, "100", "rent")
        items = self.bank.list_scheduled_transfers(self.ana.id)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["id"], schedule_id)
        self.assertEqual(items[0]["status"], "pending")
        self.assertEqual(items[0]["amount_cents"], 10000)
        self.assertEqual(items[0]["from_currency"], "RON")
        self.assertEqual(items[0]["schedule_date"], self.tomorrow.isoformat())
        # The money leaves the source account at once and counts toward the daily limit.
        self.assertEqual(self.bank.get_account(self.ana.id, self.ana_ron.id).balance_cents, 90000)
        self.assertEqual(self.bank.get_account(self.ana.id, self.ana_eur.id).balance_cents, 0)
        self.assertEqual(self.bank.get_daily_spending(self.ana.id)["spent_cents"], 10000)
        latest = self.bank.list_transactions(self.ana.id)[0]
        self.assertEqual(latest.kind, "transfer_reserved")
        self.assertEqual(latest.formatted_amount, "-100.00 RON")
        self.assertIn("Scheduled transfer reserved for", latest.description)
        self.assertIn("rent", latest.description)

    def test_reserved_money_cannot_be_spent_twice(self):
        self.schedule(self.bogdan_ron.account_number, "600")
        with self.assertRaises(InsufficientFundsError):
            self.schedule(self.bogdan_ron.account_number, "500")
        with self.assertRaises(InsufficientFundsError):
            self.bank.withdraw(self.ana.id, self.ana_ron.id, "400.01")
        self.bank.withdraw(self.ana.id, self.ana_ron.id, "400")
        self.assertEqual(self.bank.get_account(self.ana.id, self.ana_ron.id).balance_cents, 0)

    def test_creation_validation(self):
        cases = [
            (self.ana.id, self.ana_ron.id, self.ana_eur.account_number, "100", date.today().isoformat()),
            (self.ana.id, self.ana_ron.id, self.ana_eur.account_number, "100", "2026-13-40"),
            (self.ana.id, self.ana_ron.id, self.ana_ron.account_number, "100", self.tomorrow.isoformat()),
            (self.ana.id, self.ana_ron.id, "4012345678901234", "100", self.tomorrow.isoformat()),
            (self.ana.id, self.ana_ron.id, self.bogdan_ron.account_number, "1000.01", self.tomorrow.isoformat()),
            (self.ana.id, self.ana_ron.id, self.bogdan_ron.account_number, "0", self.tomorrow.isoformat()),
            (self.ana.id, self.ana_ron.id, "123", "100", self.tomorrow.isoformat()),
        ]
        for user_id, account_id, target, amount, schedule_date in cases:
            with self.assertRaises(
                (ValidationError, NotFoundError, InsufficientFundsError),
                msg=f"{target} {amount} {schedule_date}",
            ):
                self.bank.create_scheduled_transfer(
                    user_id, account_id, target, amount, schedule_date
                )
        self.assertEqual(self.bank.list_scheduled_transfers(self.ana.id), [])
        self.assertEqual(self.bank.get_account(self.ana.id, self.ana_ron.id).balance_cents, 100000)

    def test_creation_checks_the_daily_limit(self):
        self.bank.set_daily_spend_limit(self.ana.id, 5000)  # 50.00 RON
        with self.assertRaises(ValidationError) as error:
            self.schedule(self.bogdan_ron.account_number, "50.01")
        self.assertIn("daily spending limit", str(error.exception))
        self.assertEqual(self.bank.list_scheduled_transfers(self.ana.id), [])
        self.assertEqual(self.bank.get_account(self.ana.id, self.ana_ron.id).balance_cents, 100000)
        self.assertEqual(self.bank.get_daily_spending(self.ana.id)["spent_cents"], 0)

    def test_executes_on_or_after_date(self):
        self.schedule(self.bogdan_ron.account_number, "200")
        self.assertEqual(self.bank.execute_scheduled_transfers(self.ana.id, today=date.today()), [])
        self.assertEqual(self.bank.get_account(self.bogdan.id, self.bogdan_ron.id).balance_cents, 0)

        executed = self.bank.execute_scheduled_transfers(self.ana.id, today=self.tomorrow)
        self.assertEqual(len(executed), 1)
        self.assertEqual(executed[0]["status"], "executed")
        # The source balance was already reduced when the money was reserved.
        self.assertEqual(self.bank.get_account(self.ana.id, self.ana_ron.id).balance_cents, 80000)
        self.assertEqual(self.bank.get_account(self.bogdan.id, self.bogdan_ron.id).balance_cents, 20000)
        self.assertEqual(self.bank.list_scheduled_transfers(self.ana.id)[0]["status"], "executed")
        bogdan_latest = self.bank.list_transactions(self.bogdan.id)[0]
        self.assertEqual(bogdan_latest.kind, "transfer_in")
        self.assertIn("Scheduled transfer from", bogdan_latest.description)
        self.assertEqual(self.bank.get_daily_spending(self.ana.id)["spent_cents"], 20000)

        self.assertEqual(self.bank.execute_scheduled_transfers(self.ana.id, today=self.tomorrow), [])
        self.assertEqual(self.bank.get_account(self.bogdan.id, self.bogdan_ron.id).balance_cents, 20000)

    def test_scheduled_transfer_converts_currency(self):
        self.schedule(self.ana_eur.account_number, "100")
        self.assertEqual(self.bank.get_account(self.ana.id, self.ana_ron.id).balance_cents, 90000)
        self.bank.execute_scheduled_transfers(self.ana.id, today=self.tomorrow)
        self.assertEqual(self.bank.get_account(self.ana.id, self.ana_ron.id).balance_cents, 90000)
        self.assertEqual(self.bank.get_account(self.ana.id, self.ana_eur.id).balance_cents, 2015)
        latest = self.bank.list_transactions(self.ana.id, self.ana_eur.id)[0]
        self.assertEqual(latest.formatted_amount, "+20.15 EUR")

    def test_cancel_returns_the_money_and_the_limit(self):
        schedule_id = self.schedule(self.bogdan_ron.account_number, "100", "rent")
        with self.assertRaises(NotFoundError):
            self.bank.cancel_scheduled_transfer(self.bogdan.id, schedule_id)
        self.bank.cancel_scheduled_transfer(self.ana.id, schedule_id)
        self.assertEqual(self.bank.list_scheduled_transfers(self.ana.id)[0]["status"], "cancelled")
        self.assertEqual(self.bank.get_account(self.ana.id, self.ana_ron.id).balance_cents, 100000)
        self.assertEqual(self.bank.get_daily_spending(self.ana.id)["spent_cents"], 0)
        latest = self.bank.list_transactions(self.ana.id)[0]
        self.assertEqual(latest.kind, "transfer_refund")
        self.assertEqual(latest.formatted_amount, "+100.00 RON")
        self.assertIn("cancelled", latest.description)
        with self.assertRaises(ValidationError):
            self.bank.cancel_scheduled_transfer(self.ana.id, schedule_id)
        self.assertEqual(self.bank.execute_scheduled_transfers(self.ana.id, today=self.tomorrow), [])
        self.assertEqual(self.bank.get_account(self.ana.id, self.ana_ron.id).balance_cents, 100000)

    def test_missing_target_account_returns_the_money(self):
        self.schedule(self.bogdan_ron.account_number, "100")
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM accounts WHERE id = ?", (self.bogdan_ron.id,))
        self.assertEqual(self.bank.execute_scheduled_transfers(self.ana.id, today=self.tomorrow), [])
        self.assertEqual(self.bank.list_scheduled_transfers(self.ana.id)[0]["status"], "failed")
        self.assertEqual(self.bank.get_account(self.ana.id, self.ana_ron.id).balance_cents, 100000)
        self.assertEqual(self.bank.get_daily_spending(self.ana.id)["spent_cents"], 0)
        self.assertEqual(self.bank.list_transactions(self.ana.id)[0].kind, "transfer_refund")


class RecoveryCodeTests(BankServiceTestCase):
    def setUp(self):
        super().setUp()
        self.user = self.register()

    def _stored_code(self):
        with self.db.transaction() as conn:
            row = conn.execute("SELECT recovery_code FROM users WHERE id = ?", (self.user.id,)).fetchone()
        return row["recovery_code"]

    def test_generate_stores_only_a_hash(self):
        code = self.bank.generate_recovery_code(" ANA@Example.com ")
        self.assertIsNotNone(code)
        stored = self._stored_code()
        self.assertNotEqual(stored, code)
        self.assertEqual(len(stored), 64)

    def test_reset_with_code(self):
        code = self.bank.generate_recovery_code(self.user.email)
        with self.assertRaises(ValidationError):
            self.bank.reset_password_with_recovery_code(code, "short1", "short1")
        self.assertIsNotNone(self._stored_code())  # a failed reset keeps the code valid

        self.bank.reset_password_with_recovery_code(f"  {code}  ", "newpass99", "newpass99")
        self.assertIsNone(self._stored_code())
        with self.assertRaises(AuthenticationError):
            self.bank.authenticate(self.user.email, "secret12")
        self.assertEqual(self.bank.authenticate(self.user.email, "newpass99").id, self.user.id)
        with self.assertRaises(ValidationError):
            self.bank.reset_password_with_recovery_code(code, "another99", "another99")

    def test_bad_or_empty_codes(self):
        self.bank.generate_recovery_code(self.user.email)
        for bad in ("", "   ", None, "wrong-code"):
            with self.assertRaises(ValidationError, msg=str(bad)):
                self.bank.reset_password_with_recovery_code(bad, "newpass99", "newpass99")
        with self.assertRaises(ValidationError):
            self.bank.reset_password_with_recovery_code("wrong-code", "newpass99", "newpass98")

    def test_unknown_email_returns_none(self):
        self.assertIsNone(self.bank.generate_recovery_code("nobody@example.com"))
        self.assertIsNone(self._stored_code())

    def test_expired_or_broken_timestamp_is_rejected(self):
        code = self.bank.generate_recovery_code(self.user.email)
        old = (datetime.now() - timedelta(hours=25)).isoformat(timespec="seconds")
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE users SET recovery_code_created_at = ? WHERE id = ?", (old, self.user.id)
            )
        with self.assertRaises(ValidationError):
            self.bank.reset_password_with_recovery_code(code, "newpass99", "newpass99")
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE users SET recovery_code_created_at = NULL WHERE id = ?", (self.user.id,)
            )
        with self.assertRaises(ValidationError):
            self.bank.reset_password_with_recovery_code(code, "newpass99", "newpass99")

    def test_new_code_replaces_old_and_password_change_clears_code(self):
        old_code = self.bank.generate_recovery_code(self.user.email)
        new_code = self.bank.generate_recovery_code(self.user.email)
        with self.assertRaises(ValidationError):
            self.bank.reset_password_with_recovery_code(old_code, "newpass99", "newpass99")
        self.bank.change_password(self.user.id, "secret12", "changed99", "changed99")
        self.assertIsNone(self._stored_code())
        with self.assertRaises(ValidationError):
            self.bank.reset_password_with_recovery_code(new_code, "newpass99", "newpass99")


class CsvExportTests(BankServiceTestCase):
    def setUp(self):
        super().setUp()
        self.user = self.register()
        self.ron = self.current_account(self.user)
        self.eur = self.bank.open_account(self.user.id, "Savings", "EUR")

    def test_header_only_when_there_are_no_transactions(self):
        text = self.bank.export_transactions_csv(self.user.id)
        self.assertEqual(text.strip().split("\n")[0].split(","),
                         ["Date", "Account", "Account Type", "Currency", "Description", "Amount", "Balance"])
        self.assertEqual(len(text.strip().split("\n")), 1)

    def test_rows_include_currency_and_use_dot_decimals(self):
        self.bank.deposit(self.user.id, self.ron.id, "100.50", "rent")
        self.bank.deposit(self.user.id, self.eur.id, "50")
        lines = self.bank.export_transactions_csv(self.user.id).strip().split("\n")
        self.assertEqual(len(lines), 3)
        self.assertIn(",Savings,EUR,Cash deposit,50.00,50.00", lines[1])
        self.assertIn(",Current,RON,Cash deposit - rent,100.50,100.50", lines[2])

    def test_filter_by_account(self):
        self.bank.deposit(self.user.id, self.ron.id, "100")
        self.bank.deposit(self.user.id, self.eur.id, "50")
        lines = self.bank.export_transactions_csv(self.user.id, self.eur.id).strip().split("\n")
        self.assertEqual(len(lines), 2)
        self.assertIn(",EUR,", lines[1])
        self.assertNotIn(",RON,", lines[1])

    def test_text_cells_cannot_start_a_formula(self):
        self.assertEqual(_csv_safe("=1+1"), "'=1+1")
        self.assertEqual(_csv_safe("+SUM(A1)"), "'+SUM(A1)")
        self.assertEqual(_csv_safe("-5"), "'-5")
        self.assertEqual(_csv_safe("@cmd"), "'@cmd")
        self.assertEqual(_csv_safe("Normal note"), "Normal note")


class LiveExchangeRateTests(BankServiceTestCase):
    def fake_rates(self):
        return {"RON": Decimal("1"), "EUR": Decimal("0.2"), "USD": Decimal("0.25")}, "2026-12-28"

    def test_refresh_updates_all_pairs(self):
        self.bank._rate_fetcher = self.fake_rates
        self.assertEqual(self.bank.refresh_exchange_rates(), "2026-12-28")
        self.assertEqual(self.bank.get_exchange_rate("RON", "EUR"), Decimal("0.200000"))
        self.assertEqual(self.bank.get_exchange_rate("RON", "USD"), Decimal("0.250000"))
        self.assertEqual(self.bank.get_exchange_rate("EUR", "RON"), Decimal("5.000000"))
        self.assertEqual(self.bank.get_exchange_rate("USD", "RON"), Decimal("4.000000"))
        self.assertEqual(self.bank.get_exchange_rate("EUR", "USD"), Decimal("1.250000"))
        self.assertEqual(self.bank.get_exchange_rate("USD", "EUR"), Decimal("0.800000"))
        self.assertIsNotNone(self.bank.get_rates_updated_at())

        # A cross-currency transfer uses the new rates.
        user = self.register()
        ron = self.current_account(user)
        eur = self.bank.open_account(user.id, "Savings", "EUR")
        self.bank.deposit(user.id, ron.id, "100")
        self.bank.transfer(user.id, ron.id, eur.account_number, "50")
        self.assertEqual(self.bank.get_account(user.id, eur.id).balance_cents, 1000)

    def test_failed_refresh_keeps_saved_rates(self):
        before = self.bank.get_exchange_rate("RON", "EUR")
        updated_before = self.bank.get_rates_updated_at()

        def broken():
            raise OSError("no network")

        self.bank._rate_fetcher = broken
        with self.assertRaises(ValidationError) as error:
            self.bank.refresh_exchange_rates()
        self.assertIn("saved rates are still in use", str(error.exception))
        self.assertEqual(self.bank.get_exchange_rate("RON", "EUR"), before)
        self.assertEqual(self.bank.get_rates_updated_at(), updated_before)

    def test_incomplete_or_bad_rates_are_rejected(self):
        bad_replies = (
            {"RON": Decimal("1"), "EUR": Decimal("0.2")},  # USD is missing
            {"RON": Decimal("1"), "EUR": Decimal("0"), "USD": Decimal("0.25")},
            {"RON": Decimal("1"), "EUR": Decimal("-0.2"), "USD": Decimal("0.25")},
            {"RON": Decimal("1"), "EUR": "abc", "USD": Decimal("0.25")},
        )
        for bad in bad_replies:
            self.bank._rate_fetcher = lambda bad=bad: (bad, "2026-12-28")
            with self.assertRaises(ValidationError, msg=str(bad)):
                self.bank.refresh_exchange_rates()
        self.assertEqual(self.bank.get_exchange_rate("RON", "EUR"), Decimal("0.2015"))
        self.assertEqual(self.bank.get_rates_updated_at(), "2026-12-27T00:00:00")


class AccountInterestTests(BankServiceTestCase):
    def setUp(self):
        super().setUp()
        self.user = self.register()
        self.current = self.current_account(self.user)
        self.savings = self.bank.open_account(self.user.id, "Savings")
        self.bank.deposit(self.user.id, self.current.id, "1000")
        self.bank.deposit(self.user.id, self.savings.id, "1000")
        self.today = date.today()

    def test_rates_and_start_date(self):
        self.assertEqual(self.current.interest_rate, Decimal("0.50"))
        self.assertEqual(self.savings.interest_rate, Decimal("2.00"))
        self.assertEqual(self.savings.formatted_interest_rate, "2.00%")
        self.assertEqual(self.savings.last_interest_date, self.today.isoformat())

    def test_no_interest_before_a_full_month(self):
        self.assertEqual(self.bank.apply_account_interest(self.user.id, today=self.today), [])
        day_before = add_months(self.today, 1) - timedelta(days=1)
        self.assertEqual(self.bank.apply_account_interest(self.user.id, today=day_before), [])
        self.assertEqual(self.bank.get_account(self.user.id, self.savings.id).balance_cents, 100000)

    def test_interest_paid_for_a_full_month(self):
        one_month = add_months(self.today, 1)
        credited = self.bank.apply_account_interest(self.user.id, today=one_month)
        by_id = {item["account"].id: item for item in credited}
        # Savings: 1000 * 2.00% / 12 = 1.67. Current: 1000 * 0.50% / 12 = 0.42.
        self.assertEqual(by_id[self.savings.id]["interest_cents"], 167)
        self.assertEqual(by_id[self.savings.id]["months"], 1)
        self.assertEqual(by_id[self.current.id]["interest_cents"], 42)
        self.assertEqual(self.bank.get_account(self.user.id, self.savings.id).balance_cents, 100167)
        self.assertEqual(self.bank.get_account(self.user.id, self.current.id).balance_cents, 100042)

        savings_row = self.bank.list_transactions(self.user.id, self.savings.id)[0]
        self.assertEqual(savings_row.kind, "interest")
        self.assertEqual(savings_row.description, "Interest: Savings account at 2.00% for 1 month")
        self.assertEqual(savings_row.formatted_amount, "+1.67 RON")
        self.assertEqual(
            self.bank.get_account(self.user.id, self.savings.id).last_interest_date,
            one_month.isoformat(),
        )
        # Running again the same day pays nothing.
        self.assertEqual(self.bank.apply_account_interest(self.user.id, today=one_month), [])

    def test_several_months_and_other_currency(self):
        eur = self.bank.open_account(self.user.id, "Savings", "EUR")
        self.bank.deposit(self.user.id, eur.id, "500")
        credited = self.bank.apply_account_interest(self.user.id, today=add_months(self.today, 3))
        by_id = {item["account"].id: item for item in credited}
        # 500 EUR * 2.00% * 3 / 12 = 2.50 EUR. Simple interest, not compounded.
        self.assertEqual(by_id[eur.id]["interest_cents"], 250)
        self.assertEqual(by_id[eur.id]["months"], 3)
        self.assertEqual(self.bank.list_transactions(self.user.id, eur.id)[0].formatted_amount, "+2.50 EUR")

    def test_empty_account_gets_no_transaction(self):
        empty = self.bank.open_account(self.user.id, "Savings")
        credited = self.bank.apply_account_interest(self.user.id, today=add_months(self.today, 1))
        self.assertNotIn(empty.id, [item["account"].id for item in credited])
        self.assertEqual(self.bank.list_transactions(self.user.id, empty.id), [])
        self.assertEqual(
            self.bank.get_account(self.user.id, empty.id).last_interest_date,
            add_months(self.today, 1).isoformat(),
        )


class CsvImportTests(BankServiceTestCase):
    def setUp(self):
        super().setUp()
        self.user = self.register()
        self.ron = self.current_account(self.user)
        self.eur = self.bank.open_account(self.user.id, "Savings", "EUR")

    def test_import_adds_and_removes_money(self):
        text = (
            "\ufeffDate,Description,Amount\n"
            "2026-12-01,Salary,500\n"
            "2026-12-03,Rent,-120.50\n"
            "2026-12-05,Coffee,-4.50\n"
        )
        self.assertEqual(self.bank.import_transactions_csv(self.user.id, self.ron.id, text), 3)
        self.assertEqual(self.bank.get_account(self.user.id, self.ron.id).balance_cents, 37500)
        rows = self.bank.list_transactions(self.user.id, self.ron.id)
        self.assertEqual([row.kind for row in rows], ["import_out", "import_out", "import_in"])
        self.assertEqual(rows[0].description, "Imported: Coffee")
        self.assertEqual(rows[0].formatted_balance, "375.00 RON")
        self.assertEqual(rows[2].formatted_amount, "+500.00 RON")
        self.assertTrue(rows[2].created_at.startswith("2026-12-01"))
        # Imported rows are history and do not use the daily spending limit.
        self.assertEqual(self.bank.get_daily_spending(self.user.id)["spent_cents"], 0)

    def test_column_order_extra_columns_and_blank_lines(self):
        text = "amount,date,description,category\n25.00,2026-12-02,Gift,other\n\n-5,2026-12-03,Bus,\n"
        self.assertEqual(self.bank.import_transactions_csv(self.user.id, self.ron.id, text), 2)
        self.assertEqual(self.bank.get_account(self.user.id, self.ron.id).balance_cents, 2000)

    def test_other_users_account_is_rejected(self):
        other = self.register(email="other@example.com", cnp="9999999999999")
        with self.assertRaises(NotFoundError):
            self.bank.import_transactions_csv(
                other.id, self.ron.id, "Date,Description,Amount\n2026-12-01,Test,10\n"
            )

    def test_bad_files_are_rejected_and_nothing_changes(self):
        self.bank.deposit(self.user.id, self.ron.id, "100")
        cases = [
            ("", "empty"),
            ("Date,Description\n2026-12-01,Test\n", "header row with Date, Description, and Amount"),
            ("Date,Description,Amount\n", "no rows"),
            ("Date,Description,Amount\n01-12-2026,Test,10\n", "Row 2: enter a valid date"),
            ("Date,Description,Amount\n2026-12-01,,10\n", "Row 2: enter a description"),
            ("Date,Description,Amount\n2026-12-01,Test,abc\n", "Row 2: "),
            ("Date,Description,Amount\n2026-12-01,Test,0\n", "Row 2: "),
            ("Date,Description,Amount\n2026-12-01,Test\n", "Row 2: expected a value"),
            (
                "Date,Description,Amount\n2026-12-01,Test,10\n2026-12-02," + "x" * 121 + ",5\n",
                "Row 3: the description is too long",
            ),
        ]
        for text, expected in cases:
            with self.assertRaises(ValidationError, msg=text) as error:
                self.bank.import_transactions_csv(self.user.id, self.ron.id, text)
            self.assertIn(expected, str(error.exception))
        self.assertEqual(self.bank.get_account(self.user.id, self.ron.id).balance_cents, 10000)
        rows = self.bank.list_transactions(self.user.id, self.ron.id)
        self.assertEqual([row.kind for row in rows], ["deposit"])

    def test_not_enough_money_rolls_back_the_whole_file(self):
        self.bank.deposit(self.user.id, self.ron.id, "100")
        text = "Date,Description,Amount\n2026-12-01,Salary,500\n2026-12-02,Rent,-650\n"
        with self.assertRaises(InsufficientFundsError) as error:
            self.bank.import_transactions_csv(self.user.id, self.ron.id, text)
        self.assertIn("Row 3", str(error.exception))
        self.assertEqual(self.bank.get_account(self.user.id, self.ron.id).balance_cents, 10000)
        self.assertEqual(len(self.bank.list_transactions(self.user.id, self.ron.id)), 1)

    def test_import_keeps_account_currency(self):
        text = "Date,Description,Amount\n2026-12-01,Salary,50\n"
        self.bank.import_transactions_csv(self.user.id, self.eur.id, text)
        self.assertEqual(self.bank.get_account(self.user.id, self.eur.id).formatted_balance, "50.00 EUR")


class MonthlySummaryTests(BankServiceTestCase):
    def setUp(self):
        super().setUp()
        self.user = self.register()
        self.ron = self.current_account(self.user)
        self.eur = self.bank.open_account(self.user.id, "Savings", "EUR")

    def test_empty_month(self):
        self.assertEqual(self.bank.monthly_summary(self.user.id, 2026, 5), [])

    def test_summary_groups_by_currency(self):
        # Imported rows let the test choose the exact month.
        self.bank.import_transactions_csv(
            self.user.id, self.ron.id,
            "Date,Description,Amount\n2026-11-01,Salary,1000\n2026-11-02,Rent,-300\n"
            "2026-11-03,Food,-50.25\n",
        )
        self.bank.import_transactions_csv(
            self.user.id, self.eur.id,
            "Date,Description,Amount\n2026-11-05,Bonus,80\n2026-11-06,Books,-20\n",
        )
        self.bank.import_transactions_csv(
            self.user.id, self.ron.id,
            "Date,Description,Amount\n2026-10-31,Old,999\n",
        )
        rows = self.bank.monthly_summary(self.user.id, 2026, 11)
        self.assertEqual([row.currency for row in rows], ["EUR", "RON"])
        eur, ron = rows
        self.assertEqual(eur.money_in_cents, 8000)
        self.assertEqual(eur.money_out_cents, 2000)
        self.assertEqual(eur.net_cents, 6000)
        self.assertEqual(eur.count, 2)
        self.assertEqual(eur.formatted_in, "80.00 EUR")
        self.assertEqual(eur.formatted_out, "-20.00 EUR")
        self.assertEqual(eur.formatted_net, "60.00 EUR")
        self.assertEqual(ron.money_in_cents, 100000)
        self.assertEqual(ron.money_out_cents, 35025)
        self.assertEqual(ron.net_cents, 64975)
        self.assertEqual(ron.count, 3)
        self.assertEqual(ron.formatted_in, "1,000.00 RON")
        self.assertEqual(ron.formatted_out, "-350.25 RON")
        self.assertEqual(ron.formatted_net, "649.75 RON")
        # October has only its own row.
        october = self.bank.monthly_summary(self.user.id, 2026, 10)
        self.assertEqual(len(october), 1)
        self.assertEqual(october[0].count, 1)
        self.assertEqual(october[0].formatted_net, "999.00 RON")

    def test_other_users_are_not_included(self):
        other = self.register(email="other@example.com", cnp="9999999999999")
        other_account = self.current_account(other)
        self.bank.import_transactions_csv(
            other.id, other_account.id, "Date,Description,Amount\n2026-11-01,Test,10\n"
        )
        self.assertEqual(self.bank.monthly_summary(self.user.id, 2026, 11), [])

    def test_negative_net_and_bad_month(self):
        self.bank.import_transactions_csv(
            self.user.id, self.ron.id, "Date,Description,Amount\n2026-10-01,Start,200\n"
        )
        self.bank.import_transactions_csv(
            self.user.id, self.ron.id, "Date,Description,Amount\n2026-11-01,Only out,-50\n"
        )
        row = self.bank.monthly_summary(self.user.id, 2026, 11)[0]
        self.assertEqual(row.formatted_net, "-50.00 RON")
        self.assertEqual(row.formatted_in, "0.00 RON")
        with self.assertRaises(ValidationError):
            self.bank.monthly_summary(self.user.id, 2026, 13)


class MigrationTests(unittest.TestCase):
    def test_old_accounts_table_gets_interest_date(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "old.db"
            conn = sqlite3.connect(str(path))
            conn.executescript(
                """CREATE TABLE users (
                       id INTEGER PRIMARY KEY AUTOINCREMENT, first_name TEXT NOT NULL,
                       last_name TEXT NOT NULL, cnp TEXT NOT NULL UNIQUE, phone TEXT NOT NULL,
                       email TEXT NOT NULL UNIQUE COLLATE NOCASE, password_hash TEXT NOT NULL,
                       created_at TEXT NOT NULL);
                   CREATE TABLE accounts (
                       id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
                       account_number TEXT NOT NULL UNIQUE, account_type TEXT NOT NULL,
                       currency TEXT NOT NULL DEFAULT 'RON', balance_cents INTEGER NOT NULL DEFAULT 0,
                       created_at TEXT NOT NULL);
                   INSERT INTO users (first_name, last_name, cnp, phone, email, password_hash, created_at)
                       VALUES ('Ana', 'Popescu', '1234567890123', '0712345678', 'ana@example.com', 'x', '2026-01-15T10:00:00');
                   INSERT INTO accounts (user_id, account_number, account_type, currency, balance_cents, created_at)
                       VALUES (1, '4012345678901234', 'Current', 'RON', 5000, '2026-01-15T10:00:00');"""
            )
            conn.close()
            db = DatabaseManager(path)
            try:
                row = db._conn.execute("SELECT last_interest_date FROM accounts").fetchone()
                self.assertEqual(row["last_interest_date"], "2026-01-15")
                bank = BankService(db)
                self.assertEqual(bank.get_account(1, 1).last_interest_date, "2026-01-15")
                # One full month after the backfilled date pays interest on the old balance.
                credited = bank.apply_account_interest(1, today=date(2026, 2, 15))
                self.assertEqual(credited[0]["interest_cents"], 2)  # 50.00 RON * 0.50% / 12
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()
