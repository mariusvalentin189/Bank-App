"""Offscreen interface tests: click the real buttons and check the result.

The tests use Qt's offscreen mode, so no window appears. They run with the
same discovery command as the other tests:

    python -m unittest discover -s tests -v
"""

import os
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.name == "nt" and os.path.isdir(r"C:\Windows\Fonts"):
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

from PyQt6.QtCore import QCoreApplication, QEvent
from PyQt6.QtWidgets import QApplication, QMessageBox, QPushButton

from App.auth_pages import ResetPasswordDialog
from App.shell import AmountDialog
from App.theme import PALETTES
from App.user_application import UserApplication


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
        self.assertEqual(self.service.get_account(user.id, current.id).balance_cents, 50000)
        items = self.service.list_scheduled_transfers(user.id)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["status"], "pending")

        self.click(transfer, "Cancel")
        self.assertIn("cancelled", transfer.banner.text())
        self.assertEqual(self.service.list_scheduled_transfers(user.id)[0]["status"], "cancelled")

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
        dialog = ResetPasswordDialog(self.window.login_page, self.service, "ion@example.com")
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
        dialog = ResetPasswordDialog(self.window.login_page, self.service, "nobody@example.com")
        dialog.show()
        self.app.processEvents()
        try:
            self.click(dialog, "Send code")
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
