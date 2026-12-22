from config import settings
from tools.geocode import geocode
from tools.http_client import ServiceError, request_json
from tools.redirect_links import google_hotels_url

LITEAPI_URL = "https://api.liteapi.travel/v3.0/hotels/rates"
SEARCH_RADIUS_M = 8000


def _cheapest_rate(rate_entry: dict) -> tuple[float, str] | None:
    best = None
    for room_type in rate_entry.get("roomTypes") or []:
        for rate in room_type.get("rates") or []:
            total = ((rate.get("retailRate") or {}).get("total") or [{}])[0]
            amount = total.get("amount")
            if amount is None:
                continue
            if best is None or amount < best[0]:
                best = (amount, total.get("currency"))
    return best


async def search_hotels(
    location: str,
    check_in: str,
    check_out: str,
    guests: int = 1,
    max_price: float | None = None,
) -> dict:
    search_link = google_hotels_url("", location)
    try:
        coords = await geocode(location)
    except ServiceError as exc:
        return {"error": str(exc), "search_link": search_link}
    if not coords:
        return {"error": f"Could not resolve location '{location}'", "search_link": search_link}
    lat, lon = coords

    body = {
        "latitude": lat,
        "longitude": lon,
        "radius": SEARCH_RADIUS_M,
        "checkin": check_in,
        "checkout": check_out,
        "currency": "INR",
        "guestNationality": "IN",
        "occupancies": [{"adults": max(guests, 1)}],
        "timeout": 8,
    }

    try:
        data = await request_json(
            "LiteAPI", "LITEAPI_KEY", "POST", LITEAPI_URL,
            json=body, headers={"X-API-Key": settings.liteapi_key, "Content-Type": "application/json"},
        )
    except ServiceError as exc:
        return {"error": str(exc), "search_link": search_link}

    live = settings.liteapi_key.startswith("prod_")
    rates_by_hotel_id = {d.get("hotelId"): d for d in data.get("data") or []}

    hotels = []
    for h in data.get("hotels") or []:
        rate_entry = rates_by_hotel_id.get(h.get("id"))
        cheapest = _cheapest_rate(rate_entry) if rate_entry else None
        if cheapest is None:
            continue
        price, currency = cheapest
        if max_price is not None and price > max_price:
            continue
        hotels.append(
            {
                "name": h.get("name"),
                "address": h.get("address"),
                "lat": h.get("latitude"),
                "lon": h.get("longitude"),
                "rating": h.get("rating"),
                "stars": h.get("stars"),
                "price": round(price, 2),
                "currency": currency,
                "redirect_url": google_hotels_url(h.get("name") or "", location),
                "live_mode": live,
            }
        )

    hotels.sort(key=lambda x: x["price"])

    result = {
        "location": location,
        "check_in": check_in,
        "check_out": check_out,
        "guests": guests,
        "hotels": hotels[:10],
        "search_link": search_link,
    }
    if not live:
        result["note"] = "Test data: these rates are not real. Tell the user, and share the search_link for real prices."
    return result
