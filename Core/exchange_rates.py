"""Live exchange rates from the Frankfurter API (European Central Bank data).

The API is free and needs no key. Rates are quoted from RON to EUR and USD.
Set the environment variable BANK_APP_RATES_URL to use another address that
returns the same JSON shape. If the service cannot be reached, BankService
keeps the rates that are already saved in the database.
"""

import json
import os
from decimal import Decimal, ROUND_HALF_UP
from urllib.request import Request, urlopen

from .errors import ValidationError
from .models import CURRENCIES, DEFAULT_CURRENCY

RATES_URL = "https://api.frankfurter.dev/v1/latest?base={base}&symbols={symbols}"
USER_AGENT = "MyBank-demo/1.0"
TIMEOUT_SECONDS = 8
RATE_QUANT = Decimal("0.000001")


def fetch_live_rates(url: str | None = None, timeout: float = TIMEOUT_SECONDS):
    """Fetch live rates. Return ({currency: units per 1 RON}, rate date text)."""
    base = DEFAULT_CURRENCY
    symbols = ",".join(currency for currency in CURRENCIES if currency != base)
    url = url or os.environ.get("BANK_APP_RATES_URL") or RATES_URL.format(base=base, symbols=symbols)
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urlopen(request, timeout=timeout) as response:
        data = json.load(response)

    rates = data.get("rates") if isinstance(data, dict) else None
    if not isinstance(rates, dict):
        raise ValidationError("The exchange rate service sent an unexpected reply.")

    per_ron = {base: Decimal("1")}
    for currency in CURRENCIES:
        if currency == base:
            continue
        try:
            value = Decimal(str(rates[currency]))
        except (KeyError, TypeError, ArithmeticError):
            raise ValidationError(
                f"The exchange rate service did not return a rate for {currency}."
            ) from None
        if not value.is_finite() or value <= 0:
            raise ValidationError(
                f"The exchange rate service returned a bad rate for {currency}."
            )
        per_ron[currency] = value
    rate_date = str(data.get("date") or "")
    return per_ron, rate_date


def pair_rate(per_ron: dict, from_currency: str, to_currency: str) -> Decimal:
    """Rate from one currency to another, calculated from the RON values."""
    if from_currency == to_currency:
        return Decimal("1")
    rate = Decimal(str(per_ron[to_currency])) / Decimal(str(per_ron[from_currency]))
    return rate.quantize(RATE_QUANT, rounding=ROUND_HALF_UP)
