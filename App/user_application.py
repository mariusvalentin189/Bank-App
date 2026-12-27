"""Application window: switches between the login pages and the bank shell."""

import sys
from pathlib import Path

from PyQt6.QtWidgets import QApplication, QMainWindow, QStackedWidget

from Core.bank_service import BankService
from Core.money import format_money
from Databases.database_manager import DatabaseManager
from .auth_pages import LoginPage, RegisterPage
from .shell import BankShell

PROJECT_ROOT = Path(__file__).resolve().parent.parent
STYLESHEET_PATH = PROJECT_ROOT / "Style" / "app_style.css"


class UserApplication(QMainWindow):
    def __init__(self, db_path=None):
        super().__init__()
        self.setWindowTitle("My Bank")
        self.setMinimumSize(1080, 700)
        self.resize(1200, 780)

        self.database = DatabaseManager(db_path)
        self.service = BankService(self.database)

        self.stack = QStackedWidget()
        self.auth_stack = QStackedWidget()
        self.login_page = LoginPage(self)
        self.register_page = RegisterPage(self)
        self.auth_stack.addWidget(self.login_page)
        self.auth_stack.addWidget(self.register_page)

        self.shell = BankShell(self.service, self.logout)
        self.stack.addWidget(self.auth_stack)
        self.stack.addWidget(self.shell)
        self.setCentralWidget(self.stack)

        self.show_login()

    def show_login(self, email: str = "", message: str | None = None, state: str = "info") -> None:
        self.login_page.reset(email=email, message=message, state=state)
        self.auth_stack.setCurrentWidget(self.login_page)
        self.stack.setCurrentWidget(self.auth_stack)

    def show_register(self) -> None:
        self.register_page.reset()
        self.auth_stack.setCurrentWidget(self.register_page)

    def login_succeeded(self, user, notice: str | None = None) -> None:
        settled = self.service.settle_term_deposits(user.id)
        messages = []
        if notice:
            messages.append(notice)
        if settled:
            total = sum(deposit.expected_payout_cents for deposit in settled)
            messages.append(
                f"A term deposit matured and {format_money(total)} was paid into your account."
            )
        self.shell.set_user(user, notice=(" ".join(messages), "success") if messages else None)
        self.stack.setCurrentWidget(self.shell)

    def logout(self) -> None:
        self.shell.clear_user()
        self.show_login(message="You have been logged out.", state="info")

    def closeEvent(self, event) -> None:
        self.database.close()
        super().closeEvent(event)


def open_app(db_path=None) -> None:
    app = QApplication(sys.argv)
    app.setStyleSheet(load_stylesheet(STYLESHEET_PATH))
    window = UserApplication(db_path)
    window.show()
    sys.exit(app.exec())


def load_stylesheet(path: str | Path = STYLESHEET_PATH) -> str:
    return Path(path).read_text(encoding="utf-8")
