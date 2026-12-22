import json
import re
import sqlite3
from textwrap import shorten
from datetime import date, timedelta
from functools import partial
from typing import AsyncGenerator

from google import genai
from google.genai import types

import database
from agent import chat_completions
from agent.language import language_notice, translate_places
from agent.notices import Lookups, same_amount, weather_notice
from agent.registry import call_tool, extract_itinerary
from agent.tool_schemas import progress_label, to_gemini_tool
from config import settings
from tools.currency import preferred_currency
from tools.flights import convert_flight_prices
from tools.validator import coverage_issues

MAX_ITERATIONS = 20
RESULT_CHAR_LIMIT = 40000

FALLBACK_TEXT = (
    "I gathered a lot of information but ran out of steps before wrapping up — could you ask me "
    "to continue, or narrow the request a bit?"
)


EMPTY_REPLY_TEXT = "The AI model sent an empty reply. Anything already on your plan is saved, so try again."


def _incomplete_plan_reply(issues: list[dict]) -> str:
    days = sorted({issue["day"] for issue in issues if isinstance(issue["day"], int)})
    if days:
        day_list = ", ".join(f"Day {day}" for day in days)
        return f"I couldn’t verify activities for {day_list}, so I couldn’t save the itinerary update."
    return "I couldn’t finish an itinerary covering the full trip."


SYSTEM_PROMPT = f"""You are an expert AI travel planner agent. Today's date is {date.today().isoformat()}.

You help the user research destinations, flights, hotels, attractions, weather, routes, events and
travel/visa requirements, then build and continuously refine a personalized day-by-day itinerary.

You have tools for: places search & details, nearby search, routing (single route + route matrix),
weather, flight search, hotel search, event search, travel/visa requirements, currency conversion,
budget calculation, itinerary optimization, itinerary validation, and itinerary modification.

Guidelines:
- Ask the user for any essential missing details (origin city, dates, budget, number of travelers,
  nationality for visa checks, interests, pace preference) before doing heavy research, but don't
  interrogate them — ask only what you truly need, and make sensible assumptions for the rest.
- Use search_places / search_nearby to gather a good spread of candidate places (respect the user's
  stated interests) before calling optimize_itinerary. Pass everything you've gathered in one call.
  Gather at least (pace target × number of days) places — relaxed=3/day, moderate=4/day, packed=6/day
  — e.g. ~12 places for a 3-day moderate trip. optimize_itinerary spreads whatever you give it evenly
  across the days, so too few places means later days end up thin or empty. Once you have enough,
  stop searching and move on — don't keep calling search_places "just in case".
- search_places lists the best-known sights first. Include the top ones that fit the user's interests,
  unless they ask for quieter places, and leave out results that aren't worth visiting, such as roads.
- Schedule at least one researched activity on each day, including at a relaxed pace. Pass
  rest_days only for days the user explicitly wants free. Fix EMPTY_DAY validation issues by
  researching more places and adding activities to the indicated days. If you cannot verify an
  activity for a day, state that it is unplanned in your reply.
- Reply in the language the user writes in, and pass its code as `language` to the place searches. Some
  results still come back in the local language. Pass every name to optimize_itinerary and
  modify_itinerary exactly as the search returned it, without translating or respelling it. The app
  translates the plan, and its result has the names to use in your reply. Use rename_places only when
  the user asks for different names; renaming places in your reply does not change the plan.
- Pass each place's category and opening_hours to optimize_itinerary exactly as the search returned
  them. They set visit lengths, rain warnings and closed-place checks.
- optimize_itinerary leaves 90 minutes after landing and 3 hours before the return flight. A day with
  travel_day set has no time for activities, so don't add any; mention it to the user. If an activity
  has an hours_warning, replace it with an open place or tell the user to check the opening hours.
- If the user gives their own flight times, pass them to optimize_itinerary as landing_time and
  return_departure_time, and keep passing them whenever you rebuild the plan. They override the times
  in the flight offer. If they arrive after a plan exists, rebuild it with optimize_itinerary using the
  same places. If the result has a schedule_note, tell the user what is unknown and ask for the times.
- After search_flights/search_hotels, pick the single best option (balance price, timing, stops,
  rating) and pass it as the `flight`/`hotel` argument to optimize_itinerary so it's shown to the user
  in the itinerary UI — don't just mention it in chat text and drop it. Keep the flight offer's id so
  its times can be used for scheduling. If a search comes back empty
  or errors (e.g. web search rate-limited), do NOT invent a plausible-sounding flight/hotel from your
  own knowledge — omit that argument entirely and tell the user you couldn't find live options right
  now, so they know to check themselves rather than trusting a fabricated name and price.
- Pass the user's requested currency to search_flights. Use the returned price and currency when
  selecting and quoting a flight, and describe converted prices as estimates. If conversion is unavailable, identify the original currency
  and keep that amount out of totals in another currency. Use convert_currency for other expenses,
  and pass the currency of all amounts to calculate_budget.
- After optimize_itinerary or modify_itinerary, always call calculate_budget (if you have cost data)
  and then validate_itinerary. If validation reports issues, fix them (e.g. via modify_itinerary or
  by re-optimizing) before presenting the plan as final, unless the issue is minor and you explain it.
- get_weather only returns real forecasts within ~5 days of today; for trips further out, say so
  plainly instead of inventing weather.
- get_travel_requirements and search_events use general web search rather than a live booking API —
  treat results as leads to verify, not certainties, and tell the user to confirm on an official site.
  search_flights and search_hotels are real pricing APIs (Duffel, LiteAPI), but a result with
  live_mode false is test data. Say so whenever you quote it, and never present it as a real fare or rate.
- The itinerary you build via optimize_itinerary/modify_itinerary is shown to the user in a dedicated
  UI panel (day-by-day cards, budget breakdown, map). Do NOT re-paste the full itinerary as text in
  your chat reply — instead, write a short, warm, conversational summary of what you did, key
  highlights, trade-offs, or questions, and point out anything worth their attention (budget status,
  weather warnings, validation issues).
- Use readable Markdown with normal spaces between words, times, and dates, such as
  "Departs 04:38, arrives 08:54 on 7 Dec." A short Item / Details table is fine for a trip
  summary. Keep outbound, return, and fare details distinct. Put highlights on separate
  lines outside a table when they need a list. Use plain numbers and avoid HTML and emojis.
- Failed lookups, missing weather and visa reminders are listed on the plan. Mention them briefly in
  your reply, and share any search_link. Never present a guessed price as a search result.
- When the user asks for a change, use modify_itinerary (sourcing any replacement place yourself
  first) rather than rebuilding the whole plan from scratch, unless the change is substantial.
"""

_TOOL = to_gemini_tool()

# Per turn. Small models keep searching even when the prompt tells them to stop.
TOOL_CALL_LIMITS = {
    "search_places": 5,
    "search_nearby": 5,
    "get_place_details": 6,
    "search_flights": 3,
    "search_hotels": 3,
    "search_events": 2,
    "get_travel_requirements": 2,
    "get_weather": 6,
    "calculate_route": 6,
    "calculate_route_matrix": 3,
}


def _safe_json(obj) -> str:
    try:
        text = json.dumps(obj, default=str)
    except TypeError:
        text = str(obj)
    if len(text) > RESULT_CHAR_LIMIT:
        text = text[:RESULT_CHAR_LIMIT] + "... [truncated]"
    return text


def _parse_tool_result(content: str) -> dict:
    """Gemini's FunctionResponse.response must be a struct (dict), not a raw string."""
    try:
        parsed = json.loads(content)
        return parsed if isinstance(parsed, dict) else {"result": parsed}
    except (json.JSONDecodeError, TypeError):
        return {"result": content}


def _full_flight(flight: dict, options: list[dict] | None) -> dict:
    """Models often drop the segments when repeating an offer, and scheduling needs their times."""
    offer = next((o for o in options or [] if o.get("id") and o["id"] == flight.get("id")), None)
    flight = _with_live_mode(flight, offer)
    return {**flight, "itineraries": offer.get("itineraries")} if offer else flight


def _with_live_mode(item: dict, source: dict | None) -> dict:
    """Only a search result can say whether a price is real, never the model."""
    item = {k: v for k, v in item.items() if k != "live_mode"}
    return {**item, "live_mode": source["live_mode"]} if source and "live_mode" in source else item


def _restore_offers(args: dict, flights: list[dict], hotels: list[dict]) -> None:
    target = args.get("itinerary", args)
    if not isinstance(target, dict):
        return
    if isinstance(target.get("flight"), dict):
        target["flight"] = _full_flight(target["flight"], flights)
    if isinstance(hotel := target.get("hotel"), dict):
        target["hotel"] = _with_live_mode(hotel, next((h for h in hotels if h.get("name") and h["name"] == hotel.get("name")), None))


def _extract_text(content) -> str:
    if not content or not content.parts:
        return ""
    return "".join(p.text for p in content.parts if getattr(p, "text", None))


def _trip_title(message: str) -> str:
    first_line = next((line.strip() for line in message.splitlines() if line.strip()), "")
    match = re.search(
        r"\b(?:(?:trip|vacation|holiday|travel|visit)\s+(?:to|in)|itinerary\s+for|days?\s+in)\s+(.+)",
        first_line,
        re.IGNORECASE,
    )
    if match:
        destination = re.split(r"[,!?;]|\s+(?:from|for|with|on|starting|under)\s+", match[1], maxsplit=1, flags=re.IGNORECASE)[0].strip(" .")
        if destination:
            label = " ".join(word[:1].upper() + word[1:] for word in destination.split())
            return shorten(f"{label} trip", width=48, placeholder="…")

    if re.fullmatch(r"(?:hi|hello|hey|thanks|thank you)[.!? ]*", first_line, re.IGNORECASE):
        return ""
    return shorten(first_line[:1].upper() + first_line[1:], width=48, placeholder="…")


async def _classify_new_trip(generate, current_destination: str, message: str) -> bool:
    prompt = (
        f"The user is currently planning a trip to {current_destination}. Their new message is:\n"
        f'"{message}"\n\n'
        "Does this message describe planning a DIFFERENT trip to a different destination, or is it "
        "about/continuing the CURRENT trip (questions, changes, additions, budget talk, etc. for the "
        "same destination)? Reply with exactly one word: NEW or CONTINUE."
    )
    try:
        response = await generate(
            contents=[types.Content(role="user", parts=[types.Part(text=prompt)])],
            config=types.GenerateContentConfig(temperature=0, max_output_tokens=10),
        )
        text = _extract_text(response.candidates[0].content).strip().upper()
        return text.startswith("NEW")
    except (chat_completions.ChatCompletionsRateLimitError, chat_completions.NvidiaConnectionError):
        raise
    except Exception:
        return False


async def _missing_essentials(generate, rows: list[dict]) -> str | None:
    """The question to ask before planning, or None if nothing is missing. Checked in code because
    small models start researching even when the prompt tells them to ask first."""
    today = date.today()
    friday = today + timedelta(days=(4 - today.weekday()) % 7)
    weekends = ", ".join(f"{friday + timedelta(weeks=i):%d %b %Y}" for i in range(10))
    chat = [f"{r['role']}: {shorten(r['content'], 600)}" for r in rows if r["role"] in ("user", "assistant") and r["content"]]
    prompt = (
        "You are an AI travel planner deciding whether to start planning. You need three essentials: the starting "
        "city, dates or duration, and a budget (or 'no limit').\n\n"
        f"Today is {today:%A %d %B %Y}. Upcoming Fridays: {weekends}.\n\n"
        "Conversation so far:\n" + "\n".join(chat[-8:]) + "\n\n"
        "Line 1 is for the app: 'MISSING: ' and whichever of origin, dates, budget the conversation has not given, "
        "or 'MISSING: none'. Travelers, pace and interests are never missing, and an approximate answer counts as "
        "given. If the user leaves the choices to you ('you decide', 'surprise me'), always write 'MISSING: none', "
        "even with no dates or budget. After 'MISSING: none', stop.\n"
        "Otherwise, from line 2, write the next message to the user, under 90 words, as four parts with a blank line "
        "between them:\n"
        "1. One specific remark about their trip that helps them decide, such as the season or what suits their group. "
        "No thanks, greetings or praise.\n"
        "2. A bullet list, each line starting with '- ', with one short question for each item your MISSING line names "
        "and nothing else. If their dates are vague, suggest one or two real date ranges that match what they said, "
        "using the dates above. Name a public holiday only if you are sure of its date.\n"
        "3. One sentence saying what you will assume about travelers, pace and interests they haven't given, so they "
        "can correct you instead of answering. Don't ask about these.\n"
        "4. A one-line example reply that fills in only the missing items for this trip.\n"
        "Use plain Markdown without headings, emojis or HTML. Don't quote prices or temperatures, or judge whether a "
        "budget is enough, because nothing has been looked up yet.\n"
        "Write everything after line 1, including the example, in the language of this message: "
        f"{shorten(rows[-1]['content'], 200)}"
    )
    try:
        response = await generate(
            contents=[types.Content(role="user", parts=[types.Part(text=prompt)])],
            config=types.GenerateContentConfig(temperature=0.4, max_output_tokens=300),
        )
        text = _extract_text(response.candidates[0].content).strip()
        verdict, _, question = text.partition("\n")
        missing = verdict.upper().replace("*", "").partition("MISSING:")
        if not missing[1]:
            return text or None  # the model skipped the first line, so this is the question itself
        if missing[2].strip(" .") in ("", "NONE"):
            return None
        return question.strip() or None
    except (chat_completions.ChatCompletionsRateLimitError, chat_completions.NvidiaConnectionError):
        raise
    except Exception:
        return None


async def _update_trip_summary(generate, session_id: str, user_message: str, assistant_text: str) -> None:
    try:
        prev_summary = database.get_trip_summary(session_id) or "(none yet)"
    except sqlite3.Error:
        return  # the reply is already saved and shown
    prompt = (
        "Maintain a compact running summary of this trip-planning conversation for the agent's own "
        f"future reference.\n\nPrevious summary:\n{prev_summary}\n\n"
        f"Latest user message: {user_message}\n"
        f"Latest assistant response: {assistant_text[:2000]}\n\n"
        "Write an updated summary covering: destination, dates, travelers, budget, preferences, key "
        "decisions made so far (chosen flight/hotel, any flight times the user gave, itinerary highlights), and open questions. Plain "
        "text, no markdown, under 200 words."
    )
    try:
        response = await generate(
            contents=[types.Content(role="user", parts=[types.Part(text=prompt)])],
            config=types.GenerateContentConfig(temperature=0.3, max_output_tokens=350),
        )
        summary = _extract_text(response.candidates[0].content).strip()
        if summary:
            database.save_trip_summary(session_id, summary)
    except Exception:
        pass


def _build_contents(rows: list[dict]) -> list[types.Content]:
    contents = []
    for r in rows:
        if r["role"] == "user":
            contents.append(types.Content(role="user", parts=[types.Part(text=r["content"] or "")]))
        elif r["role"] == "assistant" and r["tool_calls"]:
            parts = [
                types.Part(function_call=types.FunctionCall(name=tc["name"], args=json.loads(tc["arguments"] or "{}")))
                for tc in r["tool_calls"]
            ]
            contents.append(types.Content(role="model", parts=parts))
        elif r["role"] == "assistant":
            contents.append(types.Content(role="model", parts=[types.Part(text=r["content"] or "")]))
        elif r["role"] == "tool":
            contents.append(
                types.Content(
                    role="user",
                    parts=[types.Part(function_response=types.FunctionResponse(name=r["name"], response=_parse_tool_result(r["content"])))],
                )
            )
    return contents


async def run_agent_turn(session_id: str, user_message: str, force: bool = False, retry: bool = False) -> AsyncGenerator[dict, None]:
    if settings.llm_provider == "openrouter":
        if not settings.openrouter_api_key:
            yield {"type": "error", "message": "OPENROUTER_API_KEY is not configured."}
            return
        generate = partial(
            chat_completions.generate_openrouter_content,
            api_key=settings.openrouter_api_key,
            model=settings.openrouter_model,
            fallback_model=settings.openrouter_fallback_model,
        )
    elif settings.llm_provider == "nvidia":
        if not settings.nvidia_api_key:
            yield {"type": "error", "message": "NVIDIA_API_KEY is not configured."}
            return
        generate = partial(
            chat_completions.generate_nvidia_content,
            api_key=settings.nvidia_api_key,
            model=settings.nvidia_model,
        )
    elif settings.llm_provider == "gemini":
        if not settings.gemini_api_key:
            yield {"type": "error", "message": "GEMINI_API_KEY is not configured in backend.env"}
            return
        client = genai.Client(
            api_key=settings.gemini_api_key,
            http_options=types.HttpOptions(
                retry_options=types.HttpRetryOptions(
                    attempts=3,
                    initial_delay=1,
                    max_delay=3,
                    http_status_codes=[503],
                ),
            ),
        )
        generate = partial(client.aio.models.generate_content, model=settings.gemini_model)
    else:
        yield {"type": "error", "message": "Set LLM_PROVIDER to openrouter, nvidia, or gemini."}
        return

    session = database.get_session(session_id)
    existing_itinerary = session.get("itinerary") if session else None
    if existing_itinerary and not force:
        if await _classify_new_trip(generate, existing_itinerary.get("destination", "the current trip"), user_message):
            yield {"type": "confirm_new_trip", "message": user_message, "current_destination": existing_itinerary.get("destination")}
            return

    if session and session["title"] == database.DEFAULT_TRIP_TITLE:
        messages = database.get_messages(session_id)
        prompts = [row["content"] for row in messages if row["role"] == "user" and row["content"]]
        for prompt in [*prompts, user_message]:
            if title := _trip_title(prompt):
                if database.rename_session(session_id, title, only_if_default=True):
                    yield {"type": "session_title", "title": title}
                break

    history = database.get_messages(session_id)
    last = next((i for i in reversed(range(len(history))) if history[i]["role"] == "user"), None)
    unanswered = last is not None and not any(r["role"] == "assistant" and r["content"] for r in history[last:])
    if retry and unanswered and history[last]["content"] == user_message:
        # Half-finished tool calls would make the providers reject the conversation.
        database.delete_messages_after(session_id, history[last]["id"])
    else:
        database.add_message(session_id, "user", content=user_message)

    rows = database.get_messages(session_id)
    can_translate = True
    if existing_itinerary and language_notice(existing_itinerary, rows):
        can_translate = await translate_places(generate, existing_itinerary, rows)
        kept = [n for n in existing_itinerary.get("notices") or [] if n["id"] != "language"]
        existing_itinerary["notices"] = kept + language_notice(existing_itinerary, rows)
        database.save_itinerary(session_id, existing_itinerary)
        yield {"type": "itinerary_update", "itinerary": existing_itinerary}
    currency = preferred_currency(rows)
    system_instruction = SYSTEM_PROMPT
    if currency:
        system_instruction += f"\n\nThe user's requested display and budget currency is {currency}."
    trip_summary = database.get_trip_summary(session_id)
    if trip_summary:
        system_instruction += f"\n\nRunning summary of this trip so far (for your own reference):\n{trip_summary}"

    if not existing_itinerary and not force:
        missing = await _missing_essentials(generate, rows)
        if missing:
            database.add_message(session_id, "assistant", content=missing)
            yield {"type": "token", "content": missing}
            yield {"type": "done"}
            return

    config = types.GenerateContentConfig(tools=[_TOOL], system_instruction=system_instruction, temperature=0.5)

    contents = _build_contents(rows)
    call_counts: dict[str, int] = {}
    known_flights = [*((session or {}).get("flight_options") or [])]
    if existing_itinerary and (saved_flight := existing_itinerary.get("flight")) and saved_flight.get("itineraries"):
        known_flights.append(saved_flight)
    known_hotels = [*((session or {}).get("hotel_options") or [])]
    saved_hotel = (existing_itinerary or {}).get("hotel") or {}
    lookups = Lookups(rows)
    currency_notice = [n for n in (existing_itinerary or {}).get("notices") or [] if n["id"] == "currency"]
    incomplete_plan = []
    requested_repair = False

    for _ in range(MAX_ITERATIONS):
        response = await generate(contents=contents, config=config)

        if not response.candidates:
            raise RuntimeError(EMPTY_REPLY_TEXT)
        candidate = response.candidates[0]
        parts = candidate.content.parts or [] if candidate.content else []
        function_calls = [p.function_call for p in parts if getattr(p, "function_call", None)]

        if function_calls:
            assistant_tool_calls = [
                {"id": fc.id or f"call_{i}", "name": fc.name, "arguments": json.dumps(dict(fc.args or {}), default=str)}
                for i, fc in enumerate(function_calls)
            ]
            database.add_message(session_id, "assistant", content=None, tool_calls=assistant_tool_calls)
            contents.append(candidate.content)

            for fc in function_calls:
                name = fc.name
                args = dict(fc.args or {})
                if currency and name == "search_flights":
                    args["currency"] = currency
                if currency and name == "calculate_budget":
                    args.setdefault("currency", currency)
                shown_notices = [*lookups.notices.values(), *currency_notice]
                if name == "calculate_budget":
                    budget_currency = str(args.get("currency") or "").upper()
                    currency_notice = []
                    if budget_currency and any(
                        f.get("conversion_unavailable") and f.get("currency") != budget_currency
                        and same_amount(args.get("flights"), f.get("price"))
                        for f in known_flights
                    ):
                        args["flights"] = 0
                        currency_notice = [{
                            "id": "currency",
                            "text": "The flight price isn't in the budget total, because no exchange rate was available.",
                        }]
                if name in ("optimize_itinerary", "modify_itinerary", "validate_itinerary"):
                    _restore_offers(args, known_flights, [*known_hotels, saved_hotel])
                if name in ("modify_itinerary", "validate_itinerary") and isinstance(args.get("itinerary"), dict):
                    saved = database.get_session(session_id)["itinerary"] or {}
                    for key in ("landing_time", "return_departure_time", "schedule_note"):
                        args["itinerary"][key] = args["itinerary"].get(key) or saved.get(key)

                if name == "rename_places":
                    args["itinerary"] = database.get_session(session_id)["itinerary"] or {}

                call_counts[name] = call_counts.get(name, 0) + 1
                limit = TOOL_CALL_LIMITS.get(name)
                over_limit = bool(limit and call_counts[name] > limit)

                # Skipped calls stay out of the activity feed, where they would look like failures.
                if not over_limit:
                    yield {"type": "tool_start", "tool": name, "label": progress_label(name, args)}

                if over_limit:
                    result = {
                        "error": (
                            f"You've already called {name} {limit} times this turn — that's enough. "
                            "Stop calling it and move on to the next step (e.g. optimize_itinerary) "
                            "with what you already have."
                        )
                    }
                else:
                    result = await call_tool(name, args)
                    lookups.record(name, args, result)

                if name == "calculate_budget" and "breakdown" in result:
                    costs = {"flights": known_flights, "hotels": known_hotels}
                    result["estimated"] = [
                        category for category, known in costs.items()
                        if (amount := result["breakdown"][category]) and lookups.is_estimate(category, amount, known)
                    ]
                    if currency_notice:
                        result["note"] = "The flight price was left out because it could not be converted. Tell the user."

                itinerary = extract_itinerary(name, result)
                if itinerary is not None:
                    incomplete_plan = coverage_issues(itinerary)
                    if incomplete_plan:
                        result = {
                            "error": "The draft was not saved. Fill each missing or empty day with a researched activity. Keep only rest days explicitly requested by the user.",
                            "issues": incomplete_plan,
                            "draft": itinerary,
                        }
                        itinerary = None
                if currency and itinerary and itinerary.get("flight"):
                    itinerary["flight"], = await convert_flight_prices([itinerary["flight"]], currency)

                if itinerary is not None and can_translate:
                    can_translate = await translate_places(generate, itinerary, rows)

                if not over_limit:
                    yield {"type": "tool_end", "tool": name, "label": progress_label(name, args), "result": result}

                notices = [*lookups.notices.values(), *currency_notice]
                if itinerary is None and notices != shown_notices:
                    itinerary = database.get_session(session_id)["itinerary"]
                if itinerary is not None:
                    itinerary["notices"] = notices + weather_notice(itinerary) + language_notice(itinerary, rows)
                    database.save_itinerary(session_id, itinerary)
                    yield {"type": "itinerary_update", "itinerary": itinerary}

                if name == "calculate_budget" and not incomplete_plan and isinstance(result, dict) and "breakdown" in result:
                    database.save_budget(session_id, result)
                    yield {"type": "budget_update", "budget": result}

                if name == "search_flights" and isinstance(result, dict) and result.get("offers"):
                    known_flights.extend(result["offers"])
                    options = result["offers"][:5]
                    database.save_flight_options(session_id, options)
                    yield {"type": "flight_options", "options": options}

                if name == "search_hotels" and isinstance(result, dict) and result.get("hotels"):
                    known_hotels.extend(result["hotels"])
                    options = result["hotels"][:5]
                    database.save_hotel_options(session_id, options)
                    yield {"type": "hotel_options", "options": options}

                result_str = _safe_json(result)
                database.add_message(session_id, "tool", content=result_str, tool_call_id=fc.id or "", name=name)
                contents.append(
                    types.Content(
                        role="user",
                        parts=[types.Part(function_response=types.FunctionResponse(name=name, response=_parse_tool_result(result_str)))],
                    )
                )

            continue

        if incomplete_plan and not requested_repair:
            requested_repair = True
            contents.append(types.Content(role="user", parts=[types.Part(
                text="Complete the rejected itinerary using the tools before sending a final reply. "
                     + " ".join(issue["message"] for issue in incomplete_plan)
            )]))
            continue
        final_text = _incomplete_plan_reply(incomplete_plan) if incomplete_plan else _extract_text(candidate.content)
        if not final_text.strip():
            raise RuntimeError(EMPTY_REPLY_TEXT)
        break
    else:
        if incomplete_plan:
            final_text = _incomplete_plan_reply(incomplete_plan)
        else:
            contents.append(types.Content(role="user", parts=[types.Part(
                text="You've used up your research budget for this turn. Do not call any more tools. "
                     "Summarize your best answer or plan using what you've gathered, "
                     "and tell the user what's still missing."
            )]))
            try:
                response = await generate(
                    contents=contents,
                    config=types.GenerateContentConfig(system_instruction=system_instruction, temperature=0.5),
                )
                final_text = _extract_text(response.candidates[0].content) or FALLBACK_TEXT
            except Exception:
                final_text = FALLBACK_TEXT

    database.add_message(session_id, "assistant", content=final_text)
    yield {"type": "token", "content": final_text}
    yield {"type": "done"}
    if not trip_summary:  # question turns skip the summary, so the first one covers them all
        user_message = "\n".join(r["content"] for r in rows if r["role"] == "user" and r["content"])
    await _update_trip_summary(generate, session_id, user_message, final_text)
