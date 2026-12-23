# Wayfarer

Wayfarer is a local AI travel planner. Chat with it to research a trip and build a day-by-day itinerary with flight and hotel options, a budget, and a map. The React interface shows research progress as the FastAPI backend works. Trips and chat history are saved in SQLite.

## Run locally

Use Python 3.11 and a Node.js version supported by Vite (`^20.19.0 || >=22.12.0`).

### Backend

From the project root, install the backend dependencies:

```powershell
cd backend
python -m pip install -r requirements.txt
```

For a new setup, copy [`backend/backend.env.example`](backend/backend.env.example) to `backend/backend.env`. Choose a model provider and add its key to that file (`backend/backend.env` overrides any `.env` file in the project root or `backend/`).

| `LLM_PROVIDER` | API key | Default model |
| --- | --- | --- |
| `gemini` | `GEMINI_API_KEY` | `gemini-3.5-flash-lite` |
| `openrouter` | `OPENROUTER_API_KEY` | `particle-ai/particle-1:free` |
| `nvidia` | `NVIDIA_API_KEY` | `nvidia/nemotron-3-ultra-550b-a55b` |

If `LLM_PROVIDER` is unset, the backend selects OpenRouter when its key is present and Gemini otherwise. OpenRouter defaults to `baidu/ernie-5.5-flash-preview:free` as a fallback (set `OPENROUTER_FALLBACK_MODEL=` to disable fallback). The environment template lists model overrides.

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

## Put it online as a private demo

The [`Dockerfile`](Dockerfile) packages the page and the backend as one app behind a shared password. Everyone who signs in sees the same trips, so share the password only with people you trust. [`render.yaml`](render.yaml) sets it up on Render, which needs a paid plan because the free one can't keep files.

1. Push the project to GitHub.
2. In Render, choose **New > Blueprint** and pick the repository and branch.
3. Fill in the values it asks for. Use a new password of at least 12 characters for `APP_PASSWORD`, set `LLM_PROVIDER`, and copy the API keys you use from `backend/backend.env`. Leave the rest blank. If `backend.env` also sets a model name, add it under **Environment**.
4. Open the address Render gives you and sign in.

Any other host works if it runs Docker, provides HTTPS and keeps `/data` on a persistent disk. Run a single copy of the app.

- The online copy stops after 100 messages a day in total. Change `DAILY_MESSAGE_LIMIT` to adjust it.
- The first message of each day saves a backup to `/data/backups`, and the last seven are kept. They're on the same disk, so also use your host's disk snapshots.
- Changing `APP_PASSWORD` signs everyone out.

## How trip planning works

- The [agent loop](backend/agent/orchestrator.py) supports Gemini, OpenRouter, and NVIDIA Direct (via [chat completions](backend/agent/chat_completions.py)), runs Python tools requested by the model, and streams grouped research progress and itinerary updates to React.
- New `"New trip"` sessions are automatically titled from the user's destination prompt, and follow-up messages for a different destination prompt you to start a new trip or continue in the current one.
- Travel tools fetch places, routes, weather, events, visa leads, flights, and hotels, and convert flight prices to the requested currency when an exchange rate is available.
- The planner checks coverage before saving an itinerary. Unplanned dates trigger a repair pass (or are rejected without saving if still incomplete), while requested rest days are allowed.
- Schedules start 90 minutes after landing and end 3 hours before the return flight. Nearby places share a day, with gaps estimated from straight-line distance, and places that look closed are flagged when opening hours are available. Flight times you type in the chat override the ones found by search, and the plan says so when flight times are unknown.
- If a lookup fails, planning continues and the itinerary lists what needs checking.
- SQLite stores trips, messages, itineraries, and budgets in `backend/travel_agent.db` by default. Trips aren't separated by user, so an online copy is for one person or a trusted group.

For architecture details, tool internals, SSE events, and design notes, see [`detailed_readme.md`](detailed_readme.md).

## License

[MIT](LICENSE)
