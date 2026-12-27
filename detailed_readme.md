# Wayfarer — Detailed Technical Reference

This is the deep-dive companion to the top-level `README.md` (which covers what it does and local setup).
This document explains how the system works, why it's built the way it is, how it is deployed, and where
to look for each piece of behavior.

---

## 1. What this is

Wayfarer is an AI travel planner for one person, a trusted group sharing one password online, or the public.
The live copy runs on Railway with `PUBLIC_ACCESS=1`. A FastAPI backend runs an agentic loop
against an NVIDIA-hosted model, calling 16 tools (real provider APIs +
deterministic internal logic) to research and build a day-by-day itinerary. A React/Vite frontend
shows the agent's research happening live (streamed tool-by-tool over SSE) and renders the
resulting itinerary, budget, map, and flight/hotel recommendations.

Everything is stored in one SQLite file on the machine running the backend — no external database, no
user accounts. The browser only holds cookies and the theme choice, never trips.

---

## 2. Architecture at a glance

```
Browser (React; Vite on :5173 in development, served by the backend online)
  │  REST: /api/sessions (CRUD)         SSE: POST /api/chat/stream
  ▼
FastAPI backend (main.py)
  routers/trips.py            routers/chat.py
       │                            │
       │                            ▼
       │                   agent/orchestrator.py
       │                   (LLM tool-calling loop across
       │                    nvidia.py + guardrails,
       │                    see §5.4)
       │                            │
       │                    function_call / function_response
       │                            ▼
       │                   agent/registry.py → tools/*.py
       │                            │
       │              ┌─────────────┼──────────────────────┐
       │              ▼             ▼                       ▼
       │        External APIs   Web search            Deterministic
       │        (Geoapify,      (DuckDuckGo, no        internal logic
       │         TomTom,         key: events,          (budget math,
       │         OpenWeather,    visa/travel            itinerary
       │         Duffel,         requirements)          optimizer,
       │         LiteAPI,                                validator,
       │         Frankfurter)                             modifier)
       │                            │
       ▼                            ▼
  database.py  ◄─────────── all reads/writes go through here
       │
       ▼
  SQLite — sessions, messages and usage tables
  (backend/travel_agent.db locally, /data/travel_agent.db online)
```

---

## 3. Tech stack

| Layer | Choice | Why |
|---|---|---|
| Backend framework | FastAPI + uvicorn | async-native, plays well with streaming and async tool calls |
| LLM | NVIDIA-hosted `nvidia/nemotron-3.5-super-vl-120b-a12b` | supports tool calling through a standard Chat Completions API, so plain `httpx` is enough and no SDK is needed |
| Frontend | React + Vite | fast dev loop, no framework overhead needed for a single-page app |
| Storage | SQLite (stdlib `sqlite3`, no ORM) | small scale, zero-ops, file-based |
| Map | MapLibre + OpenFreeMap (OpenStreetMap data) | free, no API key; labels follow the browser's language |
| Hosting | One Docker container on Railway with a volume at `/data` | one process and one disk is all SQLite needs; see §7.2 |
| Charts | Hand-rolled inline SVG (`BudgetTrendChart.jsx`) | small enough not to need a charting library |

No MCP servers, no message queue, no user accounts — deliberately, given the small scope (see
§8.1).

---

## 4. Directory structure

```
backend/
  main.py                  FastAPI app, CORS, routers, and the built web page
  auth.py                  Shared password, or private trips per browser, for an online copy
  config.py                Settings (env vars), loaded once at import
  database.py              All SQLite access — schema, migrations, CRUD
  models.py                Pydantic request bodies
  backend.env               Real API keys (gitignored)
  backend.env.example       Template with signup links, no real values
  agent/
    orchestrator.py         The agent loop — see §5.4
    nvidia.py               The only code that calls the AI model
    tool_schemas.py          Tool definitions, in the Chat Completions format
    registry.py              Dispatches a tool name/args to the actual Python function
  tools/                     One module per capability — see §5.6
  routers/
    chat.py                  POST /api/chat/stream, GET /api/chat/{id}/stream (SSE)
    trips.py                 Session CRUD
  tests/                     unittest suite; no real API calls

frontend/
  src/
    App.jsx                  All top-level state + orchestration of API calls
    api.js                    fetch wrappers + the SSE stream reader
    formatMoney.js            Currency formatting & converted flight estimate labels
    remarkTravelText.js       Remark plugin for travel tables, dates, and flight details
    components/               See §6.2
    styles/global.css          Design tokens (colors, fonts, radii)

Dockerfile                 Builds the page and the backend into one image
```

---

## 5. Backend

### 5.1 `main.py`

Creates the FastAPI app, checks the login settings and calls `database.init_db()` on startup, and
mounts the routers, then the built page from `frontend/dist` if there is one. CORS only allows pages
on `localhost` or `127.0.0.1`, for the development server; online, the page and API share one address.

`auth.py` is off unless `APP_PASSWORD` is set. Signing in sets an HttpOnly, SameSite=Strict cookie
that lasts seven days and is signed with a key derived from the password, so nothing is stored and a
new password signs everyone out. Every trip and chat address needs it. Twenty wrong passwords in 15
minutes pause new sign-ins for everyone, without affecting people already signed in.

With `PUBLIC_ACCESS=1` there is no sign-in, and `APP_PASSWORD` is ignored. `auth.visitor()` gives each
browser a random ID in an HttpOnly, SameSite=Strict cookie that lasts a year from the last visit, and
trips are stored under that ID. `auth.own_trip()` answers 404 for someone else's trip, exactly as for one
that doesn't exist. `GET /api/health` returns `public`, so the sidebar can say who sees the trips.

`routers/chat.py` allows one reply at a time per trip and three overall, and counts messages against
`DAILY_MESSAGE_LIMIT` in the `usage` table, so deleting trips doesn't reset the count. On a public copy
it checks `VISITOR_DAILY_LIMIT` first, so a visitor over their limit doesn't use up the total. It sends a
comment every 15 seconds while the AI is quiet, so hosts don't close the connection.

Each reply runs in its own task (`Run`), separate from the page's connection, so refreshing or losing
signal doesn't stop it. `GET /api/chat/{id}/stream` rejoins it and repeats its events from the start, and
`GET /api/sessions/{id}` returns the message being answered as `running`. The page remembers the trip it
is waiting on in `sessionStorage`, so a refresh returns there while a new tab starts on a new trip.
Replies stop after 15 minutes, when their trip is deleted, or if the backend restarts. After a restart,
the page offers to try the message again.

Also has a `if __name__ ==
"__main__"` block so `python main.py` reads `HOST`/`PORT` from `backend.env` and runs with
`reload=True` — added specifically so the frontend's `VITE_API_BASE` and the backend's actual
port can never drift apart (see §9 for the saga that motivated this).

### 5.2 `config.py` and environment variables

`config.py` loads `.env` at the project root, `backend/.env`, and then `backend/backend.env`
with `override=True` (so `backend.env` always wins over stray shell-level environment variables —
this was a real bug we hit once). All settings are plain class attributes on a `Settings` singleton,
imported everywhere as `from config import settings`.

| Env var | Used by | Get it at |
|---|---|---|
| `NVIDIA_API_KEY` | `agent/nvidia.py` | build.nvidia.com |
| `NVIDIA_MODEL` | same | — (defaults to `nvidia/nemotron-3.5-super-vl-120b-a12b`) |
| `GEOAPIFY_API_KEY` | `tools/places.py`, `tools/geocode.py` | myprojects.geoapify.com |
| `TOMTOM_API_KEY` | `tools/routing.py` | developer.tomtom.com |
| `OPENWEATHER_API_KEY` | `tools/weather.py` | home.openweathermap.org/api_keys |
| `DUFFEL_API_KEY` | `tools/flights.py`, `tools/duffel_client.py` | app.duffel.com/join (instant, free test mode) |
| `LITEAPI_KEY` | `tools/hotels.py` | liteapi.travel (instant, free sandbox) |
| `HOST` / `PORT` | `main.py` | — |
| `DATABASE_PATH` | `database.py` | — (defaults to `backend/travel_agent.db`; a relative path counts from `backend/`) |
| `APP_PASSWORD`, `REQUIRE_LOGIN` | `auth.py` | — (online copies only) |
| `PUBLIC_ACCESS`, `VISITOR_DAILY_LIMIT` | `auth.py`, `routers/chat.py` | — (public copies only; the limit defaults to 10) |
| `DAILY_MESSAGE_LIMIT`, `BACKUP_DIR` | `database.py` | — (off unless set) |

No key needed for currency (`tools/currency.py`, hits Frankfurter directly) or web search
(`tools/events.py`, `tools/travel_requirements.py`, via `ddgs`, which is retried once because it sometimes returns nothing).

### 5.3 `database.py` and schema

Three tables, no ORM:

```sql
sessions (id, title, itinerary, budget, trip_summary, flight_options, hotel_options,
          created_at, updated_at, owner)
messages (id, session_id, role, content, tool_calls, tool_call_id, name, created_at)
usage    (day, messages)
```

`itinerary`, `budget`, `flight_options`, `hotel_options`, and each message's `tool_calls` are
stored as JSON text and parsed on read. A "session" *is* a trip *is* a chat — there's no
separate concept for any of the three; deleting a session deletes its whole conversation.
New sessions start with `DEFAULT_TRIP_TITLE = "New trip"`, and `rename_session(..., only_if_default=True)`
lets the orchestrator auto-title a trip once without clobbering manual renames.

`owner` is empty unless `PUBLIC_ACCESS=1`, when it holds the browser's random `wayfarer_visitor` cookie.
Every route that takes a trip ID must check it with `auth.own_trip()`.

`usage` counts messages. Its `day` key is the UTC date for the total, or the date and the visitor's ID for
one browser. The first message of a day also triggers `_back_up()`, which keeps seven daily copies in `BACKUP_DIR`.

**Migrations**: `trip_summary`, `flight_options`, `hotel_options`, `owner` were added after the initial
schema. Since `CREATE TABLE IF NOT EXISTS` doesn't add columns to an already-existing table,
`SESSION_COLUMN_MIGRATIONS` + a `PRAGMA table_info` check in `init_db()` adds any missing columns
on startup. Add new session-level columns there, not in `SCHEMA`, so existing `.db` files upgrade
automatically instead of needing to be deleted.

### 5.4 `agent/orchestrator.py` and `agent/nvidia.py` — the agent loop

This is the core of the system. `run_agent_turn(session_id, user_message, force=False)` is an
async generator; each `yield` is one SSE event sent to the frontend. Event types: `tool_start`,
`tool_end`, `session_title`, `itinerary_update`, `budget_update`, `flight_options`,
`hotel_options`, `confirm_new_trip`, `token`, `done`, `error`.

`nvidia.generate()` is the only function that calls the model. It takes Chat Completions messages, reads
the streamed reply and returns `{"content", "tool_calls"}`. The limits are 150s overall, 60s without any
data and 10s to connect. Rate limits and lost connections raise `NvidiaUnavailableError`, and every
error message is written to be shown to the user.

Step by step:

1. **New-trip detection** (only if the session already has a saved itinerary, and `force` isn't
   set): `_classify_new_trip()` makes one cheap model call asking "is this message about a
   different destination, or continuing the current trip?" If it's a different trip, the turn
   stops immediately and yields `confirm_new_trip` — nothing is saved yet. The frontend shows a
   Yes/No banner; "Yes" creates a new session and resends the message there; "No" resends to the
   same session with `force=True`, which skips this check entirely.

2. **Automatic trip naming & currency detection**: if the session still has
   `DEFAULT_TRIP_TITLE` (`"New trip"`), `_trip_title()` extracts a destination title (e.g.,
   `"Tokyo trip"`) from the user's messages, calls `rename_session(..., only_if_default=True)`,
   and yields `session_title`. `preferred_currency()` scans recent user messages for currency
   codes/symbols/names and appends the display/budget currency to `SYSTEM_PROMPT`.

3. **Missing-essentials gate** (only if there's no itinerary yet, and not forced):
   `_missing_essentials()` has the model copy out what the user said about the
   blocking essentials — origin, budget, dates/duration — from all their messages, plus only the latest
   question, because example replies in older questions were mistaken for answers. If any are missing, the turn **never
   calls a single tool**: it saves the classifier's own clarifying question directly as the
   assistant's reply and returns. The question is written for that trip in the same call, using
   today's date and the coming weekends, and this turn makes no summary call. See §8.2 for why this is a hard gate rather than a prompt
   instruction.

4. **Build the message list** from the session's full history (`_build_messages()`). Saved rows already
   match the Chat Completions format closely. Each tool call gets a fresh ID, and a call that never got
   a result (the backend stopped mid-turn) gets an error result, because the API expects one per call.

5. **The tool-calling loop**, up to `MAX_ITERATIONS = 20`: call `nvidia.generate()` with
   `tools=True` → if the reply has `tool_calls`, execute each one via
   `agent/registry.py`, stream `tool_start`/`tool_end`, persist results, and loop; if it's a plain
   text response, check whether an incomplete itinerary needs repair (see below), then save the
   final answer, yield `token` + `done`, and return.

   - **Currency injection & conversion**: when `preferred_currency()` found a currency, it is
     passed to `search_flights` and `calculate_budget` (via `setdefault`), and any `flight`
     attached to a saved itinerary is converted with `convert_flight_prices()`.
   - **Coverage gate & repair**: before saving an itinerary returned by
     `optimize_itinerary`/`modify_itinerary`, `coverage_issues()` checks for missing/invalid dates,
     missing day numbers, and empty days (`EMPTY_DAY` unless `rest_day=True`). Broken drafts are
     rejected without saving (and `calculate_budget` won't overwrite `sessions.budget` while
     `incomplete_plan` is non-empty). If the model tries to finish with an incomplete draft, one
     repair pass (`requested_repair`) prompts it to fill the missing days; if still incomplete,
     `_incomplete_plan_reply()` is returned without saving.
   - **Circuit breaker**: `TOOL_CALL_LIMITS` caps how many times a given tool can actually execute
     within one turn (e.g. `search_places: 5`). Once hit, further calls to that tool get a
     synthetic `{"error": "stop calling this, move on"}` instead of hitting the real API — no
     extra cost, and it reliably unsticks the model without ever letting it truly loop forever.
   - **Side-effect persistence**: valid `optimize_itinerary`/`modify_itinerary` results save to
     `sessions.itinerary`; `calculate_budget` saves to `sessions.budget`; `search_flights` /
     `search_hotels` save their top-5 to `flight_options`/`hotel_options`. Each also emits its own
     SSE event so the frontend updates live, mid-turn, without waiting for the final text.
   - If `MAX_ITERATIONS` is exhausted without a text response, one final tool-free call is forced
     ("you've used your budget, wrap up now"); `FALLBACK_TEXT` is used if even that fails.

6. **Rolling trip summary**: after every final response (success or forced wrap-up),
   `_update_trip_summary()` makes one more model call to fold the new exchange into a ~200-word
   running summary, saved to `sessions.trip_summary`. This summary is prepended to the system
   instruction on the *next* turn, and is what the new-trip check reads instead
   of re-deriving state from scratch each time. The first summary covers every earlier user message. It's also shown under "Trip summary" at the end of `Plan.jsx`.

### 5.5 `agent/tool_schemas.py` and `agent/registry.py`

`tool_schemas.py` defines all 16 tools once (`TOOLS`), in the `{"type": "function", "function": {...}}`
shape the API expects, plus the progress text shown for each.

`registry.py`'s `call_tool(name, args)` dispatches by name to the actual async/sync Python
function in `tools/`, and `extract_itinerary(name, result)` recognizes which tools produce an
itinerary payload worth persisting.

### 5.6 `tools/` — every tool

| Tool | Module | Provider | Notes |
|---|---|---|---|
| `search_places`, `search_nearby` | `places.py` | Geoapify | Results are deliberately slim (`_slim_feature`) — only `place_id`, `name`, one `category` (mapped to the app's own labels by `_label`), `opening_hours`, truncated `address`, `lat`/`lon`, `distance_m`. `place_id` is never altered (needed verbatim downstream). In a city or region, `search_places` fetches 100 sights inside its boundary and lists the best known first, judged by how many languages the map has the name in (`_fame`). That uses about five of Geoapify's daily credits, or ten for small towns, which are topped up from 15 km around. Food, shops and nightlife stay nearest first. |
| `get_place_details` | `places.py` | Geoapify | Full detail (hours, website, contact) — only called for shortlisted places. |
| `calculate_route`, `calculate_route_matrix` | `routing.py` | TomTom | No public-transit mode in TomTom; approximated with car/pedestrian. Falls back to straight-line estimates (`estimated: True`) when TomTom fails. |
| `get_weather` | `weather.py` | OpenWeather | Free tier only forecasts ~5 days out; further out, returns a note instead of fabricated data. |
| `search_flights` | `flights.py` | Duffel | Each offer has `live_mode`. With a test key it is `false`, the UI labels the fare "Test data", and the invented airline Duffel Airways (`ZZ`) is left out. Converts offer prices to the requested `currency` (`convert_flight_prices`) when exchange rates are available, preserving `original_price`/`original_currency`, and attaches a constructed Google Flights `redirect_url`. |
| `search_hotels` | `hotels.py` | LiteAPI | Geocodes the location (`tools/geocode.py`), searches `/v3.0/hotels/rates`, matches the `hotels[]` static-content array to the `data[]` rates array by `hotelId`, takes the cheapest rate per hotel, returns top 10 cheapest-first. Sandbox key → test pricing. Also attaches a constructed Google Hotels `redirect_url`. |
| `search_events`, `get_travel_requirements` | `events.py`, `travel_requirements.py` | DuckDuckGo (`web_search.py`, shared helper) | No key, but genuinely rate-limits under repeated use (observed firsthand, not theoretical) — handled gracefully (returns an error the agent can talk around), not a crash. |
| `convert_currency` | `currency.py` | Frankfurter | No key (uses `api.frankfurter.dev/v2/rate`). `currency.py` also provides `preferred_currency()` to infer currency from user messages. |
| `calculate_budget` | `budget.py` | — (internal) | Pure arithmetic; accepts optional `currency` and compares against `total_budget` if given. |
| `optimize_itinerary` | `optimizer.py` | — (internal) | See below. |
| `validate_itinerary` | `validator.py` | — (internal) | Runs `coverage_issues()` (missing/invalid dates, missing days, empty days unless `rest_day=True` or `travel_day=True`), plus checks time overlaps, excessive gaps, activity-count vs. pace, flight conflicts, closed places, weather conflicts, and budget overruns. |
| `modify_itinerary` | `modifier.py` | — (internal) | Removes/adds one activity on a given day of an existing itinerary object (clearing `rest_day`/`travel_day` if an activity is added); preserves `flight`/`hotel`/everything else untouched since it only touches `days[].activities`. |
| `rename_places` | `modifier.py` | — (internal) | Renames places in the saved itinerary when the user asks. The orchestrator supplies the itinerary, so the model only sends the old and new names. Translation doesn't depend on it: `agent/language.py` checks every plan before it is saved, and translates names written in a different alphabet from the user's latest clear message. If that fails, the plan keeps the names and says so under "Needs checking". |

**`optimize_itinerary` in detail**: each day gets a time window from the daily hours and
`flight_limits()` (90 minutes after landing, 180 minutes before the return departure). Times the user
typed (`landing_time`, `return_departure_time`) override the offer's, and `schedule_note` says when either is unknown. Explicit
`rest_days` are recorded as `{"rest_day": True, "activities": []}`; days the flights leave no time for
get `travel_day: True`, and both count as covered. If flights leave no usable day, it returns an error.
Each day opens with the most outlying remaining place, then keeps adding the nearest one that fits
(`_next_visit`). Open places come first; one that opens over an hour later is kept until
nothing else is left, so bars land in the evening. If only closed places fit, the visit gets an `hours_warning`. Gaps are 10 minutes plus straight-line distance at 20 km/h.
The per-day quota is **recomputed each day** as `min(pace_target, ceil(remaining_places / remaining_days))`
rather than a fixed quota — this fixes a real bug where a fixed quota let Day 1 greedily consume
most of a short place list, leaving later days thin or empty. `flight`/`hotel` are filled in by the
agent from its own search results. The orchestrator restores the flight's segment times from the
offer with the same `id` (`_restore_flight`), also for later edits and validation, because models often drop them.

The rules shared with `validate_itinerary` live in `schedule_rules.py`. `is_open()` reads weekday and
time rules such as `Tu-Su 09:30-17:00; Mo off`. Any other syntax, including public holidays, counts as
unknown and is never flagged.

**Failures**: every keyed lookup goes through `request_json()` in `http_client.py`, which retries once
after a lost connection or 502/503/504 and raises `ServiceError` with a message that never contains the
request address or key. `agent/notices.py` turns failed lookups into the itinerary's `notices`.

### 5.7 `routers/`

`chat.py`: `POST /api/chat/stream` wraps `run_agent_turn()` in a `StreamingResponse`
(`text/event-stream`), one `data: {...}\n\n` line per yielded event, turning failures into
messages that are safe to show.

`trips.py`: plain CRUD over `database.py` — `GET/POST /api/sessions`, `GET/PATCH/DELETE
/api/sessions/{id}`. `GET /api/sessions/{id}` attaches the session's `messages` (filtered to
user/assistant turns with content — tool-call bookkeeping rows aren't sent to the frontend) and
converts stored `itinerary.flight` and `flight_options` prices to the preferred/budget currency
on read.

---

## 6. Frontend

### 6.1 `App.jsx` — state and data flow

All state lives in `App.jsx`: `sessions`, `activeId`, `messages`, `itinerary`, `budget`,
`flightOptions`, `hotelOptions`, `tripSummary`, `pending` (the in-flight turn's activity feed +
streaming text), `pendingConfirm` (new-trip banner state), `view` (which
part narrow screens show: trips, chat or plan), `planChanged` (the dot on the Plan tab).

`sendToAgent(sessionId, text, force)` is the single place that calls `streamChat()` and dispatches
every SSE event type to the right state setter (including `session_title` updates and marking
`tool_end` items with `result.error` as `"failed"`). `handleSend()` (user typed something) appends
the user bubble once and delegates to `sendToAgent`; `resolveNewTripConfirm(startNew)` handles both
banner outcomes without re-adding a duplicate user bubble.

Assistant messages are formatted with `react-markdown`, `remark-gfm`, and the custom
`remarkTravelText` plugin (`remarkTravelText.js`), which strips decorative emojis, normalizes
keycap numbers, cleans up date/time spacing, and formats `Item / Details` summary tables and
flight details cells. `formatMoney.js` provides `formatMoney()` and `flightPriceLabel()` (prefixing
`≈` for converted currency estimates) across the budget and travel cards.

The assistant's final text is revealed with a client-side typewriter effect (`revealText()`) —
the backend sends the complete text in one `token` event, not a real token stream; the reveal
animation is purely cosmetic, done client-side to avoid an extra round trip.

### 6.2 Component reference

| Component | Purpose |
|---|---|
| `Sidebar` | Trip list, new/rename/delete-with-confirm, hosts `ThemeToggle` |
| `ThemeToggle` | Light/dark switch. The choice is kept in `localStorage`; the first visit follows the system. `index.html` sets the theme before the page is drawn |
| `StartScreen` | New-trip screen: large `Composer`, starter ideas, and an example day |
| `ChatPanel` | Message list (Markdown + `remarkTravelText`), new-trip confirm banner, hosts `Composer` |
| `Composer` | The input box; placeholder text changes based on *why* it's disabled (not loaded, streaming, awaiting confirm) |
| `ActivityFeed` | Live status indicator while running plus a collapsible "Research activity" breakdown grouping repeated tool calls (`×N`, `In progress` / `N unavailable` / `Done`) |
| `Plan` | The whole plan: title, `DayStage`, budget, travel cards, notices, options, every day, unscheduled places, trip summary |
| `DayStage` | The lavender panel: map, the selected day's `Stops`, and the date strip. Rest and travel days say so |
| `Stops` | Numbered stops with times and any opening-hours or weather warning |
| `TripMap` | MapLibre map, loaded separately because it is large. Numbered markers and a line for the selected day, small dots for the other days. Shows a message if it can't load |
| `TravelSummary` | The *chosen* flight/hotel cards (from `itinerary.flight`/`itinerary.hotel`), labelled "Test data" when they are not live |
| `PlanNotices` | "Needs checking": what a failed or skipped lookup left unconfirmed |
| `RecommendedOptions` | The top flight/hotel *options* (from `flightOptions`/`hotelOptions`), each linking out via `redirect_url` |
| `BudgetMeter` | Total, segmented bar and category rows, with "Test price" and "Estimated" labels |
| `BudgetTrendChart` | Stacked bars: cumulative spend by day against a dashed budget line. Flights and hotels are counted before the trip, the rest is spread evenly across days |

Colours are CSS variables in `styles/global.css`: light values on `:root`, dark ones on
`:root[data-theme="dark"]`. The board on the lavender panel stays light in both (`.on-stage`).

### 6.3 SSE event → UI mapping

| Event | Frontend effect |
|---|---|
| `tool_start` / `tool_end` | `ActivityFeed` item added / marked `"done"` or `"failed"` (grouped by label) |
| `session_title` | Updates `"New trip"` session title in `Sidebar` |
| `itinerary_update` | `setItinerary()` — day cards, map, travel summary, budget chart all re-render |
| `budget_update` | `setBudget()` |
| `flight_options` / `hotel_options` | `setFlightOptions()` / `setHotelOptions()` — feeds `RecommendedOptions` |
| `confirm_new_trip` | `setPendingConfirm()` — shows the Yes/No banner, disables the composer |
| `token` | Client-side typewriter reveal, then appended to `messages` |
| `done` | Clears `pending`, re-enables composer |
| `error` | Shows the dismissable toast |

---

## 7. Setup & running

### 7.1 On your own computer

See the top-level `README.md`. Short version: `python -m pip install -r backend/requirements.txt`,
copy `backend/backend.env.example` to `backend/backend.env` and fill in your keys, then run
`python main.py` from `backend/`; separately `npm ci && npm run dev` in `frontend/`. If you change the
backend `PORT`, set `VITE_API_BASE` in `frontend/.env` to match.

### 7.2 Online

The `Dockerfile` runs on any host that provides HTTPS and a permanent disk. The live copy runs on Railway:

1. Create a project from the GitHub repository and attach a volume mounted at `/data`. Without the volume,
   every deployment erases the trips.
2. Add `NVIDIA_API_KEY`, the travel keys, and one of the access settings below. Don't set `DATABASE_PATH`,
   which would move the database off the volume.
3. Leave **Custom Start Command** empty and set the healthcheck path to `/api/health`.
4. Generate a domain. Every push to `main` then deploys automatically and stops replies in progress.

| Setting | Who can open it | Trips |
| --- | --- | --- |
| `PUBLIC_ACCESS=1` | Everyone; `APP_PASSWORD` is ignored | Private to each browser |
| `APP_PASSWORD` (at least 12 characters) | People with the password | Shared by everyone who signs in |

How it works:

- **Railway** builds the `Dockerfile` and runs its `CMD` (plain `uvicorn`). The image sets
  `DATABASE_PATH=/data/travel_agent.db`, `BACKUP_DIR=/data/backups`, `DAILY_MESSAGE_LIMIT=100` and
  `REQUIRE_LOGIN=1`, so the app refuses to start without `PUBLIC_ACCESS=1` or a strong `APP_PASSWORD`.
- **One process only.** Replies in progress and failed sign-ins are kept in memory, and SQLite is one file.
- **Limits.** `DAILY_MESSAGE_LIMIT` caps messages for everyone, and `VISITOR_DAILY_LIMIT` (10) caps each
  browser on a public copy. Everyone uses the owner's API keys.
- **If NVIDIA withdraws the model** (HTTP 404), set `NVIDIA_MODEL` to another one that supports tool calling.

### 7.3 Where data is kept

| Place | What it holds |
| --- | --- |
| Local machine | `backend/travel_agent.db`. It never syncs with an online copy. |
| Host volume (`/data`) | The online database for every visitor, and seven daily backups |
| Visitor's browser | The theme, and a sign-in cookie or random visitor ID. No trips. |

Trips are private from other visitors, not from whoever runs the app. Messages are sent to NVIDIA, and
searches to the travel services.

---

## 8. Design decisions worth knowing about

### 8.1 Why no MCP, no user accounts, no separate DB server

Given the small scale, simplicity won: tools are plain async Python functions behind one registry,
without the process management that MCP servers would need. Same logic for auth (none on your
own machine; one shared password or a random cookie per browser online) and the database (SQLite file, not Postgres).

### 8.2 Why hard guardrails instead of better prompting

A model doesn't reliably follow soft instructions in a prompt. This showed up twice during development:

- It kept calling `search_places` far past the point of having enough data (observed: 30+ calls
  in one turn before being manually interrupted), despite the system prompt saying "stop once you
  have enough." Fix: `TOOL_CALL_LIMITS`, a hard per-tool cap enforced in code.
- It skipped asking for origin/budget/dates entirely and just fabricated defaults, despite the
  system prompt saying to ask first. Fix: `_missing_essentials()`, a hard gate that makes tool use
  literally impossible for that turn if essentials are missing — not a request the model can
  choose to ignore.

The lesson: prefer a deterministic check with a forced tool-free turn (or a synthetic tool error) over
adding another sentence to the system prompt and hoping.

### 8.3 Why itinerary/budget/flight-options are separate SSE events, not just part of the final message

Tool results land mid-turn, often many seconds before the model produces its final conversational
text (which the system prompt explicitly tells it to keep short — the full itinerary is never
re-pasted as chat text). Streaming `itinerary_update`/`budget_update`/`flight_options`/
`hotel_options` as their own events lets the itinerary panel populate live, tool by tool, instead
of the whole UI staying blank until the entire turn finishes.

---

## 9. Known limitations

- **Visitors can lose their trips**: on a public copy the cookie is the only link between a browser and its
  trips. There is no way to recover them or move them to another device without adding user accounts.
- **The per-visitor limit is easy to reset** by clearing cookies. `DAILY_MESSAGE_LIMIT` is the real cap, and
  one person could use it up for the day.
- **Backups share the database's disk**, so losing the volume loses both. Use the host's own backups too.
- **DuckDuckGo rate-limiting**: `search_events` and `get_travel_requirements` can return an error
  under repeated use from the same IP. Handled gracefully (the agent gets an error it can mention
  to the user), but there's no automatic retry/backoff beyond what the library does internally.
- **Sandbox pricing**: Duffel (test mode) and LiteAPI (sandbox key) both return realistic-*shaped*
  but not real bookable prices. Fine for planning, not for actually booking anything.
- **Windows dev-environment port/process quirks**: during development, `uvicorn --reload` and
  `taskkill`/`Stop-Process` occasionally failed to fully release a port (a stale process kept
  answering with old code, or the reload watcher wasn't restarting). If the backend seems to be
  running old code after a restart, verify with a curl `OPTIONS` request (or any endpoint) that
  the actual response matches current code, and if not, fully close the terminal window (not just
  Ctrl+C) rather than trusting a same-window restart.
- **One AI provider**: there is no automatic fallback. If NVIDIA is slow, rate-limited or down, the reply
  stops with an explanation, anything already on the plan is kept, and the user can try again.
- **The model needs guardrails in code** (see §8.2): don't assume a new instruction in `SYSTEM_PROMPT`
  alone will reliably change its behavior. Test it.
