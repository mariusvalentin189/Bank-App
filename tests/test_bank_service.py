import tempfile
import unittest
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from datetime import datetime

from Core.bank_service import MAX_ACCOUNTS_PER_USER, BankService, _csv_safe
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

    def test_create_and_list_does_not_move_money(self):
        schedule_id = self.bank.create_scheduled_transfer(
            self.ana.id, self.ana_ron.id, self.ana_eur.account_number, "100", self.tomorrow.isoformat(), "rent"
        )
        items = self.bank.list_scheduled_transfers(self.ana.id)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["id"], schedule_id)
        self.assertEqual(items[0]["status"], "pending")
        self.assertEqual(items[0]["amount_cents"], 10000)
        self.assertEqual(items[0]["from_currency"], "RON")
        self.assertEqual(items[0]["schedule_date"], self.tomorrow.isoformat())
        self.assertEqual(self.bank.get_account(self.ana.id, self.ana_ron.id).balance_cents, 100000)
        self.assertEqual(len(self.bank.list_transactions(self.ana.id)), 1)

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

    def test_executes_on_or_after_date(self):
        self.bank.create_scheduled_transfer(
            self.ana.id, self.ana_ron.id, self.bogdan_ron.account_number, "200", self.tomorrow.isoformat()
        )
        self.assertEqual(self.bank.execute_scheduled_transfers(self.ana.id, today=date.today()), [])
        self.assertEqual(self.bank.get_account(self.ana.id, self.ana_ron.id).balance_cents, 100000)

        executed = self.bank.execute_scheduled_transfers(self.ana.id, today=self.tomorrow)
        self.assertEqual(len(executed), 1)
        self.assertEqual(executed[0]["status"], "executed")
        self.assertEqual(self.bank.get_account(self.ana.id, self.ana_ron.id).balance_cents, 80000)
        self.assertEqual(self.bank.get_account(self.bogdan.id, self.bogdan_ron.id).balance_cents, 20000)
        self.assertEqual(self.bank.list_scheduled_transfers(self.ana.id)[0]["status"], "executed")
        latest = self.bank.list_transactions(self.ana.id)
        self.assertEqual(latest[0].kind, "transfer_out")
        self.assertIn("Scheduled transfer to", latest[0].description)

        self.assertEqual(self.bank.execute_scheduled_transfers(self.ana.id, today=self.tomorrow), [])
        self.assertEqual(self.bank.get_account(self.ana.id, self.ana_ron.id).balance_cents, 80000)

    def test_scheduled_transfer_converts_currency(self):
        self.bank.create_scheduled_transfer(
            self.ana.id, self.ana_ron.id, self.ana_eur.account_number, "100", self.tomorrow.isoformat()
        )
        self.bank.execute_scheduled_transfers(self.ana.id, today=self.tomorrow)
        self.assertEqual(self.bank.get_account(self.ana.id, self.ana_ron.id).balance_cents, 90000)
        self.assertEqual(self.bank.get_account(self.ana.id, self.ana_eur.id).balance_cents, 2015)

    def test_cancel(self):
        schedule_id = self.bank.create_scheduled_transfer(
            self.ana.id, self.ana_ron.id, self.bogdan_ron.account_number, "100", self.tomorrow.isoformat()
        )
        with self.assertRaises(NotFoundError):
            self.bank.cancel_scheduled_transfer(self.bogdan.id, schedule_id)
        self.bank.cancel_scheduled_transfer(self.ana.id, schedule_id)
        self.assertEqual(self.bank.list_scheduled_transfers(self.ana.id)[0]["status"], "cancelled")
        with self.assertRaises(ValidationError):
            self.bank.cancel_scheduled_transfer(self.ana.id, schedule_id)
        self.assertEqual(self.bank.execute_scheduled_transfers(self.ana.id, today=self.tomorrow), [])
        self.assertEqual(self.bank.get_account(self.ana.id, self.ana_ron.id).balance_cents, 100000)

    def test_fails_without_money_and_keeps_daily_limit(self):
        self.bank.create_scheduled_transfer(
            self.ana.id, self.ana_ron.id, self.bogdan_ron.account_number, "800", self.tomorrow.isoformat()
        )
        self.bank.withdraw(self.ana.id, self.ana_ron.id, "600")  # balance 400, spent 600
        self.assertEqual(self.bank.execute_scheduled_transfers(self.ana.id, today=self.tomorrow), [])
        self.assertEqual(self.bank.list_scheduled_transfers(self.ana.id)[0]["status"], "failed")
        self.assertEqual(self.bank.get_account(self.ana.id, self.ana_ron.id).balance_cents, 40000)
        self.assertEqual(self.bank.get_account(self.bogdan.id, self.bogdan_ron.id).balance_cents, 0)
        # The failed transfer must not use up the daily limit.
        self.assertEqual(self.bank.get_daily_spending(self.ana.id)["spent_cents"], 60000)
        self.assertEqual(len(self.bank.list_transactions(self.ana.id)), 2)

    def test_fails_when_daily_limit_is_not_enough(self):
        self.bank.set_daily_spend_limit(self.ana.id, 50000)  # 500.00 RON
        self.bank.create_scheduled_transfer(
            self.ana.id, self.ana_ron.id, self.bogdan_ron.account_number, "600", self.tomorrow.isoformat()
        )
        self.bank.execute_scheduled_transfers(self.ana.id, today=self.tomorrow)
        self.assertEqual(self.bank.list_scheduled_transfers(self.ana.id)[0]["status"], "failed")
        self.assertEqual(self.bank.get_account(self.ana.id, self.ana_ron.id).balance_cents, 100000)

    def test_fails_when_target_account_is_gone(self):
        self.bank.create_scheduled_transfer(
            self.ana.id, self.ana_ron.id, self.bogdan_ron.account_number, "100", self.tomorrow.isoformat()
        )
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM accounts WHERE id = ?", (self.bogdan_ron.id,))
        self.bank.execute_scheduled_transfers(self.ana.id, today=self.tomorrow)
        self.assertEqual(self.bank.list_scheduled_transfers(self.ana.id)[0]["status"], "failed")
        self.assertEqual(self.bank.get_daily_spending(self.ana.id)["spent_cents"], 0)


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


if __name__ == "__main__":
    unittest.main()
