import math
import re

import httpx

FRANKFURTER_URL = "https://api.frankfurter.dev/v2/rate"
_CURRENCY_ALIASES = {
    "₹": "INR", "rupee": "INR", "rupees": "INR", "ruppes": "INR", "rs": "INR",
    "€": "EUR", "euro": "EUR", "euros": "EUR",
    "£": "GBP", "pounds": "GBP",
    "$": "USD", "us$": "USD", "us dollars": "USD", "dollars": "USD",
    "c$": "CAD", "canadian dollars": "CAD", "a$": "AUD", "australian dollars": "AUD",
    "swiss francs": "CHF", "yen": "JPY", "dirhams": "AED", "won": "KRW",
}
_CURRENCY_CODES = (
    "AED|ARS|AUD|BDT|BGN|BHD|BRL|CAD|CHF|CLP|CNY|COP|CZK|DKK|EGP|EUR|GBP|"
    "HKD|HUF|IDR|ILS|INR|ISK|JPY|KES|KRW|KWD|LKR|MAD|MXN|MYR|NOK|NPR|NZD|"
    "OMR|PEN|PHP|PKR|PLN|QAR|RON|RUB|SAR|SEK|SGD|THB|TRY|TWD|UAH|USD|VND|ZAR"
)
_CURRENCY_PATTERN = re.compile(
    r"(?<![a-z])(?:" + _CURRENCY_CODES + "|" +
    "|".join(map(re.escape, sorted(_CURRENCY_ALIASES, key=len, reverse=True))) +
    r")(?![a-z])", re.IGNORECASE,
)
_AMBIGUOUS_CODES = {"cop", "mad", "pen", "try"}


def preferred_currency(messages: list[dict]) -> str | None:
    for message in reversed(messages):
        if message["role"] == "user":
            content = re.split(r"\b(?:instead of|rather than|not in)\b", message.get("content") or "", maxsplit=1, flags=re.IGNORECASE)[0]
            matches = _CURRENCY_PATTERN.findall(content)
            for match in reversed(matches):
                if match.lower() not in _AMBIGUOUS_CODES or match.isupper():
                    return _CURRENCY_ALIASES.get(match.lower(), match.upper())
    return None


async def convert_currency(amount: float, from_currency: str, to_currency: str) -> dict:
    from_currency = from_currency.strip().upper()
    to_currency = to_currency.strip().upper()
    if not all(re.fullmatch(r"[A-Z]{3}", code) for code in (from_currency, to_currency)):
        return {"error": "Use three-letter currency codes."}
    if from_currency == to_currency:
        return {"amount": amount, "from_currency": from_currency, "to_currency": to_currency, "converted_amount": amount, "rate": 1.0}

    try:
        async with httpx.AsyncClient(timeout=8) as client:
            response = await client.get(f"{FRANKFURTER_URL}/{from_currency}/{to_currency}")
            response.raise_for_status()
            data = response.json()
            rate = float(data["rate"])
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        return {"error": f"No rate available for {from_currency} to {to_currency}"}
    if not math.isfinite(rate) or rate <= 0:
        return {"error": f"No rate available for {to_currency}"}

    return {
        "amount": amount,
        "from_currency": from_currency,
        "to_currency": to_currency,
        "converted_amount": round(amount * rate, 2),
        "rate": rate,
        "date": data.get("date"),
    }
