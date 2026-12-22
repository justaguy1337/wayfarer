from config import settings
from tools.http_client import ServiceError, request_json
from tools.schedule_rules import distance_km, travel_minutes

TOMTOM_ROUTING_BASE = "https://api.tomtom.com/routing/1/calculateRoute"
TOMTOM_MATRIX_BASE = "https://api.tomtom.com/routing/matrix/2"

MODE_MAP = {
    "car": "car",
    "drive": "car",
    "driving": "car",
    "walk": "pedestrian",
    "walking": "pedestrian",
    "pedestrian": "pedestrian",
    "bike": "bicycle",
    "bicycle": "bicycle",
    "transit": "car",  # TomTom has no public transit mode; approximate with car/pedestrian
}


ESTIMATE_NOTE = "These are straight-line estimates. Tell the user they are approximate."
NO_ROUTE = "TomTom found no route."


def _point(location: str) -> dict:
    try:
        lat, lon = map(float, location.split(","))
    except ValueError:
        raise ValueError(f"'{location}' is not a 'lat,lon' pair") from None
    return {"lat": lat, "lon": lon}


def _estimate(origin: str, destination: str) -> tuple[float, int]:
    a, b = _point(origin), _point(destination)
    return round(distance_km(a, b), 2), 0 if a == b else travel_minutes(a, b)


async def calculate_route(origin: str, destination: str, mode: str = "car") -> dict:
    """origin/destination are 'lat,lon' strings."""
    url = f"{TOMTOM_ROUTING_BASE}/{origin}:{destination}/json"
    problem = NO_ROUTE
    try:
        data = await request_json(
            "TomTom", "TOMTOM_API_KEY", "GET", url,
            params={"key": settings.tomtom_api_key, "travelMode": MODE_MAP.get(mode.lower(), "car")},
        )
        summary = data["routes"][0]["summary"]
        distance, minutes = round(summary["lengthInMeters"] / 1000, 2), round(summary["travelTimeInSeconds"] / 60, 1)
    except ServiceError as exc:
        distance, problem = None, str(exc)
    except (IndexError, KeyError, TypeError):
        distance = None

    route = {"origin": origin, "destination": destination, "mode": mode}
    if distance is None:
        distance, minutes = _estimate(origin, destination)
        return {**route, "distance_km": distance, "duration_minutes": minutes, "estimated": True, "note": f"{problem} {ESTIMATE_NOTE}"}
    return {**route, "distance_km": distance, "duration_minutes": minutes}


async def calculate_route_matrix(locations: list[str], mode: str = "car") -> dict:
    """locations is a list of 'lat,lon' strings. Returns an NxN duration/distance matrix."""
    points = [{"point": {"latitude": p["lat"], "longitude": p["lon"]}} for p in map(_point, locations)]
    problem = NO_ROUTE
    try:
        data = await request_json(
            "TomTom", "TOMTOM_API_KEY", "POST", TOMTOM_MATRIX_BASE, timeout=30,
            params={"key": settings.tomtom_api_key},
            json={
                "origins": points,
                "destinations": points,
                "options": {"travelMode": MODE_MAP.get(mode.lower(), "car"), "traffic": "historical", "departAt": "any"},
            },
        )
        cells = data.get("data") or []
    except ServiceError as exc:
        cells, problem = [], str(exc)

    routed = {(cell.get("originIndex"), cell.get("destinationIndex")): cell.get("routeSummary") for cell in cells}
    n = len(locations)
    duration_matrix = [[0] * n for _ in range(n)]
    distance_matrix = [[0] * n for _ in range(n)]
    estimated = False
    for i in range(n):
        for j in range(n):
            if i == j:
                continue
            route = routed.get((i, j))
            if route:
                duration_matrix[i][j] = round(route["travelTimeInSeconds"] / 60, 1)
                distance_matrix[i][j] = round(route["lengthInMeters"] / 1000, 2)
            else:
                distance_matrix[i][j], duration_matrix[i][j] = _estimate(locations[i], locations[j])
                estimated = True

    result = {
        "locations": locations,
        "mode": mode,
        "duration_minutes_matrix": duration_matrix,
        "distance_km_matrix": distance_matrix,
    }
    return {**result, "estimated": True, "note": f"{problem} {ESTIMATE_NOTE}"} if estimated else result
