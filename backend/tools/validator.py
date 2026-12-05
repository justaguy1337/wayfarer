import datetime

from tools.optimizer import PACE_TARGETS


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
        if not day.get("activities") and day.get("rest_day") is not True:
            day_num = day.get("day_number")
            issues.append({
                "type": "EMPTY_DAY",
                "day": day_num,
                "message": f"Day {day_num} has no activities. Add at least one researched activity.",
            })
    return issues


def validate_itinerary(itinerary: dict, budget: dict | None = None) -> dict:
    issues = coverage_issues(itinerary)
    if any(issue["type"] == "INVALID_DAYS" for issue in issues):
        return {"valid": False, "issues": issues}
    pace = itinerary.get("pace", "moderate")
    max_activities = PACE_TARGETS.get(pace, PACE_TARGETS["moderate"])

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
            elif (start_next - end_i).total_seconds() / 60 > 90:
                issues.append(
                    {
                        "type": "EXCESSIVE_TRAVEL_GAP",
                        "day": day_num,
                        "message": f"Over 90 minutes of gap/travel between '{activities[i]['name']}' and '{activities[i + 1]['name']}'.",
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
