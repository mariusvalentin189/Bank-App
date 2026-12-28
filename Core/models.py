"""Read-only data classes for users, accounts, transactions, and term deposits."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP

from .money import CENT, CURRENCY, cents, format_money, from_cents

ACCOUNT_TYPES = ("Current", "Savings")
ACCOUNT_LABELS = {"Current": "Current account", "Savings": "Savings account"}

CURRENCIES = ("RON", "EUR", "USD")
CURRENCY_LABELS = {"RON": "Romanian Leu", "EUR": "Euro", "USD": "US Dollar"}
DEFAULT_CURRENCY = CURRENCY
DEFAULT_DAILY_LIMIT_CENTS = 500_000  # 5,000.00 RON

# Interest per year for money kept in an account (simple interest, paid monthly).
ACCOUNT_INTEREST_RATES = {"Current": Decimal("0.50"), "Savings": Decimal("2.00")}


def deposit_interest_cents(principal_cents: int, annual_rate: Decimal, months: int) -> int:
    """Interest for a term deposit or account: principal * rate% * months / 12, rounded to cents."""
    principal = from_cents(principal_cents)
    interest = principal * annual_rate / Decimal(100) * Decimal(months) / Decimal(12)
    return cents(interest.quantize(CENT, rounding=ROUND_HALF_UP))


@dataclass(frozen=True)
class User:
    id: int
    first_name: str
    last_name: str
    cnp: str
    phone: str
    email: str
    created_at: str
    daily_spent_cents: int = 0
    daily_spent_date: str | None = None
    daily_spend_limit_cents: int = DEFAULT_DAILY_LIMIT_CENTS

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}"

    @property
    def initials(self) -> str:
        return (self.first_name[:1] + self.last_name[:1]).upper()

    @property
    def masked_cnp(self) -> str:
        return f"{self.cnp[:6]}{'*' * 5}{self.cnp[-2:]}"

    @property
    def member_since(self) -> str:
        return _format_date(self.created_at)


@dataclass(frozen=True)
class Account:
    id: int
    user_id: int
    account_number: str
    account_type: str
    currency: str
    balance_cents: int
    created_at: str
    last_interest_date: str | None = None

    @property
    def type_label(self) -> str:
        return ACCOUNT_LABELS.get(self.account_type, self.account_type)

    @property
    def interest_rate(self) -> Decimal:
        return ACCOUNT_INTEREST_RATES.get(self.account_type, Decimal("0"))

    @property
    def formatted_interest_rate(self) -> str:
        return f"{self.interest_rate:.2f}%"

    @property
    def formatted_balance(self) -> str:
        return format_money(self.balance_cents, currency=self.currency)

    @property
    def formatted_number(self) -> str:
        number = self.account_number
        return " ".join(number[i:i + 4] for i in range(0, len(number), 4))

    @property
    def last4(self) -> str:
        return self.account_number[-4:]

    @property
    def opened_on(self) -> str:
        return _format_date(self.created_at)


@dataclass(frozen=True)
class Transaction:
    id: int
    account_id: int
    kind: str
    amount_cents: int
    description: str
    balance_after_cents: int
    created_at: str
    account_number: str = ""
    account_type: str = ""
    currency: str = DEFAULT_CURRENCY

    @property
    def formatted_amount(self) -> str:
        return format_money(self.amount_cents, sign=True, currency=self.currency)

    @property
    def formatted_balance(self) -> str:
        return format_money(self.balance_after_cents, currency=self.currency)

    @property
    def is_credit(self) -> bool:
        return self.amount_cents >= 0

    @property
    def account_label(self) -> str:
        if not self.account_number:
            return ""
        return f"{self.account_type} - {self.account_number[-4:]}"

    @property
    def when(self) -> str:
        return _format_datetime(self.created_at)


@dataclass(frozen=True)
class DepositProduct:
    months: int
    annual_rate: Decimal
    min_amount: Decimal

    @property
    def label(self) -> str:
        unit = "month" if self.months == 1 else "months"
        return f"{self.months} {unit}"

    @property
    def formatted_rate(self) -> str:
        return f"{self.annual_rate:.2f}%"

    @property
    def minimum_cents(self) -> int:
        return cents(self.min_amount)

    def interest_cents(self, principal_cents: int) -> int:
        return deposit_interest_cents(principal_cents, self.annual_rate, self.months)

    def payout_cents(self, principal_cents: int) -> int:
        return principal_cents + self.interest_cents(principal_cents)


@dataclass(frozen=True)
class TermDeposit:
    id: int
    user_id: int
    account_id: int
    account_number: str
    principal_cents: int
    term_months: int
    annual_rate: str
    start_date: str
    maturity_date: str
    status: str
    payout_cents: int | None
    settled_at: str | None
    currency: str = DEFAULT_CURRENCY

    @property
    def is_active(self) -> bool:
        return self.status == "active"

    @property
    def rate(self) -> Decimal:
        return Decimal(self.annual_rate)

    @property
    def formatted_principal(self) -> str:
        return format_money(self.principal_cents, currency=self.currency)

    @property
    def expected_payout_cents(self) -> int:
        if self.payout_cents is not None:
            return self.payout_cents
        return self.principal_cents + deposit_interest_cents(self.principal_cents, self.rate, self.term_months)

    @property
    def expected_interest_cents(self) -> int:
        return self.expected_payout_cents - self.principal_cents

    @property
    def formatted_payout(self) -> str:
        return format_money(self.expected_payout_cents, currency=self.currency)

    @property
    def formatted_interest(self) -> str:
        return format_money(self.expected_interest_cents, currency=self.currency)

    @property
    def title(self) -> str:
        return f"{self.term_months}-month deposit at {self.rate:.2f}%"

    @property
    def status_label(self) -> str:
        return {
            "active": "Active",
            "matured": "Paid out",
            "closed_early": "Closed early",
        }.get(self.status, self.status)

    @property
    def formatted_maturity(self) -> str:
        return _format_date(self.maturity_date)

    @property
    def formatted_settled(self) -> str:
        return _format_datetime(self.settled_at) if self.settled_at else ""


@dataclass(frozen=True)
class MonthlySummaryRow:
    """Money in and money out for one month, in one currency."""

    currency: str
    money_in_cents: int
    money_out_cents: int
    count: int

    @property
    def net_cents(self) -> int:
        return self.money_in_cents - self.money_out_cents

    @property
    def formatted_in(self) -> str:
        return format_money(self.money_in_cents, currency=self.currency)

    @property
    def formatted_out(self) -> str:
        return format_money(-self.money_out_cents, currency=self.currency)

    @property
    def formatted_net(self) -> str:
        return format_money(self.net_cents, currency=self.currency)


def _format_date(value: str) -> str:
    """'2026-12-27' or an ISO datetime -> '27 Dec 2026'."""
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return value or ""
    return parsed.strftime("%d %b %Y").lstrip("0")


def _format_datetime(value: str) -> str:
    """ISO datetime -> '27 Dec 2026, 14:05'."""
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return value or ""
    return parsed.strftime("%d %b %Y, %H:%M").lstrip("0")
