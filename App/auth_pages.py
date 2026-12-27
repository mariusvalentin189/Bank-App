"""Login and registration pages shown before the user enters the bank."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLineEdit, QVBoxLayout, QWidget

from Core.errors import BankError
from Custom.custom_classes import DigitOnlyLineEdit
from .widgets import (
    Banner,
    Field,
    link_button,
    make_brand_mark,
    make_label,
    primary_button,
)


def _brand_panel() -> QFrame:
    panel = QFrame()
    panel.setObjectName("AuthBrand")
    panel.setFixedWidth(420)
    layout = QVBoxLayout(panel)
    layout.setContentsMargins(44, 40, 44, 36)
    layout.setSpacing(0)

    brand_row = QHBoxLayout()
    brand_row.setSpacing(10)
    brand_row.addWidget(make_brand_mark(36))
    brand_row.addWidget(make_label("My Bank", "BrandName"))
    brand_row.addStretch()
    layout.addLayout(brand_row)

    layout.addStretch(2)
    layout.addWidget(make_label("Banking that\nfeels simple.", "AuthBig", wrap=True))
    layout.addSpacing(14)
    layout.addWidget(
        make_label(
            "Open accounts, move money, and grow your savings from one clean place.",
            "AuthText",
            wrap=True,
        )
    )
    layout.addSpacing(30)
    for line in (
        "Current and Savings accounts",
        "Instant transfers to any account",
        "Term deposits with fixed interest",
    ):
        layout.addWidget(make_label(f"  \u2022  {line}", "AuthFeature"))
        layout.addSpacing(10)

    layout.addStretch(3)
    layout.addWidget(make_label("Demo application - no real money is used.", "AuthFoot"))
    return panel


def _wrap_auth_page(form: QWidget) -> QWidget:
    page = QWidget()
    page.setObjectName("AuthPage")
    layout = QHBoxLayout(page)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)
    layout.addWidget(_brand_panel())

    form.setFixedWidth(380)
    right = QWidget()
    right_layout = QVBoxLayout(right)
    right_layout.setContentsMargins(40, 30, 40, 30)
    right_layout.setSpacing(0)
    right_layout.addStretch(1)
    center_row = QHBoxLayout()
    center_row.addStretch(1)
    center_row.addWidget(form)
    center_row.addStretch(1)
    right_layout.addLayout(center_row)
    right_layout.addStretch(1)

    layout.addWidget(right, 1)
    return page


class LoginPage(QWidget):
    def __init__(self, app):
        super().__init__()
        self._app = app
        self.setObjectName("AuthPage")

        form = QWidget()
        layout = QVBoxLayout(form)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        layout.addWidget(make_label("Welcome back", "AuthHeading"))
        layout.addSpacing(4)
        layout.addWidget(make_label("Log in to your online banking.", "AuthSub"))
        layout.addSpacing(24)

        self.email = QLineEdit()
        self.email.setPlaceholderText("name@example.com")
        self.email.returnPressed.connect(self._login)
        layout.addWidget(Field("Email", self.email))
        layout.addSpacing(12)

        self.password = QLineEdit()
        self.password.setPlaceholderText("Your password")
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.password.returnPressed.connect(self._login)
        layout.addWidget(Field("Password", self.password))
        layout.addSpacing(16)

        self.banner = Banner()
        layout.addWidget(self.banner)
        layout.addSpacing(8)

        layout.addWidget(primary_button("Log in", self._login))
        layout.addSpacing(18)

        footer = QHBoxLayout()
        footer.setSpacing(2)
        footer.addStretch(1)
        footer.addWidget(make_label("New to My Bank?", "MutedText"))
        footer.addWidget(link_button("Create an account", lambda: self._app.show_register()))
        footer.addStretch(1)
        layout.addLayout(footer)

        wrapper = _wrap_auth_page(form)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(wrapper)

    def _login(self) -> None:
        self.banner.clear()
        try:
            user = self._app.service.authenticate(self.email.text(), self.password.text())
        except BankError as error:
            self.banner.show_message(str(error), "error")
            return
        self.password.clear()
        self._app.login_succeeded(user)

    def reset(self, email: str = "", message: str | None = None, state: str = "info") -> None:
        self.email.setText(email)
        self.password.clear()
        if message:
            self.banner.show_message(message, state)
        else:
            self.banner.clear()
        if email:
            self.password.setFocus()
        else:
            self.email.setFocus()

    def reset_form(self) -> None:
        self.email.clear()
        self.password.clear()
        self.banner.clear()


class RegisterPage(QWidget):
    def __init__(self, app):
        super().__init__()
        self._app = app
        self.setObjectName("AuthPage")

        form = QWidget()
        layout = QVBoxLayout(form)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        layout.addWidget(make_label("Create your account", "AuthHeading"))
        layout.addSpacing(4)
        layout.addWidget(make_label("Fill in your details. It takes less than a minute.", "AuthSub"))
        layout.addSpacing(20)

        self.first_name = QLineEdit()
        self.first_name.setPlaceholderText("Ana")
        self.last_name = QLineEdit()
        self.last_name.setPlaceholderText("Popescu")
        names_row = QHBoxLayout()
        names_row.setSpacing(12)
        names_row.addWidget(Field("First name", self.first_name), 1)
        names_row.addWidget(Field("Last name", self.last_name), 1)
        layout.addLayout(names_row)
        layout.addSpacing(10)

        self.cnp = DigitOnlyLineEdit()
        self.cnp.setMaxLength(13)
        self.cnp.setPlaceholderText("13 digits")
        layout.addWidget(Field("Personal identification number (CNP)", self.cnp))
        layout.addSpacing(10)

        self.phone = DigitOnlyLineEdit()
        self.phone.setMaxLength(10)
        self.phone.setPlaceholderText("07xx xxx xxx")
        layout.addWidget(Field("Phone number", self.phone))
        layout.addSpacing(10)

        self.email = QLineEdit()
        self.email.setPlaceholderText("name@example.com")
        layout.addWidget(Field("Email", self.email))
        layout.addSpacing(10)

        self.password = QLineEdit()
        self.password.setPlaceholderText("At least 8 characters")
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.confirm_password = QLineEdit()
        self.confirm_password.setPlaceholderText("Repeat the password")
        self.confirm_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.confirm_password.returnPressed.connect(self._register)
        passwords_row = QHBoxLayout()
        passwords_row.setSpacing(12)
        passwords_row.addWidget(Field("Password", self.password), 1)
        passwords_row.addWidget(Field("Confirm password", self.confirm_password), 1)
        layout.addLayout(passwords_row)
        layout.addSpacing(6)
        layout.addWidget(make_label("Use at least 8 characters, with at least one letter and one digit.", "HintLabel"))
        layout.addSpacing(10)

        self.banner = Banner()
        layout.addWidget(self.banner)
        layout.addSpacing(8)

        layout.addWidget(primary_button("Create account", self._register))
        layout.addSpacing(14)

        footer = QHBoxLayout()
        footer.setSpacing(2)
        footer.addStretch(1)
        footer.addWidget(make_label("Already have an account?", "MutedText"))
        footer.addWidget(link_button("Log in", lambda: self._app.show_login()))
        footer.addStretch(1)
        layout.addLayout(footer)

        wrapper = _wrap_auth_page(form)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(wrapper)

    def _register(self) -> None:
        self.banner.clear()
        try:
            user = self._app.service.register_user(
                self.first_name.text(),
                self.last_name.text(),
                self.cnp.text(),
                self.phone.text(),
                self.email.text(),
                self.password.text(),
                self.confirm_password.text(),
            )
        except BankError as error:
            self.banner.show_message(str(error), "error")
            return
        self.reset_form()
        self._app.login_succeeded(
            user, notice=f"Welcome, {user.first_name}! Your Current account is ready."
        )

    def reset_form(self) -> None:
        for field in (
            self.first_name, self.last_name, self.cnp, self.phone,
            self.email, self.password, self.confirm_password,
        ):
            field.clear()
        self.banner.clear()

    def reset(self) -> None:
        self.reset_form()
        self.first_name.setFocus()
