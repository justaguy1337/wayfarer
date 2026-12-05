# Wayfarer

Wayfarer is a local AI travel planner. Chat with it to research a trip and build a day-by-day itinerary with flight and hotel options, a budget, and a map. The React interface shows research progress as the FastAPI backend works. Trips and chat history are saved in SQLite.

## Run locally

Use Python 3.11 and a Node.js version supported by Vite (`^20.19.0 || >=22.12.0`).

### Backend

Install the backend dependencies from the project root.

```powershell
cd backend
python -m pip install -r requirements.txt
```

For a new setup, copy [`backend.env.example`](backend/backend.env.example) to `backend/backend.env`. Choose a model provider and add its key to that file.

| `LLM_PROVIDER` | API key | Default model |
| --- | --- | --- |
| `gemini` | `GEMINI_API_KEY` | `gemini-3.5-flash-lite` |
| `openrouter` | `OPENROUTER_API_KEY` | `particle-ai/particle-1:free` |
| `nvidia` | `NVIDIA_API_KEY` | `nvidia/nemotron-3-ultra-550b-a55b` |

If `LLM_PROVIDER` is unset, the backend selects OpenRouter when its key is present and Gemini otherwise. OpenRouter defaults to `baidu/ernie-5.5-flash-preview:free` as a fallback. The environment template lists model overrides.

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

## How trip planning works

- The [agent loop](backend/agent/orchestrator.py) runs Python tools requested by the model and streams tool progress and itinerary updates to React.
- Travel tools fetch options and convert flight prices to the requested currency when an exchange rate is available.
- The planner checks coverage before saving an itinerary. Unplanned dates go back for repair, while requested rest days are allowed.
- SQLite stores trips, messages, itineraries, and budgets in `backend/travel_agent.db` by default. Wayfarer is designed for single-user local use.
