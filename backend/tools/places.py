import re

from config import settings
from tools.geocode import features_in, find_area
from tools.http_client import request_json

GEOAPIFY_BASE = "https://api.geoapify.com/v2/places"
DETAILS_BASE = "https://api.geoapify.com/v2/place-details"


CATEGORY_MAP = {
    "anime": "entertainment.culture,commercial.gift_and_souvenir",
    "food": "catering.restaurant,catering.cafe",
    "nature": "natural,leisure.park",
    "museum": "entertainment.museum",
    "attraction": "tourism.attraction,tourism.sights",
    "shopping": "commercial.shopping_mall",
    "restaurant": "catering.restaurant",
    "temple": "tourism.sights.place_of_worship,religion.place_of_worship",
    "hiking": "natural,leisure.park,national_park",
    "bar": "catering.bar,catering.pub",
    "nightlife": "adult.nightclub,catering.bar",
    "beach": "beach",
    "zoo": "entertainment.zoo,entertainment.aquarium",
    "market": "commercial.marketplace",
    "art": "entertainment.culture.gallery,entertainment.museum",
    "castle": "tourism.sights.castle",
    "theme park": "entertainment.theme_park",
}
CANDIDATES = 100  # how many to choose the best known from; every 20 use one request of the daily allowance
DEFAULT_CATEGORIES = "tourism.attraction,tourism.sights,entertainment,catering.restaurant"

# Checked in order, so specific interests come before broad ones.
INTEREST_WORDS = {
    "theme park": "theme park|amusement park",
    "anime": "anime",
    "museum": "museum",
    "temple": "temple|shrine|church|mosque",
    "hiking": "hiking|hike|trail",
    "beach": "beach",
    "zoo": "zoo|aquarium",
    "castle": "castle",
    "nightlife": "nightlife|nightclub|club",
    "bar": "bar|pub",
    "food": r"\w*food(?:ie)?",
    "market": "market",
    "art": "art|galler(?:y|ie)",
    "nature": "nature|natural|park|garden",
    "shopping": "shopping|shop|mall",
    "restaurant": "restaurant",
    "attraction": r"attraction|landmark|sight\w*",
}

# The app's own labels, which set visit lengths and rain warnings. First match wins.
LABEL_PREFIXES = {
    "museum": ("entertainment.museum", "entertainment.culture.gallery"),
    "park": ("leisure.park",),
    "nature": ("natural", "national_park", "beach"),
    "restaurant": ("catering",),
    "shopping": ("commercial",),
    "entertainment": ("entertainment", "adult"),
    "attraction": ("tourism", "religion"),
}


def _resolve_categories(query: str | None, category: str | None) -> str | None:
    if category in CATEGORY_MAP:
        return CATEGORY_MAP[category]
    for text in (category, query):
        for key, words in INTEREST_WORDS.items():
            if text and re.search(rf"\b(?:{words})(?:s|es)?\b", text, re.IGNORECASE):
                return CATEGORY_MAP[key]
    return None


def _label(categories: list[str]) -> str | None:
    return next((label for label, prefixes in LABEL_PREFIXES.items() if any(c.startswith(prefixes) for c in categories)), None)


def _name(props: dict, language: str) -> str | None:
    raw = (props.get("datasource") or {}).get("raw") or {}
    # address_line1 comes last because it can be a street, or even a staircase, instead of the name.
    name = str(raw.get(f"name:{language[:2].lower()}") or props.get("name") or props.get("address_line1") or "") or None
    well_known = raw.get("wikidata") or any(c.startswith("tourism") for c in props.get("categories") or [])
    if not name or well_known:
        return name
    # The map's main name for a small place can be one nobody uses, so show the other one too.
    other = ((props.get("name_other") or {}).get("alt_name") or "").split(";")[0].strip()
    if not other or other.lower() in name.lower() or len(name + other) > 60 or other.isascii() != name.isascii():
        return name
    return f"{name} ({other})"


def _fame(props: dict) -> int:
    """How well known a place is. Famous ones have their name on the map in many languages."""
    raw = (props.get("datasource") or {}).get("raw") or {}
    return (
        sum(key.startswith("name:") for key in raw)
        + 2 * bool(raw.get("wikidata") or raw.get("wikipedia"))
        + 2 * ("tourism.attraction" in (props.get("categories") or []))
    )


def _slim_feature(props: dict, language: str = "en") -> dict:
    # Kept small because the AI reads every result.
    address = props.get("formatted") or ""
    if len(address) > 70:
        address = address[:67] + "..."
    return {
        "place_id": props.get("place_id"),
        "name": _name(props, language),
        "category": _label(props.get("categories") or []),
        "opening_hours": props.get("opening_hours"),
        "address": address,
        "lat": props.get("lat"),
        "lon": props.get("lon"),
        "distance_m": props.get("distance"),
    }


def _distinct(places: list[dict], language: str) -> list[dict]:
    """The first of each name. Large places are often on the map in several pieces."""
    first: dict[str, dict] = {}
    for props in places:
        if name := _name(props, language):
            first.setdefault(name.lower(), props)
    return list(first.values())


async def search_places(query: str, location: str, max_results: int = 10, category: str | None = None, language: str = "en") -> dict:
    area = await find_area(location)
    if not area:
        return {"error": f"Could not resolve location '{location}'"}
    categories = _resolve_categories(query, category)

    async def fetch(**where) -> list[dict]:
        data = await request_json(
            "Geoapify", "GEOAPIFY_API_KEY", "GET", GEOAPIFY_BASE,
            params={
                "categories": categories or DEFAULT_CATEGORIES,
                "lang": language[:2].lower(),
                "apiKey": settings.geoapify_api_key,
                **where,
            },
            timeout=40,  # a big city can take 15 seconds
        )
        return [f.get("properties") or {} for f in features_in(data)]

    too_big = {
        "location": location, "query": query, "results": [],
        "note": f"{location} is too big to search at once. Search two to four of its best-known towns for this "
                f"traveller separately, each as 'Town, {location}'.",
    }
    if area["is_big_island"]:
        return too_big

    centre = f"{area['lon']},{area['lat']}"
    around = {"filter": f"circle:{centre},15000"}
    inside = {"filter": f"place:{area['place_id']}"}
    # The best restaurant or shop is usually a close one. Sights are worth crossing a city for.
    stay_close = (categories or "").startswith(("catering", "commercial", "adult"))
    if area["place_id"] and (area["is_region"] or area["is_city"] and not stay_close):
        limit = max(CANDIDATES, max_results)
        places = await fetch(**inside, limit=limit)
        if area["is_region"] and len(places) >= limit:
            return too_big  # only one corner fits in a reply, so famous sights would be missing
        if len(places) < max_results:  # a small town, or a boundary the map service can't search properly
            places += await fetch(**around, limit=limit)
        places.sort(key=_fame, reverse=True)
    else:
        places = await fetch(**around, bias=f"proximity:{centre}", limit=max_results)

    places = _distinct(places, language)
    results = [_slim_feature(props, language) for props in places[:max_results]]
    found = {"location": location, "query": query, "results": results}
    if categories is None:
        found["note"] = "No specific category matched this query; these are general attractions."
    return found


async def get_place_details(place_id: str, language: str = "en") -> dict:
    data = await request_json(
        "Geoapify", "GEOAPIFY_API_KEY", "GET", DETAILS_BASE,
        params={"id": place_id, "lang": language[:2].lower(), "apiKey": settings.geoapify_api_key},
    )

    features = features_in(data)
    if not features:
        return {"error": "No details found for this place_id"}
    props = features[0].get("properties") or {}
    return {
        "place_id": place_id,
        "name": _name(props, language),
        "address": props.get("formatted"),
        "opening_hours": props.get("opening_hours"),
        "website": props.get("website"),
        "phone": props.get("contact", {}).get("phone") if props.get("contact") else None,
        "categories": props.get("categories", []),
        "wiki_and_media": props.get("wiki_and_media"),
    }


async def search_nearby(latitude: float, longitude: float, category: str = "attraction", radius: int = 1000, language: str = "en") -> dict:
    categories = CATEGORY_MAP.get(category, "tourism.attraction,catering.restaurant")
    data = await request_json(
        "Geoapify", "GEOAPIFY_API_KEY", "GET", GEOAPIFY_BASE,
        params={
            "categories": categories,
            "filter": f"circle:{longitude},{latitude},{radius}",
            "bias": f"proximity:{longitude},{latitude}",
            "limit": 10,
            "lang": language[:2].lower(),
            "apiKey": settings.geoapify_api_key,
        },
    )

    results = [_slim_feature(f.get("properties") or {}, language) for f in features_in(data)]
    return {"center": {"lat": latitude, "lon": longitude}, "radius_m": radius, "results": results}
