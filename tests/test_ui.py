"""Offscreen interface tests: click the real buttons and check the result.

The tests use Qt's offscreen mode, so no window appears. They run with the
same discovery command as the other tests:

    python -m unittest discover -s tests -v
"""

import os
import tempfile
import unittest
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.name == "nt" and os.path.isdir(r"C:\Windows\Fonts"):
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

from PyQt6.QtCore import QCoreApplication, QEvent
from PyQt6.QtWidgets import QApplication, QLabel, QMessageBox, QPushButton

from App.auth_pages import ResetPasswordDialog
from App.shell import AmountDialog
from App.theme import PALETTES
from App.user_application import UserApplication
from Core.bank_service import add_months
from Core.errors import ValidationError


def _find_visible_button(root, text, startswith=False):
    for button in root.findChildren(QPushButton):
        if not button.isVisible():
            continue
        if button.text() == text or (startswith and button.text().startswith(text)):
            return button
    raise AssertionError(f"Button {text!r} is not visible")


class OffscreenUITestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.window = UserApplication(Path(self._tmp.name) / "ui_test.db", theme="light")
        self.window.resize(1200, 780)
        self.window.show()
        self.app.processEvents()
        self.service = self.window.service
        self.shell = self.window.shell

    def tearDown(self):
        self.close_window(self.window)
        self._tmp.cleanup()

    def close_window(self, window):
        # Force Qt to destroy the widgets now. Old windows would otherwise keep
        # re-polishing when a later test changes the application stylesheet.
        window.close()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()

    def click(self, root, text, startswith=False):
        button = _find_visible_button(root, text, startswith=startswith)
        button.click()
        self.app.processEvents()
        return button

    def nav_to(self, index):
        self.shell.nav_buttons[index].click()
        self.app.processEvents()

    def fill_register_form(self, email="ion@example.com"):
        page = self.window.register_page
        page.first_name.setText("Ion")
        page.last_name.setText("Vasile")
        page.cnp.setText("1900101123456")
        page.phone.setText("0744555666")
        page.email.setText(email)
        page.password.setText("secret12")
        page.confirm_password.setText("secret12")
        return page

    def register_via_form(self, email="ion@example.com"):
        self.click(self.window.login_page, "Create an account")
        page = self.fill_register_form(email)
        self.click(page, "Create account")
        return self.shell.user


class AuthButtonTests(OffscreenUITestCase):
    def test_auth_links_switch_between_login_and_register(self):
        self.click(self.window.login_page, "Create an account")
        self.assertIs(self.window.auth_stack.currentWidget(), self.window.register_page)

        # Regression: this link passed the click flag into show_login(email=...).
        self.click(self.window.register_page, "Log in")
        self.assertIs(self.window.auth_stack.currentWidget(), self.window.login_page)

    def test_register_button_logs_in_and_shows_welcome(self):
        user = self.register_via_form()
        self.assertIs(self.window.stack.currentWidget(), self.shell)
        self.assertEqual(user.full_name, "Ion Vasile")
        self.assertEqual(len(self.service.get_accounts(user.id)), 1)
        banner = self.shell.overview_page.banner
        self.assertTrue(banner.isVisible())
        self.assertIn("Welcome, Ion!", banner.text())

    def test_duplicate_registration_shows_error(self):
        self.register_via_form()
        self.click(self.shell, "Log out")
        self.click(self.window.login_page, "Create an account")
        page = self.fill_register_form()
        self.click(page, "Create account")
        self.assertIs(self.window.auth_stack.currentWidget(), page)
        self.assertIn("already exists", page.banner.text())

    def test_forgot_password_link_opens_the_reset_dialog(self):
        with mock.patch("App.auth_pages.ResetPasswordDialog.exec", return_value=0):
            self.click(self.window.login_page, "Forgot password?")
        self.assertIs(self.window.auth_stack.currentWidget(), self.window.login_page)

    def test_logout_button_and_login_button(self):
        self.register_via_form()
        self.click(self.shell, "Log out")
        self.assertIs(self.window.stack.currentWidget(), self.window.auth_stack)
        self.assertIn("logged out", self.window.login_page.banner.text())

        self.window.login_page.email.setText("ion@example.com")
        self.window.login_page.password.setText("wrong1234")
        self.click(self.window.login_page, "Log in")
        self.assertIn("incorrect", self.window.login_page.banner.text())

        self.window.login_page.password.setText("secret12")
        self.click(self.window.login_page, "Log in")
        self.assertIs(self.window.stack.currentWidget(), self.shell)


class ShellButtonTests(OffscreenUITestCase):
    def test_sidebar_navigation_buttons(self):
        self.register_via_form()
        for index in range(len(self.shell.nav_buttons)):
            self.nav_to(index)
            self.assertEqual(self.shell.pages.currentIndex(), index)
            self.assertTrue(self.shell.nav_buttons[index].isChecked())

    def test_overview_quick_actions_and_links(self):
        self.register_via_form()
        self.click(self.shell.overview_page, "Send money")
        self.assertEqual(self.shell.pages.currentIndex(), 2)

        self.nav_to(0)
        self.click(self.shell.overview_page, "Manage")
        self.assertEqual(self.shell.pages.currentIndex(), 1)

        self.nav_to(0)
        self.click(self.shell.overview_page, "See all")
        self.assertEqual(self.shell.pages.currentIndex(), 4)

        self.nav_to(0)
        self.click(self.shell.overview_page, "Open term deposit")
        self.assertEqual(self.shell.pages.currentIndex(), 3)

    def test_accounts_button_opens_savings_account(self):
        user = self.register_via_form()
        self.nav_to(1)
        self.click(self.shell.accounts_page, "+ Savings account")
        accounts = self.service.get_accounts(user.id)
        self.assertEqual([a.account_type for a in accounts], ["Current", "Savings"])
        self.assertIn("savings account (RON) opened", self.shell.accounts_page.banner.text())

    def test_overview_converts_currencies_to_ron(self):
        user = self.register_via_form()
        ron = self.service.get_accounts(user.id)[0]
        eur = self.service.open_account(user.id, "Savings", "EUR")
        self.service.deposit(user.id, ron.id, "500")
        self.service.deposit(user.id, eur.id, "100")
        self.nav_to(0)
        overview = self.shell.overview_page
        # 500 RON + 100 EUR * 4.9636 = 996.36 RON
        self.assertEqual(overview.total_value.text(), "996.36 RON")
        self.assertEqual(overview.available_value.text(), "996.36 RON")
        self.assertEqual(overview.locked_value.text(), "0.00 RON")

    def test_transfer_converts_currency_and_shows_preview(self):
        user = self.register_via_form()
        ron = self.service.get_accounts(user.id)[0]
        eur = self.service.open_account(user.id, "Savings", "EUR")
        self.service.deposit(user.id, ron.id, "1000")
        self.nav_to(2)
        transfer = self.shell.transfer_page
        self.assertEqual(transfer._amount_field.label_widget.text(), "Amount (RON)")
        self.click(transfer, "Savings", startswith=True)
        transfer.amount.setText("100")
        self.assertIn("1 RON = 0.2015 EUR", transfer.conversion_label.text())
        self.click(transfer, "Send money")
        self.assertIn("Sent 100.00 RON", transfer.banner.text())
        self.assertIn("receiver gets 20.15 EUR", transfer.banner.text())
        self.assertEqual(self.service.get_account(user.id, eur.id).balance_cents, 2015)
        self.assertEqual(self.service.get_account(user.id, ron.id).balance_cents, 90000)

    def test_scheduled_transfer_buttons_and_auto_execute(self):
        user = self.register_via_form()
        current = self.service.get_accounts(user.id)[0]
        savings = self.service.open_account(user.id, "Savings")
        self.service.deposit(user.id, current.id, "500")
        self.nav_to(2)
        transfer = self.shell.transfer_page
        self.click(transfer, "Savings", startswith=True)
        transfer.amount.setText("100")
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        transfer.schedule_edit.setText(tomorrow)
        self.click(transfer, "Send money")
        self.assertIn(f"scheduled for {tomorrow}", transfer.banner.text())
        # The money is set aside at once.
        self.assertEqual(self.service.get_account(user.id, current.id).balance_cents, 40000)
        items = self.service.list_scheduled_transfers(user.id)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["status"], "pending")

        self.click(transfer, "Cancel")
        self.assertIn("cancelled", transfer.banner.text())
        self.assertIn("returned to your account", transfer.banner.text())
        self.assertEqual(self.service.list_scheduled_transfers(user.id)[0]["status"], "cancelled")
        self.assertEqual(self.service.get_account(user.id, current.id).balance_cents, 50000)

        # Create one for tomorrow, move the date to today, then open a page:
        # the scheduled transfer must run automatically on refresh.
        schedule_id = self.service.create_scheduled_transfer(
            user.id, current.id, savings.account_number, "150", tomorrow, "rent"
        )
        with self.window.database.transaction() as conn:
            conn.execute(
                "UPDATE scheduled_transfers SET schedule_date = ? WHERE id = ?",
                (date.today().isoformat(), schedule_id),
            )
        self.nav_to(0)
        self.assertEqual(self.service.list_scheduled_transfers(user.id)[0]["status"], "executed")
        self.assertEqual(self.service.get_account(user.id, savings.id).balance_cents, 15000)
        self.assertEqual(self.service.get_account(user.id, current.id).balance_cents, 35000)
        self.assertIn("was executed", self.shell.overview_page.banner.text())

    def test_transfer_page_buttons(self):
        user = self.register_via_form()
        accounts = self.service.get_accounts(user.id)
        savings = self.service.open_account(user.id, "Savings")
        self.service.deposit(user.id, accounts[0].id, "500")

        self.nav_to(2)
        transfer = self.shell.transfer_page
        self.click(transfer, "Savings", startswith=True)
        self.assertEqual(transfer.to_edit.text().replace(" ", ""), savings.account_number)

        transfer.amount.setText("200")
        transfer.note.setText("rent")
        self.click(transfer, "Send money")
        self.assertIn("Sent 200.00 RON", transfer.banner.text())
        self.assertEqual(self.service.get_account(user.id, accounts[0].id).balance_cents, 30000)
        self.assertEqual(self.service.get_account(user.id, savings.id).balance_cents, 20000)

    def test_term_deposit_buttons_open_and_close_early(self):
        user = self.register_via_form()
        current = self.service.get_accounts(user.id)[0]
        self.service.deposit(user.id, current.id, "500")

        self.nav_to(3)
        deposits = self.shell.deposits_page
        deposits.amount.setText("150")
        deposits.term_box.setCurrentIndex(0)
        self.click(deposits, "Open term deposit")
        self.assertIn("Term deposit opened", deposits.banner.text())

        created = self.service.list_term_deposits(user.id)
        self.assertEqual(len(created), 1)
        self.assertEqual(created[0].principal_cents, 15000)

        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            self.click(deposits, "Close early")
        self.assertEqual(self.service.list_term_deposits(user.id)[0].status, "closed_early")
        self.assertIn("closed early", deposits.banner.text())

    def test_activity_export_button(self):
        user = self.register_via_form()
        account = self.service.get_accounts(user.id)[0]
        self.service.deposit(user.id, account.id, "100", "rent")
        self.nav_to(4)
        activity = self.shell.activity_page
        target = Path(self._tmp.name) / "export.csv"
        with mock.patch(
            "App.shell.QFileDialog.getSaveFileName",
            return_value=(str(target), "CSV files (*.csv)"),
        ):
            self.click(activity, "Export CSV")
        self.assertTrue(target.exists())
        text = target.read_text(encoding="utf-8")
        self.assertTrue(
            text.startswith("Date,Account,Account Type,Currency,Description,Amount,Balance")
        )
        self.assertIn("Cash deposit - rent", text)
        self.assertIn("exported", activity.banner.text())

    def test_profile_spending_limit_button(self):
        user = self.register_via_form()
        self.nav_to(5)
        profile = self.shell.profile_page
        profile.limit_edit.setText("abc")
        self.click(profile, "Update limit")
        self.assertIn("valid amount", profile.banner.text())

        profile.limit_edit.setText("0")
        self.click(profile, "Update limit")
        self.assertIn("0.00 RON", profile.banner.text())
        self.assertEqual(self.service.get_daily_spending(user.id)["limit_cents"], 0)

        profile.limit_edit.setText("2500")
        self.click(profile, "Update limit")
        self.assertIn("Daily spending limit updated to 2,500.00 RON", profile.banner.text())
        self.assertIn("2,500.00 RON", profile.spending_label.text())

    def test_profile_update_password_button(self):
        self.register_via_form()
        self.nav_to(5)
        profile = self.shell.profile_page
        profile.current_password.setText("secret12")
        profile.new_password.setText("newpass99")
        profile.confirm_password.setText("newpass99")
        self.click(profile, "Update password")
        self.assertIn("Password updated", profile.banner.text())

        self.click(self.shell, "Log out")
        self.window.login_page.email.setText("ion@example.com")
        self.window.login_page.password.setText("newpass99")
        self.click(self.window.login_page, "Log in")
        self.assertIs(self.window.stack.currentWidget(), self.shell)


class RecoveryDialogTests(OffscreenUITestCase):
    def test_reset_password_dialog_flow(self):
        self.register_via_form()
        self.click(self.shell, "Log out")
        dialog = ResetPasswordDialog(
            self.window.login_page, self.service, "ion@example.com", deliver_code=None
        )
        dialog.show()
        self.app.processEvents()
        try:
            self.click(dialog, "Send code")
            code = dialog.banner.text().rsplit(": ", 1)[-1]
            self.assertRegex(code, r"^[A-Za-z0-9_-]{16,}$")

            self.click(dialog, "Reset password")
            self.assertIn("Enter the recovery code", dialog.banner.text())

            dialog.code.setText(code)
            dialog.new_password.setText("newpass99")
            dialog.confirm_password.setText("newpass99")
            self.click(dialog, "Reset password")
            self.assertEqual(dialog.result(), dialog.DialogCode.Accepted)
        finally:
            dialog.close()

        self.window.login_page.email.setText("ion@example.com")
        self.window.login_page.password.setText("newpass99")
        self.click(self.window.login_page, "Log in")
        self.assertIs(self.window.stack.currentWidget(), self.shell)

    def test_unknown_email_shows_generic_message(self):
        dialog = ResetPasswordDialog(
            self.window.login_page, self.service, "nobody@example.com", deliver_code=None
        )
        dialog.show()
        self.app.processEvents()
        try:
            self.click(dialog, "Send code")
            self.assertIn("If an account exists", dialog.banner.text())
            self.assertNotIn("Recovery code", dialog.banner.text())
        finally:
            dialog.close()

    def test_code_can_be_sent_by_email(self):
        self.register_via_form()
        self.click(self.shell, "Log out")
        sent = {}

        def deliver(to_email, code):
            sent["to"] = to_email
            sent["code"] = code

        dialog = ResetPasswordDialog(
            self.window.login_page, self.service, "ion@example.com", deliver_code=deliver
        )
        dialog.show()
        self.app.processEvents()
        try:
            self.click(dialog, "Send code")
            self.assertEqual(sent["to"], "ion@example.com")
            self.assertRegex(sent["code"], r"^[A-Za-z0-9_-]{16,}$")
            self.assertIn("sent by email", dialog.banner.text())
            self.assertNotIn(sent["code"], dialog.banner.text())
            dialog.code.setText(sent["code"])
            dialog.new_password.setText("newpass99")
            dialog.confirm_password.setText("newpass99")
            self.click(dialog, "Reset password")
            self.assertEqual(dialog.result(), dialog.DialogCode.Accepted)
        finally:
            dialog.close()
        self.window.login_page.email.setText("ion@example.com")
        self.window.login_page.password.setText("newpass99")
        self.click(self.window.login_page, "Log in")
        self.assertIs(self.window.stack.currentWidget(), self.shell)

    def test_email_failure_shows_the_code_instead(self):
        self.register_via_form()
        self.click(self.shell, "Log out")

        def broken(to_email, code):
            raise ValidationError("The email server did not accept the message (bad login).")

        dialog = ResetPasswordDialog(
            self.window.login_page, self.service, "ion@example.com", deliver_code=broken
        )
        dialog.show()
        self.app.processEvents()
        try:
            self.click(dialog, "Send code")
            text = dialog.banner.text()
            self.assertIn("did not accept the message", text)
            self.assertIn("Recovery code (shown here instead): ", text)
            self.assertEqual(dialog.banner.property("state"), "error")
            self.assertRegex(text.rsplit(": ", 1)[-1], r"^[A-Za-z0-9_-]{16,}$")
        finally:
            dialog.close()

    def test_unknown_email_sends_no_email(self):
        called = []
        dialog = ResetPasswordDialog(
            self.window.login_page, self.service, "nobody@example.com",
            deliver_code=lambda to_email, code: called.append(to_email),
        )
        dialog.show()
        self.app.processEvents()
        try:
            self.click(dialog, "Send code")
            self.assertEqual(called, [])
            self.assertIn("If an account exists", dialog.banner.text())
            self.assertNotIn("Recovery code", dialog.banner.text())
        finally:
            dialog.close()


class ThemeTests(OffscreenUITestCase):
    def test_toggle_on_login_page_is_remembered(self):
        self.assertEqual(self.window.theme, "light")
        self.click(self.window.login_page, "Dark mode")
        self.assertEqual(self.window.theme, "dark")
        self.assertIn(PALETTES["dark"]["bg"], self.app.styleSheet())
        self.assertNotIn(PALETTES["light"]["bg"], self.app.styleSheet())
        self.assertEqual(self.window.login_page.theme_button.text(), "Light mode")
        self.assertEqual(self.window.register_page.theme_button.text(), "Light mode")
        self.assertEqual(self.window.database.get_setting("theme"), "dark")

        db_path = Path(self._tmp.name) / "ui_test.db"
        self.window.close()
        second = UserApplication(db_path)
        second.show()
        self.app.processEvents()
        try:
            self.assertEqual(second.theme, "dark")
            self.assertEqual(second.login_page.theme_button.text(), "Light mode")
        finally:
            self.close_window(second)

    def test_sidebar_toggle_switches_back_to_light(self):
        self.register_via_form()
        self.nav_to(4)
        self.click(self.shell, "Dark mode")
        self.assertEqual(self.window.theme, "dark")
        self.assertEqual(self.shell.theme_button.text(), "Light mode")
        self.assertIn(PALETTES["dark"]["bg"], self.app.styleSheet())

        self.click(self.shell, "Light mode")
        self.assertEqual(self.window.theme, "light")
        self.assertEqual(self.window.database.get_setting("theme"), "light")
        self.assertIn(PALETTES["light"]["bg"], self.app.styleSheet())


class NewFeatureButtonTests(OffscreenUITestCase):
    def test_accounts_page_shows_interest_rates(self):
        user = self.register_via_form()
        self.service.open_account(user.id, "Savings")
        self.nav_to(1)
        texts = [label.text() for label in self.shell.accounts_page.findChildren(QLabel)]
        self.assertIn("Earns 0.50% per year, paid monthly", texts)
        self.assertIn("Earns 2.00% per year, paid monthly", texts)

    def test_account_interest_is_paid_on_refresh(self):
        user = self.register_via_form()
        savings = self.service.open_account(user.id, "Savings")
        self.service.deposit(user.id, savings.id, "1200")
        old_date = add_months(date.today(), -1).isoformat()
        with self.window.database.transaction() as conn:
            conn.execute(
                "UPDATE accounts SET last_interest_date = ? WHERE id = ?", (old_date, savings.id)
            )
        self.nav_to(0)
        # 1200 * 2.00% / 12 = 2.00 RON
        self.assertEqual(self.service.get_account(user.id, savings.id).balance_cents, 120200)
        self.assertIn(
            "Interest of 2.00 RON was added to your savings account",
            self.shell.overview_page.banner.text(),
        )

    def test_refresh_rates_button_updates_preview(self):
        user = self.register_via_form()
        ron = self.service.get_accounts(user.id)[0]
        self.service.open_account(user.id, "Savings", "EUR")
        self.service.deposit(user.id, ron.id, "1000")
        self.service._rate_fetcher = lambda: (
            {"RON": Decimal("1"), "EUR": Decimal("0.2"), "USD": Decimal("0.25")}, "2026-12-28"
        )
        self.nav_to(2)
        transfer = self.shell.transfer_page
        self.click(transfer, "Savings", startswith=True)
        transfer.amount.setText("100")
        self.assertIn("1 RON = 0.2015 EUR", transfer.conversion_label.text())
        self.assertIn("Exchange rates updated on 27 Dec 2026", transfer.rates_label.text())

        self.click(transfer, "Refresh rates")
        self.assertIn("Live exchange rates updated for 28 Dec 2026", transfer.banner.text())
        self.assertIn("1 RON = 0.2000 EUR", transfer.conversion_label.text())
        self.assertIn("updated on 28 Dec 2026", transfer.rates_label.text())

    def test_refresh_rates_shows_an_error_when_offline(self):
        self.register_via_form()

        def broken():
            raise OSError("offline")

        self.service._rate_fetcher = broken
        self.nav_to(2)
        transfer = self.shell.transfer_page
        self.click(transfer, "Refresh rates")
        self.assertIn("Could not fetch live exchange rates", transfer.banner.text())
        self.assertEqual(transfer.banner.property("state"), "error")

    def test_activity_import_csv_button(self):
        user = self.register_via_form()
        account = self.service.get_accounts(user.id)[0]
        self.service.deposit(user.id, account.id, "100")
        source = Path(self._tmp.name) / "import.csv"
        source.write_text(
            "Date,Description,Amount\n2026-12-01,Salary,500\n2026-12-02,Rent,-120.50\n",
            encoding="utf-8",
        )
        self.nav_to(4)
        activity = self.shell.activity_page
        self.click(activity, "Import CSV")
        self.assertIn("Choose one account", activity.banner.text())

        activity.filter_box.setCurrentIndex(activity.filter_box.findData(account.id))
        self.app.processEvents()
        with mock.patch(
            "App.shell.QFileDialog.getOpenFileName",
            return_value=(str(source), "CSV files (*.csv)"),
        ):
            self.click(activity, "Import CSV")
        self.assertIn("Imported 2 transactions into your Current account", activity.banner.text())
        self.assertEqual(self.service.get_account(user.id, account.id).balance_cents, 47950)
        descriptions = [
            activity.table.item(row, 2).text() for row in range(activity.table.rowCount())
        ]
        self.assertIn("Imported: Salary", descriptions)

    def test_activity_import_bad_file_shows_error(self):
        user = self.register_via_form()
        account = self.service.get_accounts(user.id)[0]
        source = Path(self._tmp.name) / "bad.csv"
        source.write_text("Date,Description\n2026-12-01,Salary\n", encoding="utf-8")
        self.nav_to(4)
        activity = self.shell.activity_page
        activity.filter_box.setCurrentIndex(activity.filter_box.findData(account.id))
        self.app.processEvents()
        activity._import_csv_file(source)
        self.assertIn("Could not import the file", activity.banner.text())
        self.assertIn("header row", activity.banner.text())

    def test_activity_monthly_summary_follows_the_month_box(self):
        user = self.register_via_form()
        account = self.service.get_accounts(user.id)[0]
        self.service.deposit(user.id, account.id, "100")
        self.nav_to(4)
        activity = self.shell.activity_page
        index = activity.month_box.findData(f"{date.today().year:04d}-{date.today().month:02d}")
        self.assertGreaterEqual(index, 0)
        activity.month_box.setCurrentIndex(index)
        self.app.processEvents()
        texts = [label.text() for label in activity.findChildren(QLabel)]
        self.assertTrue(
            any("Money in 100.00 RON" in text and "(1 transaction)" in text for text in texts),
            texts,
        )

        # The first entry is 11 months ago and has no transactions.
        activity.month_box.setCurrentIndex(0)
        self.app.processEvents()
        texts = [label.text() for label in activity.findChildren(QLabel)]
        self.assertIn("No transactions in this month.", texts)


class ShortcutTests(OffscreenUITestCase):
    def test_page_shortcuts_switch_pages(self):
        self.register_via_form()
        for sequence, index in (
            ("Ctrl+2", 1), ("Ctrl+3", 2), ("Ctrl+4", 3),
            ("Ctrl+5", 4), ("Ctrl+6", 5), ("Ctrl+1", 0),
        ):
            shortcut = self.shell.shortcut_map[sequence]
            self.assertEqual(shortcut.key().toString(), sequence)
            shortcut.activated.emit()
            self.app.processEvents()
            self.assertEqual(self.shell.pages.currentIndex(), index)
            self.assertTrue(self.shell.nav_buttons[index].isChecked())

    def test_all_shortcuts_are_registered(self):
        self.register_via_form()
        self.assertEqual(
            set(self.shell.shortcut_map),
            {
                "Ctrl+1", "Ctrl+2", "Ctrl+3", "Ctrl+4", "Ctrl+5", "Ctrl+6",
                "Ctrl+D", "Ctrl+Shift+W", "Ctrl+E", "Ctrl+L",
            },
        )
        self.assertEqual(self.window.theme_shortcut.key().toString(), "Ctrl+Shift+M")
        self.assertIn("Ctrl+1", self.shell.nav_buttons[0].toolTip())

    def test_deposit_shortcut_opens_the_dialog(self):
        self.register_via_form()
        with mock.patch("App.shell.AmountDialog.exec", return_value=0) as dialog_exec:
            self.shell.shortcut_map["Ctrl+D"].activated.emit()
        dialog_exec.assert_called_once()

    def test_export_shortcut_opens_activity_and_the_save_dialog(self):
        user = self.register_via_form()
        account = self.service.get_accounts(user.id)[0]
        self.service.deposit(user.id, account.id, "100")
        self.nav_to(0)
        with mock.patch("App.shell.QFileDialog.getSaveFileName", return_value=("", "")):
            self.shell.shortcut_map["Ctrl+E"].activated.emit()
        self.assertEqual(self.shell.pages.currentIndex(), 4)

    def test_logout_shortcut_logs_out(self):
        self.register_via_form()
        self.shell.shortcut_map["Ctrl+L"].activated.emit()
        self.app.processEvents()
        self.assertIs(self.window.stack.currentWidget(), self.window.auth_stack)
        self.assertIn("logged out", self.window.login_page.banner.text())

    def test_theme_shortcut_works_on_the_login_page(self):
        self.assertEqual(self.window.theme, "light")
        self.window.theme_shortcut.activated.emit()
        self.app.processEvents()
        self.assertEqual(self.window.theme, "dark")
        self.window.theme_shortcut.activated.emit()
        self.app.processEvents()
        self.assertEqual(self.window.theme, "light")


class AmountDialogButtonTests(OffscreenUITestCase):
    def test_amount_label_shows_account_currency(self):
        user = self.register_via_form()
        ron = self.service.get_accounts(user.id)[0]
        eur = self.service.open_account(user.id, "Savings", "EUR")
        dialog = AmountDialog(
            self.shell.accounts_page, self.service, user.id, "deposit", [ron, eur], eur.id
        )
        dialog.show()
        self.app.processEvents()
        try:
            self.assertEqual(dialog._amount_field.label_widget.text(), "Amount (EUR)")
            self.assertEqual(dialog.available_label.text(), "Available balance: 0.00 EUR")
            dialog.account_box.setCurrentIndex(dialog.account_box.findData(ron.id))
            self.app.processEvents()
            self.assertEqual(dialog._amount_field.label_widget.text(), "Amount (RON)")
        finally:
            dialog.close()

    def test_deposit_dialog_buttons(self):
        user = self.register_via_form()
        current = self.service.get_accounts(user.id)[0]

        dialog = AmountDialog(self.shell.accounts_page, self.service, user.id, "deposit", [current], current.id)
        dialog.show()
        self.app.processEvents()
        try:
            self.click(dialog, "Deposit")
            self.assertIn("amount", dialog.banner.text().lower())
            self.assertEqual(dialog.result_text, "")

            dialog.amount.setText("abc")
            self.click(dialog, "Deposit")
            self.assertIn("valid amount", dialog.banner.text())

            self.click(dialog, "Cancel")
            self.assertEqual(dialog.result(), dialog.DialogCode.Rejected)
        finally:
            dialog.close()

        dialog = AmountDialog(self.shell.accounts_page, self.service, user.id, "deposit", [current], current.id)
        dialog.show()
        self.app.processEvents()
        try:
            dialog.amount.setText("250")
            self.click(dialog, "Deposit")
            self.assertEqual(dialog.result(), dialog.DialogCode.Accepted)
            self.assertIn("Deposited 250.00 RON", dialog.result_text)
        finally:
            dialog.close()
        self.assertEqual(self.service.get_account(user.id, current.id).balance_cents, 25000)


if __name__ == "__main__":
    unittest.main()
