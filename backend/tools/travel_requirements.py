from tools.web_search import web_search


async def get_travel_requirements(nationality: str, destination: str, travel_date: str) -> dict:
    query = f"{destination} visa and entry requirements for {nationality} citizens {travel_date[:4]} official embassy"
    try:
        raw = await web_search(query, 8)
    except Exception as exc:
        return {"error": f"Web search was unavailable ({type(exc).__name__}). Tell the user to check visa rules on the destination's official embassy site."}

    sources = [
        {"title": r.get("title"), "summary": r.get("body"), "source_url": r.get("href")}
        for r in raw
    ]
    return {
        "nationality": nationality,
        "destination": destination,
        "travel_date": travel_date,
        "sources": sources,
        "note": (
            "These are web-search leads, not a guarantee. Prioritize official government/embassy/"
            "immigration sites in the results above, and tell the user to verify before booking."
        ),
    }
