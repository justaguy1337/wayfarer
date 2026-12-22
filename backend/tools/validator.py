import datetime

from tools.optimizer import PACE_TARGETS
from tools.schedule_rules import flight_limits, is_open, travel_minutes


def _parse(t: str) -> datetime.datetime:
    return datetime.datetime.strptime(t, "%H:%M")


def coverage_issues(itinerary: dict) -> list[dict]:
    days = itinerary.get("days") or []
    if not isinstance(days, list) or not days:
        return [{"type": "MISSING_DAYS", "day": None, "message": "The itinerary has no scheduled days."}]
    if any(not isinstance(day, dict) for day in days):
        return [{"type": "INVALID_DAYS", "day": None, "message": "Each itinerary day needs a date and its activities."}]

    issues = []
    try:
        start = datetime.date.fromisoformat(itinerary["start_date"])
        end = datetime.date.fromisoformat(itinerary["end_date"])
    except (KeyError, TypeError, ValueError):
        return [{"type": "INVALID_DATES", "day": None, "message": "Include valid start and end dates for the trip."}]
    if end < start:
        return [{"type": "INVALID_DATES", "day": None, "message": "The trip ends before it starts."}]

    scheduled = {day.get("day_number"): day.get("date") for day in days}
    for offset in range((end - start).days + 1):
        date = (start + datetime.timedelta(days=offset)).isoformat()
        if scheduled.get(offset + 1) != date:
            issues.append({
                "type": "MISSING_DAY",
                "day": offset + 1,
                "message": f"Include Day {offset + 1} for {date}.",
            })

    for day in days:
        if not day.get("activities") and not (day.get("rest_day") is True or day.get("travel_day") is True):
            day_num = day.get("day_number")
            issues.append({
                "type": "EMPTY_DAY",
                "day": day_num,
                "message": f"Day {day_num} has no activities. Add at least one researched activity.",
            })
    return issues


def _idle_minutes(day: dict, current: dict, following: dict, end: datetime.datetime, start: datetime.datetime) -> float:
    """Spare time between two activities, not counting travel or waiting for the next place to open."""
    arrival = end + datetime.timedelta(minutes=travel_minutes(current, following))
    try:
        visit_start = datetime.datetime.combine(datetime.date.fromisoformat(day["date"]), arrival.time())
        visit_end = visit_start + (_parse(following["end_time"]) - start)
        if is_open(following.get("opening_hours"), visit_start, visit_end) is False:
            return 0
    except (KeyError, TypeError, ValueError):
        pass  # reported elsewhere, so just measure the gap
    return (start - arrival).total_seconds() / 60


def validate_itinerary(itinerary: dict, budget: dict | None = None) -> dict:
    issues = coverage_issues(itinerary)
    if any(issue["type"] == "INVALID_DAYS" for issue in issues):
        return {"valid": False, "issues": issues}
    pace = itinerary.get("pace", "moderate")
    max_activities = PACE_TARGETS.get(pace, PACE_TARGETS["moderate"])

    earliest, latest = flight_limits(
        itinerary.get("flight"), itinerary.get("landing_time"), itinerary.get("return_departure_time")
    )

    for day in itinerary.get("days", []):
        day_num = day.get("day_number")
        activities = sorted(day.get("activities", []), key=lambda a: a.get("start_time", "00:00"))

        if len(activities) > max_activities:
            issues.append(
                {
                    "type": "TOO_MANY_ACTIVITIES",
                    "day": day_num,
                    "message": f"Day {day_num} has {len(activities)} activities, more than the '{pace}' pace target of {max_activities}.",
                }
            )

        for a in activities:
            try:
                start = _parse(a["start_time"])
                end = _parse(a["end_time"])
            except (KeyError, ValueError):
                issues.append({"type": "INVALID_SCHEDULE", "day": day_num, "message": f"Activity '{a.get('name')}' has an invalid or missing start/end time."})
                continue
            if end <= start:
                issues.append({"type": "INVALID_SCHEDULE", "day": day_num, "message": f"Activity '{a.get('name')}' ends before it starts."})

            if a.get("weather_warning"):
                issues.append({"type": "WEATHER_CONFLICT", "day": day_num, "message": f"'{a.get('name')}': {a['weather_warning']}"})

            try:
                date = datetime.date.fromisoformat(day["date"])
            except (KeyError, TypeError, ValueError):
                continue  # coverage_issues already reports the bad date
            start, end = datetime.datetime.combine(date, start.time()), datetime.datetime.combine(date, end.time())
            if (earliest and start < earliest) or (latest and end > latest):
                issues.append({"type": "FLIGHT_CONFLICT", "day": day_num, "message": f"'{a.get('name')}' is too close to the flight. Allow 90 minutes after landing and 3 hours before departure."})
            if is_open(a.get("opening_hours"), start, end) is False:
                issues.append({"type": "CLOSED", "day": day_num, "message": f"'{a.get('name')}' may be closed then. Listed hours: {a['opening_hours']}."})

        for i in range(len(activities) - 1):
            try:
                end_i = _parse(activities[i]["end_time"])
                start_next = _parse(activities[i + 1]["start_time"])
            except (KeyError, ValueError):
                continue
            if end_i > start_next:
                issues.append(
                    {
                        "type": "TIME_OVERLAP",
                        "day": day_num,
                        "message": f"'{activities[i]['name']}' overlaps with '{activities[i + 1]['name']}'.",
                    }
                )
            elif _idle_minutes(day, activities[i], activities[i + 1], end_i, start_next) > 90:
                issues.append(
                    {
                        "type": "EXCESSIVE_TRAVEL_GAP",
                        "day": day_num,
                        "message": f"Over 90 minutes of spare time between '{activities[i]['name']}' and '{activities[i + 1]['name']}'.",
                    }
                )

    if budget and budget.get("over_budget"):
        issues.append(
            {
                "type": "BUDGET_EXCEEDED",
                "day": None,
                "message": f"Total spend exceeds budget by {abs(budget.get('difference', 0))}.",
            }
        )

    return {"valid": len(issues) == 0, "issues": issues}
