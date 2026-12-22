import math
import re
from datetime import datetime, timedelta

ARRIVAL_BUFFER = timedelta(minutes=90)
DEPARTURE_BUFFER = timedelta(minutes=180)
UNKNOWN_TRAVEL_MINUTES = 25

_DAYS = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]
_DAY = "(?:" + "|".join(_DAYS) + ")"
_DAY_LIST = rf"{_DAY}(?:-{_DAY})?(?:\s*,\s*{_DAY}(?:-{_DAY})?)*"
_TIME = r"\d{1,2}:\d{2}\s*-\s*\d{1,2}:\d{2}"
_RULE = re.compile(rf"(?:({_DAY_LIST})\s+)?(off|closed|{_TIME}(?:\s*,\s*{_TIME})*)")


def distance_km(a: dict, b: dict) -> float | None:
    if any(p.get(key) is None for p in (a, b) for key in ("lat", "lon")):
        return None
    lat_a, lat_b = math.radians(a["lat"]), math.radians(b["lat"])
    half_lat, half_lon = (lat_b - lat_a) / 2, math.radians(b["lon"] - a["lon"]) / 2
    h = math.sin(half_lat) ** 2 + math.cos(lat_a) * math.cos(lat_b) * math.sin(half_lon) ** 2
    return 2 * 6371 * math.asin(min(1, math.sqrt(h)))


def travel_minutes(a: dict, b: dict) -> int:
    # shortcut: straight-line distance at 20 km/h, use routed times if gaps prove too rough
    km = distance_km(a, b)
    return UNKNOWN_TRAVEL_MINUTES if km is None else math.ceil((10 + km * 3) / 5) * 5


def _minutes(clock: str) -> int:
    hours, minutes = map(int, clock.split(":"))
    if minutes > 59:
        raise ValueError(clock)
    return hours * 60 + minutes


def _weekly_hours(hours: str) -> list[list[tuple[int, int]]] | None:
    """Opening spans in minutes for Monday to Sunday, or None for syntax we don't handle."""
    # shortcut: weekday and time rules only, extend if many places use seasons or holidays
    if hours.strip() == "24/7":
        return [[(0, 1440)]] * 7
    week = [[] for _ in _DAYS]
    for rule in hours.strip().rstrip(";").split(";"):
        match = _RULE.fullmatch(rule.strip())
        if not match:
            return None
        spans = []
        for span in re.findall(_TIME, match[2]):
            try:
                opens, closes = map(_minutes, span.split("-"))
            except ValueError:
                return None
            if opens >= 1440 or closes > 2880:
                return None
            spans.append((opens, closes if closes > opens else closes + 1440))
        for days in (match[1] or "Mo-Su").split(","):
            first, _, last = days.strip().partition("-")
            start = _DAYS.index(first)
            for offset in range((_DAYS.index(last or first) - start) % 7 + 1):
                week[(start + offset) % 7] = spans
    return week


def is_open(hours: str | None, start: datetime, end: datetime) -> bool | None:
    """Whether a place is open for the whole visit. None means the hours are unknown."""
    week = _weekly_hours(hours) if isinstance(hours, str) else None
    if week is None:
        return None
    begin = start.hour * 60 + start.minute
    finish = begin + (end - start).total_seconds() / 60
    day = start.weekday()
    return any(
        opens <= begin + shift and finish + shift <= closes
        for weekday, shift in ((day, 0), (day - 1, 1440))
        for opens, closes in week[weekday]
    )


def parse_local_time(value: str | None) -> datetime | None:
    """A full local date and time. Returns None if either part is missing or invalid."""
    try:
        return datetime.fromisoformat(value).replace(tzinfo=None) if "T" in value else None
    except (TypeError, ValueError):
        return None


def flight_limits(
    flight: dict | None, landing_time: str | None = None, return_departure_time: str | None = None
) -> tuple[datetime | None, datetime | None]:
    """Earliest sightseeing start and latest end. Times the user gave override the flight offer's."""
    def moment(leg: int, segment: int, key: str) -> datetime | None:
        try:
            return parse_local_time(flight["itineraries"][leg]["segments"][segment][key])
        except (KeyError, IndexError, TypeError):
            return None

    lands = parse_local_time(landing_time) or moment(0, -1, "arrival_time")
    departs = parse_local_time(return_departure_time) or moment(1, 0, "departure_time")
    return lands and lands + ARRIVAL_BUFFER, departs and departs - DEPARTURE_BUFFER
