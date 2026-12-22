import datetime

from config import settings
from tools.http_client import request_json

GEOCODE_URL = "https://api.openweathermap.org/geo/1.0/direct"
FORECAST_URL = "https://api.openweathermap.org/data/2.5/forecast"


async def get_weather(location: str, date: str) -> dict:
    """date is 'YYYY-MM-DD'. The free forecast covers about 5 days, so later dates get a note instead."""
    target_date = datetime.date.fromisoformat(date)
    geo = await request_json(
        "OpenWeather", "OPENWEATHER_API_KEY", "GET", GEOCODE_URL, expected=list,
        params={"q": location, "limit": 1, "appid": settings.openweather_api_key},
    )
    if not geo:
        return {"error": f"Could not resolve location '{location}'"}
    try:
        lat, lon = geo[0]["lat"], geo[0]["lon"]
    except (KeyError, TypeError):
        return {"error": f"Could not resolve location '{location}'"}

    days_out = (target_date - datetime.date.today()).days
    if days_out < 0 or days_out > 5:
        return {
            "location": location,
            "date": date,
            "note": (
                "Requested date is outside the 5-day forecast window supported by the "
                "free OpenWeather API. Treat as unconfirmed and re-check closer to the trip."
            ),
            "forecast_available": False,
        }

    data = await request_json(
        "OpenWeather", "OPENWEATHER_API_KEY", "GET", FORECAST_URL,
        params={"lat": lat, "lon": lon, "appid": settings.openweather_api_key, "units": "metric"},
    )

    day_entries = [e for e in data.get("list") or [] if e["dt_txt"].startswith(date)]
    if not day_entries:
        return {"location": location, "date": date, "forecast_available": False, "note": "No forecast entries for this date"}

    temps = [e["main"]["temp"] for e in day_entries]
    rain_probs = [e.get("pop", 0) * 100 for e in day_entries]
    conditions = [e["weather"][0]["main"] for e in day_entries]
    winds = [e["wind"]["speed"] for e in day_entries]

    return {
        "location": location,
        "date": date,
        "forecast_available": True,
        "temperature_min": round(min(temps), 1),
        "temperature_max": round(max(temps), 1),
        "condition": max(set(conditions), key=conditions.count),
        "rain_probability": round(max(rain_probs), 1),
        "wind_speed": round(sum(winds) / len(winds), 1),
    }
