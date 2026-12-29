"""Daily AUD exchange-rate cache for converting provider prices.

Rates are reference rates from Frankfurter, expressed as foreign units per AUD.
The cache is deliberately separate from collection state so a failed request never
replaces the last usable rates with incomplete data.
"""

import json
import math
import os
import tempfile
from datetime import date
from pathlib import Path
from urllib.request import Request, urlopen

RATE_URL = "https://api.frankfurter.dev/v2/rates?base=AUD&quotes=USD,EUR"


def _validate(data):
    if not isinstance(data, dict):
        raise ValueError("Invalid exchange-rate cache")
    date.fromisoformat(data["fetched_on"])
    rates = data["rates"]
    for currency in ("USD", "EUR"):
        value = rates[currency]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            raise ValueError(f"Invalid {currency} exchange rate")
    return data


def _fetch():
    request = Request(RATE_URL, headers={"User-Agent": "MultiTCGTracker/2.0", "Accept": "application/json"})
    with urlopen(request, timeout=15) as response:
        return json.load(response)


def daily_rates(cache_path, today=None, fetch=None):
    """Return validated rates and whether an older cached copy was necessary.

    Raise ValueError if neither the service nor a valid cache is available. A
    caller must not treat foreign prices as AUD when conversion is unavailable.
    """
    today = today or date.today()
    path = Path(cache_path)
    try:
        with path.open(encoding="utf-8") as handle:
            cached = _validate(json.load(handle))
    except (OSError, ValueError, TypeError, KeyError):
        cached = None
    if cached and cached["fetched_on"] == today.isoformat():
        return cached, False
    try:
        rows = (fetch or _fetch)()
        rates = {row["quote"].upper(): row["rate"] for row in rows if row["base"].upper() == "AUD"}
        observed = {row["quote"].upper(): row["date"] for row in rows if row["base"].upper() == "AUD"}
        for currency in ("USD", "EUR"):
            date.fromisoformat(observed[currency])
        data = _validate({"fetched_on": today.isoformat(), "rates": rates, "observed_on": observed})
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".exchange-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(data, handle)
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        return data, False
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError):
        if cached:
            return cached, True
        raise ValueError("Exchange rates unavailable and no valid cached rates exist") from None


def to_aud(amount, currency, rates):
    """Convert a provider amount to AUD; reject unknown currencies."""
    currency = str(currency).upper()
    if currency == "AUD":
        return round(float(amount), 2)
    if currency not in ("USD", "EUR"):
        raise ValueError(f"Unsupported currency: {currency}")
    return round(float(amount) / rates["rates"][currency], 2)


def convert_card(card, rates, stale_rate=False):
    """Convert provider prices once, retaining their source currency and rate date."""
    from .core import apply_valuation

    currency = str(card.get("market_currency") or card.get("currency") or "USD").upper()
    if currency == "AUD":
        return apply_valuation(card)
    card["source_currency"] = currency
    card["source_price"] = card.get("price")
    if card.get("price") not in (None, "", "N/A"):
        card["price"] = to_aud(card["price"], currency, rates)
    # PriceCharting grades and comic ladders are always quoted in USD.
    if card.get("graded_market") is not None:
        card["graded_market"] = to_aud(card["graded_market"], "USD", rates)
    if card.get("grade_prices"):
        card["grade_prices"] = {
            grade: to_aud(value, "USD", rates) if value is not None else None
            for grade, value in card["grade_prices"].items()
        }
    card["market_currency"] = "AUD"
    card["currency"] = "AUD"
    card["exchange_rates"] = rates
    card["exchange_rate_stale"] = stale_rate
    return apply_valuation(card)
