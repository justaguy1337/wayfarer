"""Notes shown on the itinerary about lookups that failed or need checking."""

import json

SEARCHES = {
    # tool: (category, results key, name, link label)
    "search_flights": ("flights", "offers", "Flight search", "Search Google Flights"),
    "search_hotels": ("hotels", "hotels", "Hotel search", "Search Google Hotels"),
    "search_events": ("events", None, "Event search", None),
}


class Lookups:
    """What this trip's searches found or missed. Each city or route is tracked on its own."""

    def __init__(self, rows: list[dict] = ()):
        self.notices: dict[str, dict] = {}
        self.found: set[str] = set()
        self.failed: set[str] = set()
        calls = []
        for row in rows:
            if row["role"] == "assistant" and row["tool_calls"]:
                calls = list(row["tool_calls"])
            elif row["role"] == "tool" and calls:
                try:
                    self.record(row["name"], json.loads(calls.pop(0)["arguments"] or "{}"), json.loads(row["content"]))
                except (TypeError, ValueError):
                    continue

    def record(self, tool: str, args: dict, result: dict) -> None:
        if not isinstance(result, dict) or "already called" in str(result.get("error")):
            return
        if tool == "get_travel_requirements":
            text = "Check visa and entry rules on the destination's official embassy site before booking."
            self.notices["visa"] = {"id": "visa", "text": text}
        if tool not in SEARCHES:
            return

        category, results, name, label = SEARCHES[tool]
        place = f"{args.get('origin')}-{args.get('destination')}" if category == "flights" else str(args.get("location"))
        key = f"{category}:{place.lower()}"
        if not result.get("error") and (results is None or result.get(results)):
            for old in [k for k in self.failed if _same_place(k, key)]:
                self.failed.discard(old)
                self.notices.pop(old, None)
            self.found.add(key)
            return

        self.failed.add(key)
        if any(_same_place(k, key) for k in self.found):
            return  # an earlier search already gave usable results
        problem = "was unavailable" if result.get("error") else "found nothing"
        self.notices[key] = {"id": key, "text": f"{name} for {place.replace('-', ' to ')} {problem}."}
        if label and result.get("search_link"):
            self.notices[key].update(url=result["search_link"], label=label)

    def is_estimate(self, category: str, amount: float, known: list[dict]) -> bool:
        """Whether a cost is a guess: it matches no price found, and a search failed or never succeeded."""
        if any(same_amount(amount, item.get("price")) for item in known):
            return False
        return not known or any(key.startswith(category) for key in self.failed)


def _same_place(a: str, b: str) -> bool:
    """Treats "Sydney" and "Sydney CBD" as one place."""
    return a.split(":")[0] == b.split(":")[0] and (a.split(":", 1)[1] in b or b.split(":", 1)[1] in a)


def same_amount(a, b) -> bool:
    try:
        return abs(float(a) - float(b)) <= 0.01 * abs(float(b))
    except (TypeError, ValueError):
        return False


def weather_notice(itinerary: dict) -> list[dict]:
    days = itinerary.get("days", [])
    unchecked = 0
    for day in days:
        weather = day.get("weather")
        if not isinstance(weather, dict) or not (weather.get("forecast_available") or "rain_probability" in weather):
            unchecked += 1
    if not unchecked:
        return []
    scope = "" if unchecked == len(days) else f" for {unchecked} of {len(days)} days"
    return [{"id": "weather", "text": f"Weather not checked{scope}, so rain warnings may be missing. Ask again within 5 days of the trip."}]
