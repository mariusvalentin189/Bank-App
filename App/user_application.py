"""Application window: switches between the login pages and the bank shell."""

import sys

from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import QApplication, QMainWindow, QStackedWidget

from Core.bank_service import BankService
from Databases.database_manager import DatabaseManager
from .auth_pages import LoginPage, RegisterPage
from .shell import BankShell
from .theme import DEFAULT_THEME, THEMES, load_stylesheet, toggle_label

THEME_SETTING = "theme"


class UserApplication(QMainWindow):
    def __init__(self, db_path=None, theme: str | None = None):
        super().__init__()
        self.setWindowTitle("My Bank")
        self.setMinimumSize(1080, 700)
        self.resize(1200, 780)

        self.database = DatabaseManager(db_path)
        self.service = BankService(self.database)
        saved = theme or self.database.get_setting(THEME_SETTING, DEFAULT_THEME)
        self.theme = saved if saved in THEMES else DEFAULT_THEME

        self.stack = QStackedWidget()
        self.auth_stack = QStackedWidget()
        self.login_page = LoginPage(self)
        self.register_page = RegisterPage(self)
        self.auth_stack.addWidget(self.login_page)
        self.auth_stack.addWidget(self.register_page)

        self.shell = BankShell(self.service, self.logout, self.toggle_theme)
        self.stack.addWidget(self.auth_stack)
        self.stack.addWidget(self.shell)
        self.setCentralWidget(self.stack)

        # Works on every page, including the login and register pages.
        self.theme_shortcut = QShortcut(QKeySequence("Ctrl+Shift+M"), self)
        self.theme_shortcut.activated.connect(self.toggle_theme)

        self._apply_theme()
        self.show_login()

    def _apply_theme(self) -> None:
        app = QApplication.instance()
        # Re-applying the stylesheet is slow, so only do it when the theme changed.
        if app is not None and app.property("bank_theme") != self.theme:
            app.setStyleSheet(load_stylesheet(self.theme))
            app.setProperty("bank_theme", self.theme)
        label = toggle_label(self.theme)
        self.login_page.theme_button.setText(label)
        self.register_page.theme_button.setText(label)
        self.shell.set_theme(self.theme, label)

    def toggle_theme(self) -> None:
        self.theme = "dark" if self.theme == "light" else "light"
        self.database.set_setting(THEME_SETTING, self.theme)
        self._apply_theme()

    def show_login(self, email: str = "", message: str | None = None, state: str = "info") -> None:
        self.login_page.reset(email=email, message=message, state=state)
        self.auth_stack.setCurrentWidget(self.login_page)
        self.stack.setCurrentWidget(self.auth_stack)

    def show_register(self) -> None:
        self.register_page.reset()
        self.auth_stack.setCurrentWidget(self.register_page)

    def login_succeeded(self, user, notice: str | None = None) -> None:
        self.shell.set_user(user, notice=notice)
        self.stack.setCurrentWidget(self.shell)

    def logout(self) -> None:
        self.shell.clear_user()
        self.show_login(message="You have been logged out.", state="info")

    def closeEvent(self, event) -> None:
        self.database.close()
        super().closeEvent(event)


def open_app(db_path=None) -> None:
    app = QApplication(sys.argv)
    window = UserApplication(db_path)
    window.show()
    sys.exit(app.exec())
