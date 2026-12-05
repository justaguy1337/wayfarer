# Wayfarer — AI Travel Planner

An agentic AI travel planner with a FastAPI backend that supports Gemini and
OpenRouter and NVIDIA Direct, with 15 tool-calling functions (places,
routing, weather, flights, hotels, events, travel requirements, currency, budget,
itinerary optimization/validation/modification), and a React + Vite frontend that
shows the agent's research happening live and renders the resulting itinerary,
budget and map.

Single-user, no auth, no separate database server — everything is stored in a
local SQLite file (`backend/travel_agent.db`).

## Setup

### Optional OpenRouter backend

Add `OPENROUTER_API_KEY` to a local `.env` in the project root or in `backend/`.
You can also use `backend/backend.env`. Keep the key out of `frontend/.env`.
With an OpenRouter key configured, the backend defaults to
`particle-ai/particle-1:free`. Set `OPENROUTER_MODEL` to choose a different
OpenRouter model, or `LLM_PROVIDER=gemini` to use Gemini explicitly. Restart the
backend after changing the configuration. The free endpoint is subject to
OpenRouter's request limits.

OpenRouter can fall back to `baidu/ernie-5.5-flash-preview:free` when the primary
model is unavailable. Set `OPENROUTER_FALLBACK_MODEL` to change the backup, or set
it to an empty value to disable model fallback.

### Optional NVIDIA Direct backend

Generate an API key from the
[NVIDIA Nemotron 3 Ultra build page](https://build.nvidia.com/nvidia/nemotron-3-ultra-550b-a55b/build).
Set `LLM_PROVIDER=nvidia` and `NVIDIA_API_KEY` in `backend/backend.env`, then
restart the backend. This sends model requests directly to NVIDIA's hosted API
and uses Nemotron 3 Ultra by default.

### 1. Backend

```bash
cd backend
pip install -r requirements.txt
```

Copy `backend/backend.env.example` if you ever need a fresh template — a real
`backend/backend.env` already exists; open it and fill in your keys:

| Key | Where to get it |
|---|---|
| `GEMINI_API_KEY` | https://aistudio.google.com/apikey |
| `GEOAPIFY_API_KEY` | https://myprojects.geoapify.com |
| `TOMTOM_API_KEY` | https://developer.tomtom.com |
| `OPENWEATHER_API_KEY` | https://home.openweathermap.org/api_keys |
| `DUFFEL_API_KEY` | https://app.duffel.com/join → Developers → Access tokens (instant, free unlimited test mode — covers both flights and hotels) |

Currency conversion (Frankfurter) and events/visa lookups (DuckDuckGo search)
need no key.

Run the API (this reads `HOST`/`PORT` from `backend.env`, so it's always in sync with the frontend's `VITE_API_BASE`):

```bash
cd backend
python main.py
```

### 2. Frontend

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173. It talks to the backend at whatever `VITE_API_BASE` in `frontend/.env` says (currently `http://localhost:8002`)
(configurable via `frontend/.env` → `VITE_API_BASE`).

## How it's put together

- **Agent loop**: `backend/agent/orchestrator.py` runs a tool-calling loop using
  Gemini, OpenRouter, or NVIDIA Direct. Each tool call is streamed to the frontend
  over Server-Sent Events (`POST /api/chat/stream`) as `tool_start` / `tool_end`
  events with a friendly label ("Finding the best flights for you…"), so the UI
  can show live progress instead of a blank spinner.
- **Tools**: `backend/tools/*.py`, one module per provider, matching the
  provider grouping in the original design. They're plain async Python
  functions today (not standalone MCP servers) — grouped and typed so they can
  be wrapped in real MCP servers later with minimal change, without paying for
  that complexity up front.
- **Deterministic planning**: budget math, itinerary optimization, and
  validation (`tools/budget.py`, `tools/optimizer.py`, `tools/validator.py`)
  are plain code, not LLM calls — the agent calls them as tools and reasons
  over their structured output.
- **Storage**: `backend/database.py` is a thin SQLite layer — sessions
  (trips), their chat history, and the latest itinerary/budget snapshot per
  session.
