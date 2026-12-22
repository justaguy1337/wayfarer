def modify_itinerary(
    itinerary: dict,
    day_number: int,
    remove_activity_name: str | None = None,
    add_activity: dict | None = None,
) -> dict:
    """remove_activity matches any part of a name. add_activity needs its own start_time and end_time."""
    days = itinerary.get("days", [])
    day = next((d for d in days if d.get("day_number") == day_number), None)
    if day is None:
        return {"error": f"Day {day_number} not found in itinerary"}

    removed = None
    if remove_activity_name:
        needle = remove_activity_name.lower()
        activities = day.get("activities", [])
        for i, a in enumerate(activities):
            if needle in (a.get("name") or "").lower():
                removed = activities.pop(i)
                break
        if removed is None:
            return {"error": f"No activity matching '{remove_activity_name}' found on day {day_number}"}

    if add_activity:
        day.setdefault("activities", []).append(add_activity)
        day["activities"].sort(key=lambda a: a.get("start_time", "00:00"))
        day.pop("rest_day", None)
        day.pop("travel_day", None)

    return {"itinerary": itinerary, "removed": removed, "added": add_activity}


def rename_places(itinerary: dict, names: list[dict]) -> dict:
    """Renames places across the whole plan, e.g. to translate them. Everything else stays as it is."""
    new_names = {n["old"].casefold(): n["new"] for n in names if n.get("old") and n.get("new")}
    places = [a for day in itinerary.get("days", []) for a in day.get("activities", [])]
    places += itinerary.get("unscheduled_places") or []
    matched = set()
    for place in places:
        old = (place.get("name") or "").casefold()
        if old in new_names:
            place["name"] = new_names[old]
            matched.add(old)
    if not matched:
        return {"error": "None of those names are in the plan. Copy each old name exactly as the plan has it."}
    return {"itinerary": itinerary, "not_found": [n["old"] for n in names if n.get("old") and n["old"].casefold() not in matched]}
