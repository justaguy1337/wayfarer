# Wayfarer

Wayfarer is an AI travel planner. Chat with it to research a trip and build a day-by-day itinerary with flight and hotel options, a budget, and a map. The React interface shows research progress as the FastAPI backend works. Trips and chat history are saved in SQLite.

**Try it:** [wayfarer-productions.up.railway.app](https://wayfarer-productions.up.railway.app). No sign-up is needed. Each browser sees only its own trips and can send 10 messages a day.

You can also [run it on your own computer](#run-locally) or [put your own copy online](#put-it-online).

## Architecture

```mermaid
flowchart LR
    page["React page"]
    api["FastAPI<br/>visitor check + daily limits"]
    loop["Agent loop<br/>up to 20 steps, limit per tool"]
    llm["NVIDIA LLM"]
    tools["Tool registry<br/>argument checks, safe errors"]
    travel["Travel APIs<br/>places, routes, weather,<br/>flights, hotels, web search"]
    planner["Planning code<br/>schedule, budget, validation"]
    db[("SQLite<br/>trips / messages / usage")]

    page -->|message| api
    api --> loop
    loop -->|"messages + tools"| llm
    llm -->|final answer| loop
    llm -->|tool call| tools
    tools --> travel
    tools --> planner
    tools -->|result| loop
    loop -->|"history, checked plans"| db
    loop -.->|"live progress (SSE)"| page
```

1. The page sends a message. FastAPI checks that the trip belongs to this browser and that the daily limits aren't used up.
2. The agent loop asks for the starting city, dates and budget if any are missing. Otherwise it sends the conversation and the list of tools to the NVIDIA model.
3. The model either answers or asks for a tool. Tools call travel services, or run ordinary Python code for schedules, budgets and checks.
4. Each result goes back to the model. A plan is saved only if it covers every day of the trip.
5. Progress, the plan and the final answer stream to the page as they are ready.

## Run locally

Use Python 3.11 and a Node.js version supported by Vite (`^20.19.0 || >=22.12.0`).

### Backend

From the project root, install the backend dependencies:

```powershell
cd backend
python -m pip install -r requirements.txt
```

For a new setup, copy [`backend/backend.env.example`](backend/backend.env.example) to `backend/backend.env`. Add your [NVIDIA API key](https://build.nvidia.com) as `NVIDIA_API_KEY` (`backend/backend.env` overrides any `.env` file in the project root or `backend/`).

The default model is `nvidia/nemotron-3-ultra-550b-a55b`. Set `NVIDIA_MODEL` to use another one.

Add the travel keys for the lookups you want to use.

| Lookup | Provider | API key |
| --- | --- | --- |
| Places and geocoding | Geoapify | `GEOAPIFY_API_KEY` |
| Routes | TomTom | `TOMTOM_API_KEY` |
| Weather | OpenWeather | `OPENWEATHER_API_KEY` |
| Flights | Duffel | `DUFFEL_API_KEY` |
| Hotels | LiteAPI | `LITEAPI_KEY` |

Frankfurter exchange rates and DuckDuckGo search work without API keys. Sandbox flight and hotel results are for testing.

Start the backend from `backend/`.

```powershell
python main.py
```

The default API port is `8000`. Check [`/api/health`](http://localhost:8000/api/health) to confirm the service is running.

### Frontend

Open a second terminal at the project root.

```powershell
cd frontend
npm ci
npm run dev
```

Open [Wayfarer](http://localhost:5173). If you changed the backend `PORT`, set `VITE_API_BASE` in `frontend/.env` to match, for example `VITE_API_BASE=http://127.0.0.1:8002`. Restart the relevant server after editing an environment file.

### Tests

From `backend/`, run the backend tests.

```powershell
python -m unittest discover -s tests -t .
```

## Put it online

The [`Dockerfile`](Dockerfile) packages the page and the backend as one app. It needs a host that runs Docker, provides HTTPS and keeps `/data` on a permanent disk. The live copy runs on Railway.

### Choose who can open it

| Setting | Who can open it | Trips |
| --- | --- | --- |
| `PUBLIC_ACCESS=1` | Everyone | Private to each browser |
| `APP_PASSWORD` (at least 12 characters) | People with the password | Shared by everyone who signs in |

Set one of them, or the online copy won't start. If both are set, `PUBLIC_ACCESS` wins and the password is ignored.

### Railway

1. Push the project to GitHub.
2. In [Railway](https://railway.com), choose **New Project > Deploy from GitHub repo** and pick the repository. The first deployment fails until the settings below are in place.
3. Right-click the project canvas, choose **Volume**, attach it to the service and set the mount path to `/data`. Without it, every deployment erases the trips.
4. In the service's **Variables** tab, add:
   - `PUBLIC_ACCESS=1` or `APP_PASSWORD`
   - `NVIDIA_API_KEY`
   - the travel keys you use, from `backend/backend.env`
5. Don't copy `DATABASE_PATH`, `HOST` or `PORT` from `backend.env`. The local `DATABASE_PATH` would save trips outside the volume.
6. In **Settings > Deploy**, make sure **Custom Start Command** is empty and set **Healthcheck Path** to `/api/health`.
7. Click **Deploy**, then choose **Settings > Networking > Generate Domain** to get the address.
8. Create a trip, redeploy, and check that the trip is still there.

Every push to `main` goes live automatically and stops any reply in progress.

If the healthcheck fails, open the failed deployment's **Deploy Logs**:

| Message | Fix |
| --- | --- |
| `Set APP_PASSWORD to at least 12 characters` | Set `PUBLIC_ACCESS` to exactly `1`, or use a longer password. |
| `unable to open database file` | Remove `DATABASE_PATH` and check that the volume is mounted at `/data`. |

### Limits

- The online copy stops after 100 messages a day in total. Change `DAILY_MESSAGE_LIMIT` to adjust it.
- With `PUBLIC_ACCESS`, each browser can send 10 messages a day. Change `VISITOR_DAILY_LIMIT` to adjust it. Clearing cookies resets that count, so `DAILY_MESSAGE_LIMIT` is what caps your total AI use.
- Three replies can run at once. Run a single copy of the app, because replies in progress are kept in memory.
- Everyone uses your API keys, so check that each provider's terms allow a public site.
- Changing `APP_PASSWORD` signs everyone out.

## Where data is kept

| Place | What it holds |
| --- | --- |
| Your computer | `backend/travel_agent.db`: trips made while running locally. They never sync with an online copy. |
| The host's disk (`/data`) | The online copy's trips, chats, budgets and message counts, for every visitor |
| The visitor's browser | The light or dark theme, and a sign-in cookie or a random visitor ID. No trips. |

- With `PUBLIC_ACCESS`, the visitor ID is what links a browser to its trips. Visitors who clear their cookies or switch browser or device lose access, although the trips stay in the database.
- Trips are private from other visitors, not from whoever runs the app. Messages also go to NVIDIA, and searches go to the travel services.
- Trips made with a password are hidden, not deleted, while `PUBLIC_ACCESS` is on.
- The first message of each day saves a backup to `/data/backups`, and the last seven are kept. They're on the same disk as the database, so also use your host's own backups.

## How trip planning works

- The [agent loop](backend/agent/orchestrator.py) calls an NVIDIA-hosted model (via [`nvidia.py`](backend/agent/nvidia.py)), runs Python tools requested by the model, and streams grouped research progress and itinerary updates to React.
- New `"New trip"` sessions are automatically titled from the user's destination prompt, and follow-up messages for a different destination prompt you to start a new trip or continue in the current one.
- Travel tools fetch places, routes, weather, events, visa leads, flights, and hotels, and convert flight prices to the requested currency when an exchange rate is available.
- The planner checks coverage before saving an itinerary. Unplanned dates trigger a repair pass (or are rejected without saving if still incomplete), while requested rest days are allowed.
- Schedules start 90 minutes after landing and end 3 hours before the return flight. Nearby places share a day, with gaps estimated from straight-line distance, and places that look closed are flagged when opening hours are available. Flight times you type in the chat override the ones found by search, and the plan says so when flight times are unknown.
- If a lookup fails, planning continues and the itinerary lists what needs checking.
- SQLite stores trips, messages, itineraries, and budgets. See [where data is kept](#where-data-is-kept).

For architecture details, tool internals, SSE events, and design notes, see [`detailed_readme.md`](detailed_readme.md).

## License

[MIT](LICENSE)
