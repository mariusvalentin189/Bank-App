import tempfile
import unittest
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from Core.bank_service import MAX_ACCOUNTS_PER_USER, BankService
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
            self.bank.transfer(self.ana.id, self.ana_current.id, self.bogdan_current.account_number, "9999")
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
            self.bank.create_term_deposit(self.user.id, self.account.id, "100", 9, today=TODAY)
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


if __name__ == "__main__":
    unittest.main()
