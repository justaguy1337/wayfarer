from config import settings
from tools.http_client import request_json

GEOCODE_URL = "https://api.geoapify.com/v1/geocode/search"


def features_in(data: dict) -> list[dict]:
    return [f for f in data.get("features") or [] if isinstance(f, dict)]


async def find_area(location: str) -> dict | None:
    """The place's centre, its id, and whether it is a city or something larger."""
    data = await request_json(
        "Geoapify", "GEOAPIFY_API_KEY", "GET", GEOCODE_URL,
        params={"text": location, "limit": 1, "apiKey": settings.geoapify_api_key},
    )
    features = features_in(data)
    if not features:
        return None
    try:
        lon, lat = features[0]["geometry"]["coordinates"]
    except (KeyError, TypeError, ValueError):
        return None
    props = features[0].get("properties") or {}
    kind = props.get("result_type")
    # Islands such as Bali are listed as landmarks, so their size shows that they are regions.
    box = features[0].get("bbox") or []
    size = max(box[2] - box[0], box[3] - box[1]) if len(box) == 4 else 0
    return {
        "lat": lat, "lon": lon, "place_id": props.get("place_id"), "is_city": kind == "city",
        "is_region": kind in ("county", "state", "country") or kind == "amenity" and size > 0.1,
        # The map service only searches part of these.
        "is_big_island": kind == "amenity" and size > 0.5,
    }


async def geocode(location: str) -> tuple[float, float] | None:
    area = await find_area(location)
    return (area["lat"], area["lon"]) if area else None
