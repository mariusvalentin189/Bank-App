"""Money helpers.

All amounts are stored as integer cents to avoid floating point errors.
The user interface shows them as "1,250.00 RON".
"""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from .errors import ValidationError

CENT = Decimal("0.01")
CURRENCY = "RON"
DEFAULT_MINIMUM = Decimal("0.01")
MAX_OPERATION = Decimal("1000000.00")


def cents(value) -> int:
    """Convert a Decimal (or number) to integer cents."""
    amount = value if isinstance(value, Decimal) else Decimal(str(value))
    return int((amount * 100).to_integral_value(rounding=ROUND_HALF_UP))


def from_cents(value_cents: int) -> Decimal:
    """Convert integer cents to a Decimal with two places."""
    return (Decimal(value_cents) / 100).quantize(CENT)


def format_money(value_cents: int, *, sign: bool = False, currency: str = CURRENCY) -> str:
    """Format cents for display, for example '1,250.00 RON' or '-50.00 EUR'."""
    amount = from_cents(abs(value_cents))
    prefix = ""
    if sign:
        if value_cents > 0:
            prefix = "+"
        elif value_cents < 0:
            prefix = "-"
    elif value_cents < 0:
        prefix = "-"
    return f"{prefix}{amount:,.2f} {currency}"


def parse_amount(value, *, minimum=DEFAULT_MINIMUM, maximum=MAX_OPERATION) -> Decimal:
    """Validate a user-entered amount and return it as a Decimal with two places."""
    if isinstance(value, str):
        cleaned = value.strip().replace(" ", "")
        if "," in cleaned and "." in cleaned:
            cleaned = cleaned.replace(",", "")
        else:
            cleaned = cleaned.replace(",", ".")
        if not cleaned:
            raise ValidationError("Enter an amount.")
        try:
            amount = Decimal(cleaned)
        except InvalidOperation:
            raise ValidationError("Enter a valid amount, for example 250.00.") from None
    elif isinstance(value, (int, Decimal)):
        amount = Decimal(value)
    elif isinstance(value, float):
        amount = Decimal(str(value))
    else:
        raise ValidationError("Enter an amount.")

    if not amount.is_finite():
        raise ValidationError("Enter a valid amount, for example 250.00.")
    if amount < 0:
        raise ValidationError("The amount cannot be negative.")
    try:
        rounded = amount.quantize(CENT)
    except InvalidOperation:
        raise ValidationError("The amount is too large.") from None
    if amount != rounded:
        raise ValidationError("Use at most 2 decimal places.")
    if rounded < minimum:
        raise ValidationError(f"The minimum amount is {cents(minimum):,.2f}.")
    if rounded > maximum:
        raise ValidationError(f"The maximum for one operation is {cents(maximum):,.2f}.")
    return rounded
