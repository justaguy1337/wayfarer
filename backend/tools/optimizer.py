import datetime

from tools.schedule_rules import distance_km, flight_limits, is_open, parse_local_time, travel_minutes

PACE_TARGETS = {"relaxed": 3, "moderate": 4, "packed": 6}

DEFAULT_DURATION_MINUTES = {
    "museum": 120,
    "nature": 90,
    "park": 90,
    "attraction": 90,
    "restaurant": 60,
    "food": 60,
    "shopping": 90,
    "entertainment": 120,
}
OUTDOOR_CATEGORIES = {"nature", "park", "attraction"}
WAIT_STEP = datetime.timedelta(minutes=30)
SHORT_WAIT_MINUTES = 60


def _duration_for(category: str | None) -> int:
    if category and category.lower() in DEFAULT_DURATION_MINUTES:
        return DEFAULT_DURATION_MINUTES[category.lower()]
    return 90


def _visit_time(place: dict) -> datetime.timedelta:
    return datetime.timedelta(minutes=_duration_for(place.get("category")))


def _next_visit(
    remaining: list[dict], previous: dict | None, clock: datetime.datetime, day_end: datetime.datetime
) -> tuple[dict, datetime.datetime, datetime.datetime] | None:
    """The best place that fits before day_end: open ones first, then nearest to the previous stop.
    Places that open much later wait until nothing else is left, so bars land in the evening.
    A day opens with the most outlying place, so the area around it is visited together."""
    located = [p for p in remaining if p.get("lat") is not None and p.get("lon") is not None]
    centre = {key: sum(p[key] for p in located) / len(located) for key in ("lat", "lon")} if located else {}
    best = None
    for place in remaining:
        arrival = clock + datetime.timedelta(minutes=travel_minutes(previous, place)) if previous else clock
        duration = _visit_time(place)
        if arrival + duration > day_end:
            continue
        start = arrival
        while start + duration <= day_end and is_open(place.get("opening_hours"), start, start + duration) is False:
            start += WAIT_STEP
        closed = start + duration > day_end
        if closed:
            start = arrival
        end = start + duration
        wait = (start - arrival).total_seconds() / 60
        distance = distance_km(previous or centre, place) or 0
        unlocated = place.get("lat") is None or place.get("lon") is None
        # 3 minutes per km matches travel_minutes, so waiting and travelling are weighed equally.
        rank = (closed, wait > SHORT_WAIT_MINUTES, unlocated, distance * 3 + wait if previous else -distance)
        if best is None or rank < best[0]:
            best = rank, (place, start, end)
    return best and best[1]


def optimize_itinerary(
    destination: str,
    start_date: str,
    end_date: str,
    places: list[dict],
    pace: str = "moderate",
    daily_start_time: str = "09:00",
    daily_end_time: str = "21:00",
    weather_by_date: dict | None = None,
    flight: dict | None = None,
    hotel: dict | None = None,
    rest_days: list[int] | None = None,
    landing_time: str | None = None,
    return_departure_time: str | None = None,
) -> dict:
    start = datetime.date.fromisoformat(start_date)
    end = datetime.date.fromisoformat(end_date)
    num_days = (end - start).days + 1
    if num_days < 1:
        return {"error": "end_date must be on or after start_date"}

    rest_days = set(rest_days or [])
    if any(not isinstance(day, int) or not 1 <= day <= num_days for day in rest_days):
        return {"error": "rest_days must contain day numbers within the trip"}
    for name, value in (("landing_time", landing_time), ("return_departure_time", return_departure_time)):
        if value and not parse_local_time(value):
            return {"error": f"{name} must be a local date and time, such as 2027-01-10T18:00"}
    target_per_day = PACE_TARGETS.get(pace, PACE_TARGETS["moderate"])
    weather_by_date = weather_by_date or {}

    earliest, latest = flight_limits(flight, landing_time, return_departure_time)
    opens = datetime.datetime.strptime(daily_start_time, "%H:%M").time()
    closes = datetime.datetime.strptime(daily_end_time, "%H:%M").time()
    windows = {}
    for day_num in range(1, num_days + 1):
        day = start + datetime.timedelta(days=day_num - 1)
        day_start, day_end = datetime.datetime.combine(day, opens), datetime.datetime.combine(day, closes)
        windows[day_num] = max(day_start, earliest or day_start), min(day_end, latest or day_end)
    shortest_visit = min(map(_visit_time, places), default=datetime.timedelta(minutes=90))
    remaining_days = sum(end - begin >= shortest_visit for day_num, (begin, end) in windows.items() if day_num not in rest_days)

    remaining = list(places)
    days = []
    for day_num, (clock, day_end) in windows.items():
        date = (start + datetime.timedelta(days=day_num - 1)).isoformat()
        weather = weather_by_date.get(date)
        if day_num in rest_days:
            days.append({"day_number": day_num, "date": date, "weather": weather, "activities": [], "rest_day": True})
            continue
        shortened = clock.time() != opens or day_end.time() != closes or clock.date() != day_end.date()
        if day_end - clock < shortest_visit:
            day = {"day_number": day_num, "date": date, "weather": weather, "activities": []}
            days.append({**day, "travel_day": True} if shortened else day)
            continue
        rainy = bool(weather and weather.get("rain_probability", 0) >= 70)

        # Shares what's left evenly, so early days don't use up the places and leave later ones empty.
        day_target = min(target_per_day, -(-len(remaining) // remaining_days))

        activities = []
        previous = None
        while remaining and len(activities) < day_target:
            visit = _next_visit(remaining, previous, clock, day_end)
            if visit is None:
                break
            place, visit_start, visit_end = visit
            category = (place.get("category") or "").lower()

            activity = {
                "place_id": place.get("place_id"),
                "name": place.get("name"),
                "category": category or None,
                "lat": place.get("lat"),
                "lon": place.get("lon"),
                "address": place.get("address"),
                "start_time": visit_start.strftime("%H:%M"),
                "end_time": visit_end.strftime("%H:%M"),
                "opening_hours": place.get("opening_hours"),
            }
            if is_open(place.get("opening_hours"), visit_start, visit_end) is False:
                activity["hours_warning"] = f"May be closed at this time. Listed hours: {place['opening_hours']}"
            if rainy and category in OUTDOOR_CATEGORIES:
                activity["weather_warning"] = (
                    f"{weather.get('rain_probability')}% rain chance forecast — consider an indoor alternative."
                )

            activities.append(activity)
            clock = visit_end
            previous = place
            remaining = [p for p in remaining if p is not place]

        day = {"day_number": day_num, "date": date, "weather": weather, "activities": activities}
        if shortened and remaining and not activities:
            day["travel_day"] = True
        days.append(day)
        remaining_days -= 1

    if all(day.get("travel_day") for day in days if not day.get("rest_day")) and len(rest_days) < num_days:
        return {"error": "The flight times leave no time for activities. Check that the flight matches the trip dates."}

    unknown = None
    if not earliest and not latest:
        unknown = "Flight times unknown, so the arrival and departure days are"
    elif not earliest:
        unknown = "Landing time unknown, so the arrival day is"
    elif not latest:
        unknown = "Return flight time unknown, so the departure day is"
    schedule_note = unknown and f"{unknown} planned in full. Share your times in the chat to adjust."

    return {
        "destination": destination,
        "start_date": start_date,
        "end_date": end_date,
        "pace": pace,
        "flight": flight,
        "hotel": hotel,
        "landing_time": landing_time,
        "return_departure_time": return_departure_time,
        "schedule_note": schedule_note,
        "days": days,
        "unscheduled_places": [{"name": p.get("name"), "place_id": p.get("place_id")} for p in remaining],
    }
