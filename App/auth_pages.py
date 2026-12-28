"""Login and registration pages shown before the user enters the bank."""

from PyQt6.QtWidgets import QDialog, QFrame, QHBoxLayout, QLineEdit, QVBoxLayout, QWidget

from Core.email_delivery import email_settings_from_env, send_recovery_code
from Core.errors import BankError
from Custom.custom_classes import DigitOnlyLineEdit
from .widgets import (
    Banner,
    Field,
    link_button,
    make_brand_mark,
    make_label,
    primary_button,
    secondary_button,
)

_FROM_ENV = object()


def _deliverer_from_env():
    """Return a function that sends the code by email, or None when email is not set up."""
    settings = email_settings_from_env()
    if not settings.configured:
        return None
    return lambda to_email, code: send_recovery_code(settings, to_email, code)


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
        forgot_row = QHBoxLayout()
        forgot_row.addStretch(1)
        forgot_row.addWidget(link_button("Forgot password?", self._open_reset))
        layout.addLayout(forgot_row)
        layout.addSpacing(10)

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
        layout.addSpacing(14)

        theme_row = QHBoxLayout()
        theme_row.addStretch(1)
        self.theme_button = link_button("Dark mode", self._app.toggle_theme)
        self.theme_button.setToolTip("Switch between light and dark (Ctrl+Shift+M)")
        theme_row.addWidget(self.theme_button)
        theme_row.addStretch(1)
        layout.addLayout(theme_row)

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

    def _open_reset(self) -> None:
        dialog = ResetPasswordDialog(self, self._app.service, self.email.text().strip())
        if dialog.exec():
            self._app.show_login(
                email=self.email.text().strip(),
                message="Your password was reset. Log in with your new password.",
                state="success",
            )

class ResetPasswordDialog(QDialog):
    """Two-step password reset with a one-time recovery code.

    When SMTP settings are present in the environment, the code is sent by
    email. Otherwise the code is shown in the dialog. The database stores only
    a hash of the code. `deliver_code` is for tests: a callable
    (to_email, code) that sends the email, or None to show the code on screen.
    """

    def __init__(self, parent, service, email: str = "", deliver_code=_FROM_ENV):
        super().__init__(parent)
        self._service = service
        self._deliver_code = _deliverer_from_env() if deliver_code is _FROM_ENV else deliver_code

        self.setObjectName("Dialog")
        self.setWindowTitle("Reset password")
        self.setModal(True)
        self.setFixedWidth(430)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 22, 26, 22)
        layout.setSpacing(10)

        layout.addWidget(make_label("Reset your password", "DialogTitle"))
        layout.addWidget(
            make_label(
                "Enter your email to create a one-time recovery code. The code is valid for "
                "24 hours and is sent by email when email delivery is set up.",
                "HintLabel",
                wrap=True,
            )
        )

        self.email = QLineEdit(email)
        self.email.setPlaceholderText("name@example.com")
        layout.addWidget(Field("Email", self.email))

        send_row = QHBoxLayout()
        send_row.addStretch(1)
        send_row.addWidget(secondary_button("Send code", self._send_code))
        layout.addLayout(send_row)

        self.banner = Banner()
        layout.addWidget(self.banner)

        self.code = QLineEdit()
        self.code.setPlaceholderText("Recovery code")
        layout.addWidget(Field("Recovery code", self.code))

        self.new_password = QLineEdit()
        self.new_password.setPlaceholderText("At least 8 characters")
        self.new_password.setEchoMode(QLineEdit.EchoMode.Password)
        layout.addWidget(Field("New password", self.new_password))

        self.confirm_password = QLineEdit()
        self.confirm_password.setPlaceholderText("Repeat the new password")
        self.confirm_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.confirm_password.returnPressed.connect(self._reset)
        layout.addWidget(Field("Confirm new password", self.confirm_password))

        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        buttons.addStretch(1)
        buttons.addWidget(secondary_button("Cancel", self.reject))
        buttons.addWidget(primary_button("Reset password", self._reset))
        layout.addLayout(buttons)

    def _send_code(self) -> None:
        self.banner.clear()
        email = self.email.text().strip()
        code = self._service.generate_recovery_code(email)
        if code is None:
            self.banner.show_message(
                "If an account exists for this email, a recovery code was created.",
                "info",
            )
            return
        if self._deliver_code is None:
            self.banner.show_message(
                f"Recovery code (shown here because email delivery is not set up): {code}",
                "info",
            )
            return
        try:
            self._deliver_code(email, code)
        except BankError as error:
            self.banner.show_message(
                f"{error} Recovery code (shown here instead): {code}", "error"
            )
            return
        self.banner.show_message(
            "If an account exists for this email, a recovery code was sent by email. "
            "The code is valid for 24 hours.",
            "info",
        )

    def _reset(self) -> None:
        self.banner.clear()
        try:
            self._service.reset_password_with_recovery_code(
                self.code.text(), self.new_password.text(), self.confirm_password.text()
            )
        except BankError as error:
            self.banner.show_message(str(error), "error")
            return
        self.accept()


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
        layout.addSpacing(14)

        theme_row = QHBoxLayout()
        theme_row.addStretch(1)
        self.theme_button = link_button("Dark mode", self._app.toggle_theme)
        self.theme_button.setToolTip("Switch between light and dark (Ctrl+Shift+M)")
        theme_row.addWidget(self.theme_button)
        theme_row.addStretch(1)
        layout.addLayout(theme_row)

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
        self.reset()
        self._app.login_succeeded(
            user, notice=f"Welcome, {user.first_name}! Your Current account is ready."
        )

    def reset(self) -> None:
        for field in (
            self.first_name, self.last_name, self.cnp, self.phone,
            self.email, self.password, self.confirm_password,
        ):
            field.clear()
        self.banner.clear()
        self.first_name.setFocus()
