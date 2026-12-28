"""Term deposit products offered by the bank.

Currently 1, 3, 6, 9, 12, 18, and 24 months. Interest is only paid into the
account that opened the deposit. See ROADMAP.md.
"""

from decimal import Decimal

from .errors import ValidationError
from .models import DepositProduct

DEPOSIT_PRODUCTS = (
    DepositProduct(months=1, annual_rate=Decimal("1.50"), min_amount=Decimal("100.00")),
    DepositProduct(months=3, annual_rate=Decimal("2.75"), min_amount=Decimal("100.00")),
    DepositProduct(months=6, annual_rate=Decimal("3.75"), min_amount=Decimal("100.00")),
    DepositProduct(months=9, annual_rate=Decimal("4.25"), min_amount=Decimal("100.00")),
    DepositProduct(months=12, annual_rate=Decimal("5.00"), min_amount=Decimal("100.00")),
    DepositProduct(months=18, annual_rate=Decimal("5.25"), min_amount=Decimal("500.00")),
    DepositProduct(months=24, annual_rate=Decimal("5.50"), min_amount=Decimal("1000.00")),
)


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
