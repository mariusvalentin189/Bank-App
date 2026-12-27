"""The signed-in part of My Bank: sidebar plus all banking pages."""

from datetime import date

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QBrush, QColor
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QComboBox,
    QDialog,
    QFrame,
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
from Core.models import DepositProduct
from Core.money import cents, format_money, parse_amount
from Core.products import DEPOSIT_PRODUCTS, product_for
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
        layout.addWidget(Field("Amount (RON)", self.amount))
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
            return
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
            f"{verb} {format_money(cents(amount))} {preposition} your {updated.type_label} "
            f"({updated.formatted_number})."
        )
        self.accept()


class BankShell(QWidget):
    def __init__(self, service, on_logout):
        super().__init__()
        self.service = service
        self.user = None
        self._on_logout = on_logout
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
            self.nav_group.addButton(button, index)
            button.clicked.connect(lambda checked=False, i=index: self.go_to(i))
            self.nav_buttons.append(button)
            layout.addWidget(button)

        layout.addStretch()
        layout.addWidget(make_button_logout(self._logout))
        return sidebar

    def _scroll(self, page: QWidget) -> QScrollArea:
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        area.setWidget(page)
        return area

    # -------------------------------------------------------------- navigation

    def set_user(self, user, notice=None) -> None:
        self.user = user
        self.avatar.setText(user.initials)
        self.user_name.setText(user.full_name)
        self.user_email.setText(shorten(user.email, 20))
        self.user_email.setToolTip(user.email)
        if notice:
            self.overview_page.banner.show_message(notice[0], notice[1])
        else:
            self.overview_page.banner.clear()
        self.go_to(PAGE_OVERVIEW)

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
        notice = self._settle()
        self._page_widgets[self.pages.currentIndex()].refresh()
        if notice:
            self.overview_page.banner.show_message(notice, "success")

    def _settle(self) -> str | None:
        settled = self.service.settle_term_deposits(self.user.id)
        if not settled:
            return None
        total = sum(deposit.expected_payout_cents for deposit in settled)
        return f"A term deposit matured and {format_money(total)} was paid into your account."

    def _logout(self) -> None:
        self._on_logout()


def make_button_logout(on_click) -> QPushButton:
    button = QPushButton("Log out")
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
        left.addWidget(make_label("Total balance", "TotalLabel"))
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
        available_col.addWidget(make_label("Available to spend", "MiniLabel"))
        self.available_value = make_label("0.00 RON", "MiniValue")
        available_col.addWidget(self.available_value)
        right.addLayout(available_col)
        deposits_col = QVBoxLayout()
        deposits_col.setSpacing(2)
        deposits_col.addWidget(make_label("In term deposits", "MiniLabel"))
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
        user = self.shell.user
        accounts = self.shell.service.get_accounts(user.id)
        dialog = AmountDialog(self, self.shell.service, user.id, kind, accounts)
        if dialog.exec():
            self.banner.show_message(dialog.result_text, "success")
        self.shell.refresh()

    def refresh(self) -> None:
        user = self.shell.user
        service = self.shell.service
        if user is None:
            return
        accounts = service.get_accounts(user.id)
        deposits = service.list_term_deposits(user.id)
        active = [deposit for deposit in deposits if deposit.is_active]
        available = sum(account.balance_cents for account in accounts)
        locked = sum(deposit.principal_cents for deposit in active)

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
        header_row.addWidget(secondary_button("+ Current account", lambda: self._open_account("Current")))
        header_row.addWidget(secondary_button("+ Savings account", lambda: self._open_account("Savings")))
        layout.addLayout(header_row)

        self.banner = Banner()
        layout.addWidget(self.banner)

        self._list = QVBoxLayout()
        self._list.setSpacing(14)
        layout.addLayout(self._list)
        layout.addStretch()

    def _open_account(self, account_type: str) -> None:
        try:
            account = self.shell.service.open_account(self.shell.user.id, account_type)
        except BankError as error:
            self.banner.show_message(str(error), "error")
            return
        self.banner.show_message(
            f"New {account.type_label.lower()} opened: {account.formatted_number}.", "success"
        )
        self.shell.refresh()

    def _change_balance(self, kind: str, account_id: int) -> None:
        user = self.shell.user
        accounts = self.shell.service.get_accounts(user.id)
        dialog = AmountDialog(self, self.shell.service, user.id, kind, accounts, account_id)
        if dialog.exec():
            self.banner.show_message(dialog.result_text, "success")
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
            badges.addWidget(make_label(f"Opened {account.opened_on}", "MutedText"))
            badges.addStretch()
            left.addLayout(badges)
            left.addWidget(make_label(account.formatted_number, "AccountNumber"))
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
                "Move money between your accounts or send it to another MyBank customer.",
            )
        )

        card = Card(margins=(24, 22, 24, 22), spacing=14)
        card.setMaximumWidth(660)

        self.from_box = QComboBox()
        self.from_box.currentIndexChanged.connect(self._rebuild_own_buttons)
        card.body.addWidget(Field("From account", self.from_box))

        self.to_edit = QLineEdit()
        self.to_edit.setPlaceholderText("16-digit account number")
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
        self.note = QLineEdit()
        self.note.setPlaceholderText("Optional, for example: rent")
        row.addWidget(Field("Amount (RON)", self.amount), 1)
        row.addWidget(Field("Note (optional)", self.note), 1)
        card.body.addLayout(row)

        self.banner = Banner()
        card.body.addWidget(self.banner)

        button_row = QHBoxLayout()
        button_row.addStretch()
        button_row.addWidget(primary_button("Send money", self._send))
        card.body.addLayout(button_row)

        layout.addWidget(card)
        layout.addStretch()

        self.amount.returnPressed.connect(self._send)
        self.to_edit.returnPressed.connect(self._send)

    def preset_from(self, account_id: int) -> None:
        self._preset_from = account_id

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
                f"{account.account_type}  -  {account.last4}",
                lambda checked=False, a=account: self.to_edit.setText(a.formatted_number),
            )
            self.own_row.addWidget(button)

    def _send(self) -> None:
        user = self.shell.user
        if user is None:
            return
        self.banner.clear()
        account_id = self.from_box.currentData()
        to_text = self.to_edit.text()
        amount_text = self.amount.text()
        try:
            self.shell.service.transfer(user.id, account_id, to_text, amount_text, self.note.text())
        except BankError as error:
            self.banner.show_message(str(error), "error")
            return
        amount = parse_amount(amount_text)
        target = _group_number("".join(to_text.split()))
        self.to_edit.clear()
        self.amount.clear()
        self.note.clear()
        self.shell.refresh()
        self.banner.show_message(f"Sent {format_money(cents(amount))} to account {target}.", "success")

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

    def reset(self) -> None:
        self.to_edit.clear()
        self.amount.clear()
        self.note.clear()
        self.banner.clear()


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

        products_row = QHBoxLayout()
        products_row.setSpacing(14)
        for product in DEPOSIT_PRODUCTS:
            products_row.addWidget(self._product_card(product), 1)
        layout.addLayout(products_row)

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
        self.amount.setPlaceholderText(f"At least {DEPOSIT_PRODUCTS[0].formatted_minimum}")
        row.addWidget(Field("From account", self.from_box), 4)
        row.addWidget(Field("Term", self.term_box), 2)
        row.addWidget(Field("Amount (RON)", self.amount), 2)
        form_card.body.addLayout(row)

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
        self._update_preview()

    def _product_card(self, product: DepositProduct) -> Card:
        card = Card(margins=(18, 16, 18, 16), spacing=4)
        card.body.addWidget(make_label(product.label, "AccountType"))
        card.body.addWidget(make_label(product.formatted_rate, "RateValue"))
        card.body.addWidget(make_label("interest per year", "RateCaption"))
        card.body.addSpacing(8)
        card.body.addWidget(make_label(f"Minimum {product.formatted_minimum}", "HintLabel"))
        example = format_money(product.interest_cents(100000))
        card.body.addWidget(make_label(f"1,000.00 RON earns {example}", "HintLabel", wrap=True))
        card.body.addStretch()
        return card

    def _update_preview(self) -> None:
        product = product_for(self.term_box.currentData())
        try:
            amount = parse_amount(self.amount.text(), minimum=product.min_amount)
        except BankError:
            self.preview.setText(
                f"Enter at least {product.formatted_minimum} to see the payout at maturity."
            )
            return
        principal = cents(amount)
        payout = product.payout_cents(principal)
        interest = payout - principal
        maturity = add_months(date.today(), product.months)
        self.preview.setText(
            f"At maturity on {_date_text(maturity)} you get {format_money(payout)}: "
            f"your {format_money(principal)} plus {format_money(interest)} interest."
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
        self._update_preview()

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
        top.addWidget(make_label("Show:", "HintLabel"))
        self.filter_box = QComboBox()
        self.filter_box.setMinimumWidth(250)
        self.filter_box.currentIndexChanged.connect(self._on_filter_changed)
        top.addWidget(self.filter_box)
        card.body.addLayout(top)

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
        layout.addStretch()

    def _on_filter_changed(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        user = self.shell.user
        if user is None:
            return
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
                    item.setForeground(QBrush(QColor("#15803D" if transaction.is_credit else "#B91C1C")))
                self.table.setItem(row_index, column, item)
        has_rows = bool(rows)
        self.table.setVisible(has_rows)
        self.empty.setVisible(not has_rows)
        if has_rows:
            self.table.setFixedHeight(min(430, 40 * len(rows) + 38))

    def reset(self) -> None:
        self.table.setRowCount(0)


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
        columns.addWidget(password_card, 1)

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

    def refresh(self) -> None:
        if self.shell.user is None:
            return
        user = self.shell.service.get_user(self.shell.user.id)
        self._detail_values["name"].setText(user.full_name)
        self._detail_values["email"].setText(user.email)
        self._detail_values["phone"].setText(user.phone)
        self._detail_values["cnp"].setText(user.masked_cnp)
        self._detail_values["member"].setText(user.member_since)

    def reset(self) -> None:
        self.current_password.clear()
        self.new_password.clear()
        self.confirm_password.clear()
        self.banner.clear()
