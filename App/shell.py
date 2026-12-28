"""The signed-in part of My Bank: sidebar plus all banking pages.

Keyboard shortcuts: Ctrl+1 to Ctrl+6 open the sidebar pages, Ctrl+D deposit,
Ctrl+Shift+W withdraw, Ctrl+E export Activity, and Ctrl+L log out.
"""

from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QBrush, QColor, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from Core.bank_service import add_months
from Core.errors import BankError
from Core.models import (
    ACCOUNT_TYPES,
    CURRENCIES,
    CURRENCY_LABELS,
    DEFAULT_CURRENCY,
    DepositProduct,
)
from Core.money import cents, format_money, from_cents, parse_amount
from Core.products import DEPOSIT_PRODUCTS, product_for
from .theme import PALETTES, toggle_label
from .widgets import (
    Banner,
    Card,
    Field,
    clear_layout,
    danger_button,
    link_button,
    make_badge,
    make_brand_mark,
    make_header,
    make_label,
    primary_button,
    secondary_button,
    separator,
    shorten,
    small_button,
)

NAV_ITEMS = ("Overview", "Accounts", "Send money", "Term deposits", "Activity", "Profile")
PAGE_OVERVIEW, PAGE_ACCOUNTS, PAGE_TRANSFER, PAGE_DEPOSITS, PAGE_ACTIVITY, PAGE_PROFILE = range(6)

_RIGHT = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
_CENTER = Qt.AlignmentFlag.AlignCenter


def _date_text(value: date) -> str:
    return value.strftime("%d %b %Y").lstrip("0")


def _account_line(account) -> str:
    return f"{account.type_label}  -  ...{account.last4}  ({account.formatted_balance})"


def _group_number(number: str) -> str:
    return " ".join(number[i:i + 4] for i in range(0, len(number), 4))


class AmountDialog(QDialog):
    """Dialog for depositing money into an account or withdrawing from it."""

    def __init__(self, parent, service, user_id, kind, accounts, account_id=None):
        super().__init__(parent)
        self._service = service
        self._user_id = user_id
        self._kind = kind
        self.result_text = ""
        deposit = kind == "deposit"
        title = "Deposit money" if deposit else "Withdraw money"

        self.setObjectName("Dialog")
        self.setWindowTitle(title)
        self.setModal(True)
        self.setFixedWidth(430)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 22, 26, 22)
        layout.setSpacing(0)

        layout.addWidget(make_label(title, "DialogTitle"))
        layout.addSpacing(4)
        layout.addWidget(
            make_label(
                "Add money to one of your accounts." if deposit else "Take money out of one of your accounts.",
                "HintLabel",
            )
        )
        layout.addSpacing(18)

        self.account_box = QComboBox()
        for account in accounts:
            self.account_box.addItem(_account_line(account), account.id)
        if account_id is not None:
            index = self.account_box.findData(account_id)
            if index >= 0:
                self.account_box.setCurrentIndex(index)
        self.account_box.currentIndexChanged.connect(self._update_available)
        layout.addWidget(Field("Account", self.account_box))
        layout.addSpacing(10)

        self.amount = QLineEdit()
        self.amount.setPlaceholderText("0.00")
        self._amount_field = Field("Amount", self.amount)
        layout.addWidget(self._amount_field)
        layout.addSpacing(10)

        self.note = QLineEdit()
        self.note.setPlaceholderText("Optional, for example: rent")
        layout.addWidget(Field("Note (optional)", self.note))
        layout.addSpacing(10)

        self.available_label = make_label("", "HintLabel")
        layout.addWidget(self.available_label)
        layout.addSpacing(10)

        self.banner = Banner()
        layout.addWidget(self.banner)
        layout.addSpacing(10)

        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        buttons.addStretch()
        buttons.addWidget(secondary_button("Cancel", self.reject))
        buttons.addWidget(primary_button("Deposit" if deposit else "Withdraw", self._confirm))
        layout.addLayout(buttons)

        self.amount.returnPressed.connect(self._confirm)
        self._update_available()

    def _update_available(self) -> None:
        account_id = self.account_box.currentData()
        try:
            account = self._service.get_account(self._user_id, account_id)
        except BankError:
            self.available_label.setText("")
            self._amount_field.label_widget.setText("Amount")
            return
        self._amount_field.label_widget.setText(f"Amount ({account.currency})")
        self.available_label.setText(f"Available balance: {account.formatted_balance}")

    def _confirm(self) -> None:
        self.banner.clear()
        account_id = self.account_box.currentData()
        amount_text = self.amount.text()
        deposit = self._kind == "deposit"
        try:
            if deposit:
                updated = self._service.deposit(self._user_id, account_id, amount_text, self.note.text())
            else:
                updated = self._service.withdraw(self._user_id, account_id, amount_text, self.note.text())
        except BankError as error:
            self.banner.show_message(str(error), "error")
            return

        amount = parse_amount(amount_text)
        verb = "Deposited" if deposit else "Withdrew"
        preposition = "into" if deposit else "from"
        self.result_text = (
            f"{verb} {format_money(cents(amount), currency=updated.currency)} {preposition} "
            f"your {updated.type_label} ({updated.formatted_number})."
        )
        self.accept()


class BankShell(QWidget):
    def __init__(self, service, on_logout, on_toggle_theme):
        super().__init__()
        self.service = service
        self.user = None
        self.theme = "light"
        self._notice: str | None = None
        self._on_logout = on_logout
        self._on_toggle_theme = on_toggle_theme
        self.setObjectName("Root")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._build_sidebar())

        content = QWidget()
        content.setObjectName("Content")
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(30, 26, 30, 26)
        content_layout.setSpacing(0)

        self.pages = QStackedWidget()
        self.overview_page = OverviewPage(self)
        self.accounts_page = AccountsPage(self)
        self.transfer_page = TransferPage(self)
        self.deposits_page = DepositsPage(self)
        self.activity_page = ActivityPage(self)
        self.profile_page = ProfilePage(self)
        self._page_widgets = [
            self.overview_page,
            self.accounts_page,
            self.transfer_page,
            self.deposits_page,
            self.activity_page,
            self.profile_page,
        ]
        for page in self._page_widgets:
            self.pages.addWidget(self._scroll(page))
        content_layout.addWidget(self.pages)
        layout.addWidget(content, 1)
        self.shortcut_map = self._build_shortcuts()

    # ----------------------------------------------------------------- setup

    def _build_sidebar(self) -> QFrame:
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(236)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(16, 22, 16, 18)
        layout.setSpacing(4)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        brand_row.setContentsMargins(4, 0, 0, 0)
        brand_row.addWidget(make_brand_mark())
        names = QVBoxLayout()
        names.setSpacing(0)
        names.addWidget(make_label("My Bank", "BrandName"))
        names.addWidget(make_label("Online banking", "BrandSub"))
        brand_row.addLayout(names)
        brand_row.addStretch()
        layout.addLayout(brand_row)
        layout.addSpacing(18)

        divider = QFrame()
        divider.setObjectName("SidebarDivider")
        divider.setFixedHeight(1)
        layout.addWidget(divider)
        layout.addSpacing(16)

        self.avatar = QLabel("")
        self.avatar.setObjectName("Avatar")
        self.avatar.setFixedSize(40, 40)
        self.avatar.setAlignment(_CENTER)
        self.user_name = make_label("", "UserChipName")
        self.user_email = make_label("", "UserChipEmail")
        chip = QHBoxLayout()
        chip.setSpacing(10)
        chip.setContentsMargins(2, 0, 0, 0)
        chip.addWidget(self.avatar)
        chip_text = QVBoxLayout()
        chip_text.setSpacing(1)
        chip_text.addWidget(self.user_name)
        chip_text.addWidget(self.user_email)
        chip.addLayout(chip_text)
        chip.addStretch()
        layout.addLayout(chip)
        layout.addSpacing(18)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons = []
        for index, label in enumerate(NAV_ITEMS):
            button = QPushButton(label)
            button.setObjectName("NavButton")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setToolTip(f"{label} (Ctrl+{index + 1})")
            self.nav_group.addButton(button, index)
            button.clicked.connect(lambda checked=False, i=index: self.go_to(i))
            self.nav_buttons.append(button)
            layout.addWidget(button)

        layout.addStretch()
        self.theme_button = make_sidebar_button(toggle_label(self.theme), self._on_toggle_theme)
        self.theme_button.setToolTip("Switch between light and dark (Ctrl+Shift+M)")
        layout.addWidget(self.theme_button)
        layout.addSpacing(6)
        logout_button = make_sidebar_button("Log out", self._logout)
        logout_button.setToolTip("Log out (Ctrl+L)")
        layout.addWidget(logout_button)
        return sidebar

    def _scroll(self, page: QWidget) -> QScrollArea:
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        area.setWidget(page)
        return area

    # --------------------------------------------------------------- shortcuts

    def _build_shortcuts(self) -> dict:
        """Keyboard shortcuts that work while the bank pages are shown."""
        bindings = [
            ("Ctrl+1", lambda: self.go_to(PAGE_OVERVIEW)),
            ("Ctrl+2", lambda: self.go_to(PAGE_ACCOUNTS)),
            ("Ctrl+3", lambda: self.go_to(PAGE_TRANSFER)),
            ("Ctrl+4", lambda: self.go_to(PAGE_DEPOSITS)),
            ("Ctrl+5", lambda: self.go_to(PAGE_ACTIVITY)),
            ("Ctrl+6", lambda: self.go_to(PAGE_PROFILE)),
            ("Ctrl+D", lambda: self._shortcut_change_balance("deposit")),
            ("Ctrl+Shift+W", lambda: self._shortcut_change_balance("withdraw")),
            ("Ctrl+E", self._shortcut_export),
            ("Ctrl+L", self._logout),
        ]
        shortcuts = {}
        for sequence, handler in bindings:
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(handler)
            shortcuts[sequence] = shortcut
        return shortcuts

    def _shortcut_change_balance(self, kind: str) -> None:
        if self.user is None:
            return
        result = self.open_amount_dialog(kind)
        if result:
            page = self._page_widgets[self.pages.currentIndex()]
            self.refresh()
            page.banner.show_message(result, "success")

    def _shortcut_export(self) -> None:
        if self.user is None:
            return
        self.go_to(PAGE_ACTIVITY)
        self.activity_page._export_csv()

    # -------------------------------------------------------------- navigation

    def set_user(self, user, notice: str | None = None) -> None:
        self.user = user
        self.avatar.setText(user.initials)
        self.user_name.setText(user.full_name)
        self.user_email.setText(shorten(user.email, 20))
        self.user_email.setToolTip(user.email)
        self._notice = notice
        self.go_to(PAGE_OVERVIEW)

    def set_theme(self, theme: str, label: str) -> None:
        self.theme = theme
        self.theme_button.setText(label)
        if self.user is not None:
            self.refresh()

    def open_amount_dialog(self, kind: str, account_id: int | None = None) -> str | None:
        """Show the deposit or withdraw dialog. Return the message, or None if cancelled."""
        accounts = self.service.get_accounts(self.user.id)
        dialog = AmountDialog(self, self.service, self.user.id, kind, accounts, account_id)
        return dialog.result_text if dialog.exec() else None

    def clear_user(self) -> None:
        self.user = None
        self.avatar.clear()
        self.user_name.clear()
        self.user_email.clear()
        for page in self._page_widgets:
            page.reset()

    def go_to(self, index: int) -> None:
        if self.user is None:
            return
        self.nav_buttons[index].setChecked(True)
        self.pages.setCurrentIndex(index)
        self.refresh()

    def refresh(self) -> None:
        if self.user is None:
            return
        messages = []
        if self._notice:
            messages.append(self._notice)
            self._notice = None
        notice = self._settle()
        if notice:
            messages.append(notice)
        self._page_widgets[self.pages.currentIndex()].refresh()
        if messages:
            self.overview_page.banner.show_message(" ".join(messages), "success")

    def _settle(self) -> str | None:
        """Pay matured term deposits and run scheduled transfers that are due."""
        notices = []
        settled = self.service.settle_term_deposits(self.user.id)
        if settled:
            total = sum(
                self.service.convert_amount(
                    deposit.expected_payout_cents, deposit.currency, DEFAULT_CURRENCY
                )
                for deposit in settled
            )
            notices.append(
                f"A term deposit matured and {format_money(total)} was paid into your account."
            )
        for credited in self.service.apply_account_interest(self.user.id):
            account = credited["account"]
            amount_text = format_money(credited["interest_cents"], currency=account.currency)
            notices.append(
                f"Interest of {amount_text} was added to your "
                f"{account.type_label.lower()} (...{account.last4})."
            )
        for transfer in self.service.execute_scheduled_transfers(self.user.id):
            amount = format_money(transfer["amount_cents"], currency=transfer["from_currency"])
            notices.append(
                f"Scheduled transfer of {amount} to ...{transfer['to_account_number'][-4:]} was executed."
            )
        return " ".join(notices) if notices else None

    def _logout(self) -> None:
        self._on_logout()


def make_sidebar_button(text: str, on_click) -> QPushButton:
    button = QPushButton(text)
    button.setObjectName("LogoutButton")
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.clicked.connect(lambda checked=False: on_click())
    return button


# ------------------------------------------------------------------ overview

class OverviewPage(QWidget):
    def __init__(self, shell: BankShell):
        super().__init__()
        self.shell = shell
        self.setObjectName("Page")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)

        self.subtitle = make_label("", "PageSubtitle", wrap=True)
        header = QVBoxLayout()
        header.setSpacing(3)
        header.addWidget(make_label("Overview", "PageTitle"))
        header.addWidget(self.subtitle)
        layout.addLayout(header)

        self.banner = Banner()
        layout.addWidget(self.banner)

        total_card = QFrame()
        total_card.setObjectName("TotalCard")
        card_layout = QHBoxLayout(total_card)
        card_layout.setContentsMargins(26, 22, 26, 22)
        card_layout.setSpacing(20)
        left = QVBoxLayout()
        left.setSpacing(2)
        left.addWidget(make_label("Total balance (RON)", "TotalLabel"))
        self.total_value = make_label("0.00 RON", "TotalValue")
        left.addWidget(self.total_value)
        self.total_sub = make_label("", "TotalSub")
        left.addWidget(self.total_sub)
        card_layout.addLayout(left)
        card_layout.addStretch()

        right = QHBoxLayout()
        right.setSpacing(34)
        available_col = QVBoxLayout()
        available_col.setSpacing(2)
        available_col.addWidget(make_label("Available to spend (RON)", "MiniLabel"))
        self.available_value = make_label("0.00 RON", "MiniValue")
        available_col.addWidget(self.available_value)
        right.addLayout(available_col)
        deposits_col = QVBoxLayout()
        deposits_col.setSpacing(2)
        deposits_col.addWidget(make_label("In term deposits (RON)", "MiniLabel"))
        self.locked_value = make_label("0.00 RON", "MiniValue")
        deposits_col.addWidget(self.locked_value)
        right.addLayout(deposits_col)
        card_layout.addLayout(right)
        layout.addWidget(total_card)

        actions = QHBoxLayout()
        actions.setSpacing(12)
        for text, handler in (
            ("Deposit money", lambda: self._change_balance("deposit")),
            ("Withdraw money", lambda: self._change_balance("withdraw")),
            ("Send money", lambda: self.shell.go_to(PAGE_TRANSFER)),
            ("Open term deposit", lambda: self.shell.go_to(PAGE_DEPOSITS)),
        ):
            button = secondary_button(text, handler)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            actions.addWidget(button)
        layout.addLayout(actions)

        columns = QHBoxLayout()
        columns.setSpacing(16)
        accounts_card = Card()
        accounts_header = QHBoxLayout()
        accounts_header.addWidget(make_label("Your accounts", "SectionTitle"))
        accounts_header.addStretch()
        accounts_header.addWidget(link_button("Manage", lambda: self.shell.go_to(PAGE_ACCOUNTS)))
        accounts_card.body.addLayout(accounts_header)
        self._accounts_box = QVBoxLayout()
        self._accounts_box.setSpacing(10)
        accounts_card.body.addLayout(self._accounts_box)
        accounts_card.body.addStretch()
        columns.addWidget(accounts_card, 3)

        activity_card = Card()
        activity_header = QHBoxLayout()
        activity_header.addWidget(make_label("Recent activity", "SectionTitle"))
        activity_header.addStretch()
        activity_header.addWidget(link_button("See all", lambda: self.shell.go_to(PAGE_ACTIVITY)))
        activity_card.body.addLayout(activity_header)
        self._activity_box = QVBoxLayout()
        self._activity_box.setSpacing(10)
        activity_card.body.addLayout(self._activity_box)
        activity_card.body.addStretch()
        columns.addWidget(activity_card, 2)
        layout.addLayout(columns)
        layout.addStretch()

    def _change_balance(self, kind: str) -> None:
        result = self.shell.open_amount_dialog(kind)
        if result:
            self.banner.show_message(result, "success")
        self.shell.refresh()

    def refresh(self) -> None:
        user = self.shell.user
        service = self.shell.service
        if user is None:
            return
        accounts = service.get_accounts(user.id)
        deposits = service.list_term_deposits(user.id)
        active = [deposit for deposit in deposits if deposit.is_active]
        # The totals convert every currency to RON so they can be added together.
        available = sum(
            service.convert_amount(account.balance_cents, account.currency, DEFAULT_CURRENCY)
            for account in accounts
        )
        locked = sum(
            service.convert_amount(deposit.principal_cents, deposit.currency, DEFAULT_CURRENCY)
            for deposit in active
        )

        self.subtitle.setText(f"Welcome back, {user.first_name}. Here is your money at a glance.")
        self.total_value.setText(format_money(available + locked))
        account_word = "account" if len(accounts) == 1 else "accounts"
        deposit_word = "active term deposit" if len(active) == 1 else "active term deposits"
        self.total_sub.setText(f"Across {len(accounts)} {account_word} and {len(active)} {deposit_word}")
        self.available_value.setText(format_money(available))
        self.locked_value.setText(format_money(locked))

        clear_layout(self._accounts_box)
        for account in accounts:
            row = QHBoxLayout()
            row.setSpacing(12)
            left = QVBoxLayout()
            left.setSpacing(2)
            left.addWidget(make_label(account.type_label, "AccountType"))
            left.addWidget(make_label(account.formatted_number, "AccountNumber"))
            row.addLayout(left)
            row.addStretch()
            right = QVBoxLayout()
            right.setSpacing(2)
            balance = make_label(account.formatted_balance, "Balance")
            balance.setAlignment(_RIGHT)
            right.addWidget(balance)
            opened = make_label(f"Opened {account.opened_on}", "MutedText")
            opened.setAlignment(_RIGHT)
            right.addWidget(opened)
            row.addLayout(right)
            self._accounts_box.addLayout(row)
            self._accounts_box.addWidget(separator())

        clear_layout(self._activity_box)
        recent = service.list_transactions(user.id, limit=5)
        if not recent:
            self._activity_box.addWidget(
                make_label("No transactions yet. Make a deposit to get started.", "EmptyState", wrap=True)
            )
            return
        for index, transaction in enumerate(recent):
            if index:
                self._activity_box.addWidget(separator())
            top = QHBoxLayout()
            top.setSpacing(8)
            description = make_label(shorten(transaction.description, 48), wrap=True)
            description.setToolTip(transaction.description)
            top.addWidget(description)
            top.addStretch()
            amount = make_label(
                transaction.formatted_amount,
                "AmountPositive" if transaction.is_credit else "AmountNegative",
            )
            amount.setAlignment(_RIGHT)
            top.addWidget(amount)
            self._activity_box.addLayout(top)
            self._activity_box.addWidget(
                make_label(f"{transaction.when}  -  {transaction.account_label}", "MutedText")
            )

    def reset(self) -> None:
        self.banner.clear()


# ------------------------------------------------------------------ accounts

class AccountsPage(QWidget):
    def __init__(self, shell: BankShell):
        super().__init__()
        self.shell = shell
        self.setObjectName("Page")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)

        header_row = QHBoxLayout()
        header_row.setSpacing(12)
        header_row.addWidget(make_header("Accounts", "Open new accounts and move money in or out."), 1)
        header_row.addStretch()

        self.currency_box = QComboBox()
        for currency in CURRENCIES:
            self.currency_box.addItem(f"{currency}  ({CURRENCY_LABELS[currency]})", currency)
        header_row.addWidget(Field("Currency", self.currency_box))

        for account_type in ACCOUNT_TYPES:
            header_row.addWidget(
                secondary_button(
                    f"+ {account_type} account",
                    lambda checked=False, t=account_type: self._open_account(t),
                )
            )
        layout.addLayout(header_row)

        self.banner = Banner()
        layout.addWidget(self.banner)

        self._list = QVBoxLayout()
        self._list.setSpacing(14)
        layout.addLayout(self._list)
        layout.addStretch()

    def _open_account(self, account_type: str) -> None:
        currency = self.currency_box.currentData()
        try:
            account = self.shell.service.open_account(
                self.shell.user.id, account_type, currency
            )
        except BankError as error:
            self.banner.show_message(str(error), "error")
            return
        self.banner.show_message(
            f"New {account.type_label.lower()} ({account.currency}) opened: {account.formatted_number}.",
            "success",
        )
        self.shell.refresh()

    def _change_balance(self, kind: str, account_id: int) -> None:
        result = self.shell.open_amount_dialog(kind, account_id)
        if result:
            self.banner.show_message(result, "success")
        self.shell.refresh()

    def _transfer_from(self, account_id: int) -> None:
        self.shell.transfer_page.preset_from(account_id)
        self.shell.go_to(PAGE_TRANSFER)

    def refresh(self) -> None:
        user = self.shell.user
        if user is None:
            return
        clear_layout(self._list)
        for account in self.shell.service.get_accounts(user.id):
            card = Card()
            top = QHBoxLayout()
            top.setSpacing(14)

            left = QVBoxLayout()
            left.setSpacing(4)
            badges = QHBoxLayout()
            badges.setSpacing(8)
            tone = "blue" if account.account_type == "Current" else "green"
            badges.addWidget(make_badge(account.type_label, tone))
            badges.addWidget(make_badge(account.currency, "gray"))
            badges.addWidget(make_label(f"Opened {account.opened_on}", "MutedText"))
            badges.addStretch()
            left.addLayout(badges)
            left.addWidget(make_label(account.formatted_number, "AccountNumber"))
            left.addWidget(
                make_label(
                    f"Earns {account.formatted_interest_rate} per year, paid monthly", "MutedText"
                )
            )
            top.addLayout(left)
            top.addStretch()

            right = QVBoxLayout()
            right.setSpacing(8)
            balance = make_label(account.formatted_balance, "Balance")
            balance.setAlignment(_RIGHT)
            right.addWidget(balance)
            actions = QHBoxLayout()
            actions.setSpacing(8)
            actions.addWidget(
                small_button("Deposit", lambda checked=False, a=account: self._change_balance("deposit", a.id))
            )
            actions.addWidget(
                small_button("Withdraw", lambda checked=False, a=account: self._change_balance("withdraw", a.id))
            )
            actions.addWidget(
                small_button("Transfer", lambda checked=False, a=account: self._transfer_from(a.id))
            )
            right.addLayout(actions)
            top.addLayout(right)

            card.body.addLayout(top)
            self._list.addWidget(card)

    def reset(self) -> None:
        self.banner.clear()


# ------------------------------------------------------------------ transfer

class TransferPage(QWidget):
    def __init__(self, shell: BankShell):
        super().__init__()
        self.shell = shell
        self.setObjectName("Page")
        self._preset_from = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)

        layout.addWidget(
            make_header(
                "Send money",
                "Move money between your accounts or send it to another My Bank customer. "
                "Different currencies convert automatically.",
            )
        )

        card = Card(margins=(24, 22, 24, 22), spacing=14)
        card.setMaximumWidth(680)

        self.from_box = QComboBox()
        self.from_box.currentIndexChanged.connect(self._on_from_changed)
        card.body.addWidget(Field("From account", self.from_box))

        self.to_edit = QLineEdit()
        self.to_edit.setPlaceholderText("16-digit account number")
        self.to_edit.textChanged.connect(self._update_conversion_preview)
        card.body.addWidget(Field("To account", self.to_edit))

        own_line = QHBoxLayout()
        own_line.setSpacing(8)
        self.own_label = make_label("Your accounts:", "HintLabel")
        own_line.addWidget(self.own_label)
        self.own_row = QHBoxLayout()
        self.own_row.setSpacing(8)
        own_line.addLayout(self.own_row)
        own_line.addStretch()
        card.body.addLayout(own_line)

        row = QHBoxLayout()
        row.setSpacing(12)
        self.amount = QLineEdit()
        self.amount.setPlaceholderText("0.00")
        self._amount_field = Field("Amount", self.amount)
        self.note = QLineEdit()
        self.note.setPlaceholderText("Optional, for example: rent")
        row.addWidget(self._amount_field, 1)
        row.addWidget(Field("Note (optional)", self.note), 1)
        card.body.addLayout(row)

        self.conversion_label = make_label("", "HintLabel", wrap=True)
        card.body.addWidget(self.conversion_label)

        rates_row = QHBoxLayout()
        rates_row.setSpacing(8)
        self.rates_label = make_label("", "HintLabel", wrap=True)
        rates_row.addWidget(self.rates_label, 1)
        refresh_button = small_button("Refresh rates", self._refresh_rates)
        refresh_button.setToolTip("Get live rates from the Frankfurter API (European Central Bank data)")
        rates_row.addWidget(refresh_button)
        card.body.addLayout(rates_row)

        self.schedule_edit = QLineEdit()
        self.schedule_edit.setPlaceholderText("YYYY-MM-DD")
        card.body.addWidget(
            Field(
                "Schedule for later (optional) - the money is set aside until that date",
                self.schedule_edit,
            )
        )

        self.banner = Banner()
        card.body.addWidget(self.banner)

        button_row = QHBoxLayout()
        button_row.addStretch()
        button_row.addWidget(primary_button("Send money", self._send))
        card.body.addLayout(button_row)

        layout.addWidget(card)

        scheduled_card = Card(margins=(24, 20, 24, 20), spacing=10)
        scheduled_card.body.addWidget(make_label("Scheduled transfers", "SectionTitle"))
        self._scheduled_box = QVBoxLayout()
        self._scheduled_box.setSpacing(10)
        scheduled_card.body.addLayout(self._scheduled_box)
        layout.addWidget(scheduled_card)
        layout.addStretch()

        self.amount.returnPressed.connect(self._send)
        self.to_edit.returnPressed.connect(self._send)

    def preset_from(self, account_id: int) -> None:
        self._preset_from = account_id

    def _current_account(self):
        user = self.shell.user
        account_id = self.from_box.currentData()
        if user is None or account_id is None:
            return None
        try:
            return self.shell.service.get_account(user.id, account_id)
        except BankError:
            return None

    def _on_from_changed(self) -> None:
        self._rebuild_own_buttons()
        self._update_amount_context()

    def _update_amount_context(self) -> None:
        account = self._current_account()
        self._amount_field.label_widget.setText(
            f"Amount ({account.currency})" if account else "Amount"
        )
        self._update_conversion_preview()

    def _update_conversion_preview(self) -> None:
        self.conversion_label.setText("")
        source = self._current_account()
        if source is None:
            return
        target = self.shell.service.find_account(self.to_edit.text())
        if target is None or target.currency == source.currency:
            return
        rate = self.shell.service.get_exchange_rate(source.currency, target.currency)
        self.conversion_label.setText(
            f"1 {source.currency} = {rate:.4f} {target.currency}. "
            f"The receiver gets the converted amount in {target.currency}."
        )

    def _update_rates_label(self) -> None:
        updated_at = self.shell.service.get_rates_updated_at()
        if not updated_at:
            self.rates_label.setText("Using built-in demo exchange rates.")
            return
        try:
            when = datetime.fromisoformat(updated_at)
        except ValueError:
            self.rates_label.setText("Exchange rates are saved.")
            return
        self.rates_label.setText(f"Exchange rates updated on {_date_text(when.date())}.")

    def _refresh_rates(self) -> None:
        if self.shell.user is None:
            return
        self.banner.clear()
        try:
            rate_date = self.shell.service.refresh_exchange_rates()
        except BankError as error:
            self.banner.show_message(str(error), "error")
            return
        try:
            shown = _date_text(date.fromisoformat(rate_date))
        except ValueError:
            shown = rate_date
        self.shell.refresh()
        self.banner.show_message(f"Live exchange rates updated for {shown}.", "success")

    def _rebuild_own_buttons(self) -> None:
        clear_layout(self.own_row)
        user = self.shell.user
        if user is None:
            self.own_label.setVisible(False)
            return
        selected = self.from_box.currentData()
        others = [a for a in self.shell.service.get_accounts(user.id) if a.id != selected]
        self.own_label.setVisible(bool(others))
        for account in others:
            button = small_button(
                f"{account.account_type}  -  {account.last4}  ({account.currency})",
                lambda checked=False, a=account: self.to_edit.setText(a.formatted_number),
            )
            self.own_row.addWidget(button)

    def _send(self) -> None:
        user = self.shell.user
        if user is None:
            return
        self.banner.clear()
        account_id = self.from_box.currentData()
        source = self._current_account()
        to_text = self.to_edit.text()
        amount_text = self.amount.text()
        schedule_text = self.schedule_edit.text().strip()
        try:
            if schedule_text:
                self.shell.service.create_scheduled_transfer(
                    user.id, account_id, to_text, amount_text, schedule_text, self.note.text()
                )
            else:
                self.shell.service.transfer(
                    user.id, account_id, to_text, amount_text, self.note.text()
                )
        except BankError as error:
            self.banner.show_message(str(error), "error")
            return
        amount = parse_amount(amount_text)
        currency = source.currency if source else DEFAULT_CURRENCY
        target_number = _group_number("".join(to_text.split()))
        target = self.shell.service.find_account(to_text)
        self.to_edit.clear()
        self.amount.clear()
        self.note.clear()
        self.schedule_edit.clear()
        self.shell.refresh()
        if schedule_text:
            message = (
                f"Transfer of {format_money(cents(amount), currency=currency)} scheduled for "
                f"{schedule_text}. The money is set aside until then."
            )
        else:
            message = (
                f"Sent {format_money(cents(amount), currency=currency)} to account {target_number}."
            )
            if target is not None and target.currency != currency:
                converted = self.shell.service.convert_amount(
                    cents(amount), currency, target.currency
                )
                message += (
                    f" The receiver gets {format_money(converted, currency=target.currency)}."
                )
        self.banner.show_message(message, "success")

    def _refresh_scheduled(self) -> None:
        clear_layout(self._scheduled_box)
        user = self.shell.user
        if user is None:
            return
        items = self.shell.service.list_scheduled_transfers(user.id)
        if not items:
            self._scheduled_box.addWidget(
                make_label(
                    "No scheduled transfers. Fill in a future date above to plan a transfer. "
                    "The money is set aside until that date.",
                    "EmptyState",
                    wrap=True,
                )
            )
            return
        for index, item in enumerate(items):
            if index:
                self._scheduled_box.addWidget(separator())
            row = QHBoxLayout()
            row.setSpacing(12)
            left = QVBoxLayout()
            left.setSpacing(3)
            title_line = QHBoxLayout()
            title_line.setSpacing(8)
            amount = format_money(item["amount_cents"], currency=item["from_currency"])
            title_line.addWidget(
                make_label(f"{amount} to ...{item['to_account_number'][-4:]}", "AccountType")
            )
            tone = {"pending": "blue", "executed": "green", "failed": "red"}.get(item["status"], "gray")
            title_line.addWidget(make_badge(item["status"].capitalize(), tone))
            title_line.addStretch()
            left.addLayout(title_line)
            detail = f"For {item['schedule_date']} from ...{item['from_account_number'][-4:]}"
            if item["note"]:
                detail += f"  -  {item['note']}"
            if item["status"] == "failed":
                detail += (
                    "  -  The destination account was not found. The money was returned to your account."
                )
            left.addWidget(make_label(detail, "MutedText", wrap=True))
            row.addLayout(left, 1)
            if item["status"] == "pending":
                row.addWidget(
                    danger_button(
                        "Cancel",
                        lambda checked=False, transfer_id=item["id"]: self._cancel_scheduled(transfer_id),
                    )
                )
            self._scheduled_box.addLayout(row)

    def _cancel_scheduled(self, transfer_id: int) -> None:
        self.banner.clear()
        try:
            self.shell.service.cancel_scheduled_transfer(self.shell.user.id, transfer_id)
        except BankError as error:
            self.banner.show_message(str(error), "error")
            return
        self.shell.refresh()
        self.banner.show_message(
            "Scheduled transfer cancelled. The money was returned to your account.", "success"
        )

    def refresh(self) -> None:
        user = self.shell.user
        if user is None:
            return
        accounts = self.shell.service.get_accounts(user.id)
        self.from_box.blockSignals(True)
        self.from_box.clear()
        for account in accounts:
            self.from_box.addItem(_account_line(account), account.id)
        if self._preset_from is not None:
            index = self.from_box.findData(self._preset_from)
            if index >= 0:
                self.from_box.setCurrentIndex(index)
            self._preset_from = None
        self.from_box.blockSignals(False)
        self._rebuild_own_buttons()
        self._update_rates_label()
        self._update_amount_context()
        self._refresh_scheduled()

    def reset(self) -> None:
        self.to_edit.clear()
        self.amount.clear()
        self.note.clear()
        self.schedule_edit.clear()
        self.banner.clear()
        self.conversion_label.setText("")


# ------------------------------------------------------------------ deposits

class DepositsPage(QWidget):
    def __init__(self, shell: BankShell):
        super().__init__()
        self.shell = shell
        self.setObjectName("Page")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)

        layout.addWidget(
            make_header("Term deposits", "Lock money for a fixed term and earn a fixed interest rate.")
        )

        products_grid = QGridLayout()
        products_grid.setHorizontalSpacing(14)
        products_grid.setVerticalSpacing(14)
        for index, product in enumerate(DEPOSIT_PRODUCTS):
            products_grid.addWidget(self._product_card(product), index // 4, index % 4)
            products_grid.setColumnStretch(index % 4, 1)
        layout.addLayout(products_grid)

        form_card = Card(margins=(24, 20, 24, 20), spacing=12)
        form_card.setMaximumWidth(760)
        form_card.body.addWidget(make_label("Open a term deposit", "SectionTitle"))

        row = QHBoxLayout()
        row.setSpacing(12)
        self.from_box = QComboBox()
        self.term_box = QComboBox()
        for product in DEPOSIT_PRODUCTS:
            self.term_box.addItem(f"{product.label}  -  {product.formatted_rate} / year", product.months)
        self.amount = QLineEdit()
        self.amount.setPlaceholderText("0.00")
        self._amount_field = Field("Amount", self.amount)
        row.addWidget(Field("From account", self.from_box), 4)
        row.addWidget(Field("Term", self.term_box), 2)
        row.addWidget(self._amount_field, 2)
        form_card.body.addLayout(row)
        form_card.body.addWidget(
            make_label(
                "Minimums and interest are in the currency of the chosen account.",
                "HintLabel",
                wrap=True,
            )
        )

        self.preview = make_label("", "HintLabel", wrap=True)
        form_card.body.addWidget(self.preview)

        self.banner = Banner()
        form_card.body.addWidget(self.banner)

        button_row = QHBoxLayout()
        button_row.addStretch()
        button_row.addWidget(primary_button("Open term deposit", self._open_deposit))
        form_card.body.addLayout(button_row)
        layout.addWidget(form_card)

        list_card = Card(margins=(24, 20, 24, 20), spacing=10)
        list_card.body.addWidget(make_label("Your term deposits", "SectionTitle"))
        self._list = QVBoxLayout()
        self._list.setSpacing(10)
        list_card.body.addLayout(self._list)
        layout.addWidget(list_card)
        layout.addStretch()

        self.amount.textChanged.connect(self._update_preview)
        self.term_box.currentIndexChanged.connect(self._update_preview)
        self.from_box.currentIndexChanged.connect(self._on_from_changed)
        self._update_preview()

    def _product_card(self, product: DepositProduct) -> Card:
        card = Card(margins=(18, 16, 18, 16), spacing=4)
        card.body.addWidget(make_label(product.label, "AccountType"))
        card.body.addWidget(make_label(product.formatted_rate, "RateValue"))
        card.body.addWidget(make_label("interest per year", "RateCaption"))
        card.body.addSpacing(8)
        card.body.addWidget(make_label(f"Minimum {product.min_amount:,.2f}", "HintLabel"))
        example = from_cents(product.interest_cents(100000))
        card.body.addWidget(
            make_label(f"1,000 earns {example:,.2f} interest", "HintLabel", wrap=True)
        )
        card.body.addStretch()
        return card

    def _current_currency(self) -> str:
        user = self.shell.user
        account_id = self.from_box.currentData()
        if user is not None and account_id is not None:
            try:
                return self.shell.service.get_account(user.id, account_id).currency
            except BankError:
                pass
        return DEFAULT_CURRENCY

    def _on_from_changed(self) -> None:
        self._update_amount_context()

    def _update_amount_context(self) -> None:
        self._amount_field.label_widget.setText(f"Amount ({self._current_currency()})")
        self._update_preview()

    def _update_preview(self) -> None:
        product = product_for(self.term_box.currentData())
        currency = self._current_currency()
        try:
            amount = parse_amount(self.amount.text(), minimum=product.min_amount)
        except BankError:
            self.preview.setText(
                f"Enter at least {format_money(product.minimum_cents, currency=currency)} "
                "to see the payout at maturity."
            )
            return
        principal = cents(amount)
        payout = product.payout_cents(principal)
        interest = payout - principal
        maturity = add_months(date.today(), product.months)
        self.preview.setText(
            f"At maturity on {_date_text(maturity)} you get "
            f"{format_money(payout, currency=currency)}: your "
            f"{format_money(principal, currency=currency)} plus "
            f"{format_money(interest, currency=currency)} interest."
        )

    def _open_deposit(self) -> None:
        user = self.shell.user
        if user is None:
            return
        self.banner.clear()
        try:
            deposit = self.shell.service.create_term_deposit(
                user.id, self.from_box.currentData(), self.amount.text(), self.term_box.currentData()
            )
        except BankError as error:
            self.banner.show_message(str(error), "error")
            return
        self.amount.clear()
        self.shell.refresh()
        self.banner.show_message(
            f"Term deposit opened. {deposit.formatted_principal} grows to "
            f"{deposit.formatted_payout} by {deposit.formatted_maturity}.",
            "success",
        )

    def _close_early(self, deposit) -> None:
        answer = QMessageBox.question(
            self,
            "Close term deposit early",
            f"Close the {deposit.term_months}-month deposit early?\n\n"
            f"You get {deposit.formatted_principal} back, without the "
            f"{deposit.formatted_interest} interest.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            closed = self.shell.service.close_term_deposit_early(self.shell.user.id, deposit.id)
        except BankError as error:
            self.banner.show_message(str(error), "error")
            return
        self.shell.refresh()
        self.banner.show_message(
            f"Term deposit closed early. {closed.formatted_principal} was returned to your account.",
            "success",
        )

    def refresh(self) -> None:
        user = self.shell.user
        if user is None:
            return
        service = self.shell.service
        self.from_box.blockSignals(True)
        self.from_box.clear()
        for account in service.get_accounts(user.id):
            self.from_box.addItem(_account_line(account), account.id)
        self.from_box.blockSignals(False)

        clear_layout(self._list)
        deposits = service.list_term_deposits(user.id)
        if not deposits:
            self._list.addWidget(
                make_label(
                    "No term deposits yet. Open one above to start earning interest.",
                    "EmptyState",
                    wrap=True,
                )
            )
        for index, deposit in enumerate(deposits):
            if index:
                self._list.addWidget(separator())
            row = QHBoxLayout()
            row.setSpacing(12)

            left = QVBoxLayout()
            left.setSpacing(3)
            title_line = QHBoxLayout()
            title_line.setSpacing(8)
            title_line.addWidget(make_label(deposit.title, "AccountType"))
            tone = "green" if deposit.status == "active" else ("blue" if deposit.status == "matured" else "gray")
            title_line.addWidget(make_badge(deposit.status_label, tone))
            title_line.addStretch()
            left.addLayout(title_line)
            if deposit.is_active:
                detail = (
                    f"Principal {deposit.formatted_principal}  -  Matures {deposit.formatted_maturity}"
                    f"  -  Pays {deposit.formatted_payout}"
                )
            else:
                detail = (
                    f"Principal {deposit.formatted_principal}  -  {deposit.status_label} on "
                    f"{deposit.formatted_settled}"
                )
            left.addWidget(make_label(detail, "MutedText", wrap=True))
            row.addLayout(left, 1)

            right = QVBoxLayout()
            right.setSpacing(6)
            if deposit.is_active:
                right.addWidget(make_label("Payout at maturity", "HintLabel"), 0, Qt.AlignmentFlag.AlignRight)
            else:
                right.addWidget(make_label("Amount paid", "HintLabel"), 0, Qt.AlignmentFlag.AlignRight)
            value = make_label(deposit.formatted_payout, "Balance")
            value.setAlignment(_RIGHT)
            right.addWidget(value)
            if deposit.is_active:
                close = danger_button("Close early", lambda checked=False, d=deposit: self._close_early(d))
                right.addWidget(close, 0, Qt.AlignmentFlag.AlignRight)
            row.addLayout(right)
            self._list.addLayout(row)
        self._update_amount_context()

    def reset(self) -> None:
        self.banner.clear()
        self.amount.clear()


# ------------------------------------------------------------------ activity

class ActivityPage(QWidget):
    def __init__(self, shell: BankShell):
        super().__init__()
        self.shell = shell
        self.setObjectName("Page")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)

        layout.addWidget(
            make_header(
                "Activity",
                "Every deposit, withdrawal, transfer, and term deposit on your accounts.",
            )
        )

        card = Card(margins=(20, 18, 20, 18), spacing=12)
        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(make_label("Transactions", "SectionTitle"))
        top.addStretch()
        top.addWidget(small_button("Import CSV", self._import_csv))
        top.addWidget(small_button("Export CSV", self._export_csv))
        top.addSpacing(8)
        top.addWidget(make_label("Show:", "HintLabel"))
        self.filter_box = QComboBox()
        self.filter_box.setMinimumWidth(250)
        self.filter_box.currentIndexChanged.connect(self._on_filter_changed)
        top.addWidget(self.filter_box)
        card.body.addLayout(top)

        self.banner = Banner()
        card.body.addWidget(self.banner)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Date", "Account", "Description", "Amount", "Balance"])
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(40)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        header = self.table.horizontalHeader()
        header.setHighlightSections(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        card.body.addWidget(self.table)

        self.empty = make_label(
            "No transactions yet. Make a deposit or send money to see it here.", "EmptyState", wrap=True
        )
        card.body.addWidget(self.empty)
        layout.addWidget(card)

        summary_card = Card(margins=(20, 18, 20, 18), spacing=10)
        summary_top = QHBoxLayout()
        summary_top.setSpacing(8)
        summary_top.addWidget(make_label("Monthly summary", "SectionTitle"))
        summary_top.addStretch()
        summary_top.addWidget(make_label("Month:", "HintLabel"))
        self.month_box = QComboBox()
        self.month_box.setMinimumWidth(170)
        today = date.today()
        for offset in range(11, -1, -1):
            month_start = add_months(date(today.year, today.month, 1), -offset)
            self.month_box.addItem(
                month_start.strftime("%B %Y"), f"{month_start.year:04d}-{month_start.month:02d}"
            )
        self.month_box.setCurrentIndex(self.month_box.count() - 1)  # current month first
        self.month_box.currentIndexChanged.connect(self._refresh_summary)
        summary_top.addWidget(self.month_box)
        summary_card.body.addLayout(summary_top)
        self._summary_box = QVBoxLayout()
        self._summary_box.setSpacing(8)
        summary_card.body.addLayout(self._summary_box)
        layout.addWidget(summary_card)
        layout.addStretch()

    def _on_filter_changed(self) -> None:
        self.refresh()

    def _refresh_summary(self) -> None:
        user = self.shell.user
        if user is None:
            return
        clear_layout(self._summary_box)
        value = self.month_box.currentData()
        if not value:
            return
        year, month = (int(part) for part in value.split("-"))
        rows = self.shell.service.monthly_summary(user.id, year, month)
        if not rows:
            self._summary_box.addWidget(
                make_label("No transactions in this month.", "EmptyState", wrap=True)
            )
            return
        for row in rows:
            line = QHBoxLayout()
            line.setSpacing(10)
            line.addWidget(make_badge(row.currency, "gray"))
            word = "transaction" if row.count == 1 else "transactions"
            line.addWidget(
                make_label(
                    f"Money in {row.formatted_in}   -   Money out {row.formatted_out}   -   "
                    f"Net {row.formatted_net}   ({row.count} {word})",
                    "MutedText",
                    wrap=True,
                ),
                1,
            )
            self._summary_box.addLayout(line)

    def _import_csv(self) -> None:
        user = self.shell.user
        if user is None:
            return
        self.banner.clear()
        if self.filter_box.currentData() is None:
            self.banner.show_message(
                "Choose one account in the Show list before you import a CSV file.", "error"
            )
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Import activity", str(Path.home()), "CSV files (*.csv)"
        )
        if path:
            self._import_csv_file(path)

    def _import_csv_file(self, path) -> None:
        user = self.shell.user
        if user is None:
            return
        self.banner.clear()
        account_id = self.filter_box.currentData()
        if account_id is None:
            self.banner.show_message(
                "Choose one account in the Show list before you import a CSV file.", "error"
            )
            return
        try:
            with open(path, "r", encoding="utf-8-sig") as handle:
                text = handle.read()
            count = self.shell.service.import_transactions_csv(user.id, account_id, text)
        except (BankError, OSError) as error:
            self.banner.show_message(f"Could not import the file: {error}", "error")
            return
        account = self.shell.service.get_account(user.id, account_id)
        self.shell.refresh()
        word = "transaction" if count == 1 else "transactions"
        self.banner.show_message(
            f"Imported {count} {word} into your {account.type_label} (...{account.last4}).",
            "success",
        )

    def _export_csv(self) -> None:
        user = self.shell.user
        if user is None:
            return
        self.banner.clear()
        account_id = self.filter_box.currentData()
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export activity",
            str(Path.home() / "my-bank-activity.csv"),
            "CSV files (*.csv)",
        )
        if not path:
            return
        if not path.lower().endswith(".csv"):
            path += ".csv"
        try:
            text = self.shell.service.export_transactions_csv(user.id, account_id)
            with open(path, "w", encoding="utf-8", newline="") as handle:
                handle.write(text)
        except (BankError, OSError) as error:
            self.banner.show_message(f"Could not export the file: {error}", "error")
            return
        self.banner.show_message(f"Activity exported to {path}.", "success")

    def refresh(self) -> None:
        user = self.shell.user
        if user is None:
            return
        palette = PALETTES[self.shell.theme]
        service = self.shell.service
        accounts = service.get_accounts(user.id)
        selected = self.filter_box.currentData()
        self.filter_box.blockSignals(True)
        self.filter_box.clear()
        self.filter_box.addItem("All accounts", None)
        for account in accounts:
            self.filter_box.addItem(f"{account.type_label}  ({account.formatted_number})", account.id)
        index = self.filter_box.findData(selected)
        self.filter_box.setCurrentIndex(index if index >= 0 else 0)
        self.filter_box.blockSignals(False)

        rows = service.list_transactions(user.id, self.filter_box.currentData(), limit=200)
        self.table.setRowCount(len(rows))
        for row_index, transaction in enumerate(rows):
            values = (
                transaction.when,
                transaction.account_label,
                transaction.description,
                transaction.formatted_amount,
                transaction.formatted_balance,
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                if column >= 3:
                    item.setTextAlignment(_RIGHT)
                if column == 3:
                    color = palette["positive" if transaction.is_credit else "negative"]
                    item.setForeground(QBrush(QColor(color)))
                self.table.setItem(row_index, column, item)
        has_rows = bool(rows)
        self.table.setVisible(has_rows)
        self.empty.setVisible(not has_rows)
        if has_rows:
            self.table.setFixedHeight(min(330, 40 * len(rows) + 38))
        self._refresh_summary()

    def reset(self) -> None:
        self.table.setRowCount(0)
        self.banner.clear()
        clear_layout(self._summary_box)


# ------------------------------------------------------------------ profile

class ProfilePage(QWidget):
    def __init__(self, shell: BankShell):
        super().__init__()
        self.shell = shell
        self.setObjectName("Page")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)

        layout.addWidget(make_header("Profile", "Your personal details and password."))
        columns = QHBoxLayout()
        columns.setSpacing(16)

        details = Card(margins=(24, 20, 24, 20), spacing=12)
        details.body.addWidget(make_label("Personal details", "SectionTitle"))
        self._detail_values = {}
        for key, caption in (
            ("name", "Full name"),
            ("email", "Email"),
            ("phone", "Phone"),
            ("cnp", "Personal identification number (CNP)"),
            ("member", "Member since"),
        ):
            column = QVBoxLayout()
            column.setSpacing(2)
            column.addWidget(make_label(caption, "RowCaption"))
            value = make_label("", "RowValue")
            self._detail_values[key] = value
            column.addWidget(value)
            details.body.addLayout(column)
        details.body.addStretch()
        columns.addWidget(details, 1)

        right_column = QVBoxLayout()
        right_column.setSpacing(16)

        password_card = Card(margins=(24, 20, 24, 20), spacing=10)
        password_card.body.addWidget(make_label("Change password", "SectionTitle"))
        self.current_password = QLineEdit()
        self.current_password.setPlaceholderText("Current password")
        self.current_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.new_password = QLineEdit()
        self.new_password.setPlaceholderText("At least 8 characters")
        self.new_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.confirm_password = QLineEdit()
        self.confirm_password.setPlaceholderText("Repeat the new password")
        self.confirm_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.confirm_password.returnPressed.connect(self._change_password)
        password_card.body.addWidget(Field("Current password", self.current_password))
        password_card.body.addWidget(Field("New password", self.new_password))
        password_card.body.addWidget(Field("Confirm new password", self.confirm_password))
        password_card.body.addWidget(
            make_label(
                "Use at least 8 characters, with at least one letter and one digit.",
                "HintLabel",
                wrap=True,
            )
        )
        self.banner = Banner()
        password_card.body.addWidget(self.banner)
        button_row = QHBoxLayout()
        button_row.addStretch()
        button_row.addWidget(primary_button("Update password", self._change_password))
        password_card.body.addLayout(button_row)
        right_column.addWidget(password_card)

        spending_card = Card(margins=(24, 20, 24, 20), spacing=10)
        spending_card.body.addWidget(make_label("Daily spending limit", "SectionTitle"))
        self.spending_label = make_label("", "MutedText", wrap=True)
        spending_card.body.addWidget(self.spending_label)
        self.limit_edit = QLineEdit()
        self.limit_edit.setPlaceholderText("Limit in RON, for example 5000")
        self.limit_edit.returnPressed.connect(self._update_limit)
        spending_card.body.addWidget(Field("New limit (RON)", self.limit_edit))
        spending_card.body.addWidget(
            make_label(
                "The limit applies to withdrawals and transfers. Other currencies count at "
                "their RON value.",
                "HintLabel",
                wrap=True,
            )
        )
        limit_row = QHBoxLayout()
        limit_row.addStretch()
        limit_row.addWidget(primary_button("Update limit", self._update_limit))
        spending_card.body.addLayout(limit_row)
        right_column.addWidget(spending_card)
        columns.addLayout(right_column, 1)

        layout.addLayout(columns)
        layout.addStretch()

    def _change_password(self) -> None:
        user = self.shell.user
        if user is None:
            return
        self.banner.clear()
        try:
            self.shell.service.change_password(
                user.id,
                self.current_password.text(),
                self.new_password.text(),
                self.confirm_password.text(),
            )
        except BankError as error:
            self.banner.show_message(str(error), "error")
            return
        self.current_password.clear()
        self.new_password.clear()
        self.confirm_password.clear()
        self.banner.show_message(
            "Password updated. Use the new password the next time you log in.", "success"
        )

    def _update_limit(self) -> None:
        user = self.shell.user
        if user is None:
            return
        self.banner.clear()
        try:
            amount = parse_amount(self.limit_edit.text(), minimum=Decimal("0"))
            self.shell.service.set_daily_spend_limit(user.id, cents(amount))
        except BankError as error:
            self.banner.show_message(str(error), "error")
            return
        self.limit_edit.clear()
        self.refresh()
        self.banner.show_message(
            f"Daily spending limit updated to {format_money(cents(amount))}.", "success"
        )

    def refresh(self) -> None:
        if self.shell.user is None:
            return
        user = self.shell.service.get_user(self.shell.user.id)
        self._detail_values["name"].setText(user.full_name)
        self._detail_values["email"].setText(user.email)
        self._detail_values["phone"].setText(user.phone)
        self._detail_values["cnp"].setText(user.masked_cnp)
        self._detail_values["member"].setText(user.member_since)
        spending = self.shell.service.get_daily_spending(user.id)
        self.spending_label.setText(
            f"Spent today: {spending['spent']} of {spending['limit']}. "
            f"You can still spend {spending['remaining']} today."
        )
        self.limit_edit.setPlaceholderText(f"Current limit: {spending['limit']}")

    def reset(self) -> None:
        self.current_password.clear()
        self.new_password.clear()
        self.confirm_password.clear()
        self.limit_edit.clear()
        self.banner.clear()
