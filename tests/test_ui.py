"""Offscreen interface tests: click the real buttons and check the result.

The tests use Qt's offscreen mode, so no window appears. They run with the
same discovery command as the other tests:

    python -m unittest discover -s tests -v
"""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.name == "nt" and os.path.isdir(r"C:\Windows\Fonts"):
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

from PyQt6.QtWidgets import QApplication, QMessageBox, QPushButton

from App.shell import AmountDialog
from App.user_application import STYLESHEET_PATH, UserApplication, load_stylesheet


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
        cls.app.setStyleSheet(load_stylesheet(STYLESHEET_PATH))

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.window = UserApplication(Path(self._tmp.name) / "ui_test.db")
        self.window.resize(1200, 780)
        self.window.show()
        self.app.processEvents()
        self.service = self.window.service
        self.shell = self.window.shell

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()
        self._tmp.cleanup()

    def click(self, root, text, startswith=False):
        button = _find_visible_button(root, text, startswith=startswith)
        button.click()
        self.app.processEvents()
        return button

    def nav_to(self, index):
        self.shell.nav_buttons[index].click()
        self.app.processEvents()

    def register_via_form(self, email="ion@example.com"):
        self.click(self.window.login_page, "Create an account")
        page = self.window.register_page
        page.first_name.setText("Ion")
        page.last_name.setText("Vasile")
        page.cnp.setText("1900101123456")
        page.phone.setText("0744555666")
        page.email.setText(email)
        page.password.setText("secret12")
        page.confirm_password.setText("secret12")
        self.click(page, "Create account")
        return self.shell.user


class AuthButtonTests(OffscreenUITestCase):
    def test_auth_links_switch_between_login_and_register(self):
        self.click(self.window.login_page, "Create an account")
        self.assertIs(self.window.auth_stack.currentWidget(), self.window.register_page)

        # Regression: this link passed the click flag into show_login(email=...).
        self.click(self.window.register_page, "Log in")
        self.assertIs(self.window.auth_stack.currentWidget(), self.window.login_page)

        self.click(self.window.login_page, "Create an account")
        self.assertIs(self.window.auth_stack.currentWidget(), self.window.register_page)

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
        page = self.window.register_page
        page.first_name.setText("Ion")
        page.last_name.setText("Vasile")
        page.cnp.setText("1900101123456")
        page.phone.setText("0744555666")
        page.email.setText("ion@example.com")
        page.password.setText("secret12")
        page.confirm_password.setText("secret12")
        self.click(page, "Create account")
        self.assertIs(self.window.auth_stack.currentWidget(), page)
        self.assertIn("already exists", page.banner.text())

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
        self.assertIn("New savings account opened", self.shell.accounts_page.banner.text())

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


class AmountDialogButtonTests(OffscreenUITestCase):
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
