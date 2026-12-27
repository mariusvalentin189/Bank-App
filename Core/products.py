"""Term deposit products offered by the bank."""

from decimal import Decimal

from .errors import ValidationError
from .models import DepositProduct

DEPOSIT_PRODUCTS = (
    DepositProduct(months=3, annual_rate=Decimal("2.75"), min_amount=Decimal("100.00")),
    DepositProduct(months=6, annual_rate=Decimal("3.75"), min_amount=Decimal("100.00")),
    DepositProduct(months=12, annual_rate=Decimal("5.00"), min_amount=Decimal("100.00")),
)

MIN_DEPOSIT = Decimal("100.00")


def product_for(months) -> DepositProduct:
    """Return the product for a term in months, or raise ValidationError."""
    try:
        months = int(months)
    except (TypeError, ValueError):
        months = None
    for product in DEPOSIT_PRODUCTS:
        if product.months == months:
            return product
    valid = ", ".join(str(p.months) for p in DEPOSIT_PRODUCTS)
    raise ValidationError(f"Choose a valid term: {valid} months.")
