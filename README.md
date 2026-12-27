# Wayfarer

An AI travel planner that researches a trip and builds a day-by-day itinerary through chat.

**[Live demo](https://wayfarer-productions.up.railway.app)** · [Technical reference](detailed_readme.md)

Tell Wayfarer where you want to go, when, and your budget. An LLM agent looks up flights, hotels, places, weather, events and visa information, then turns the results into a plan with a map, a budget and a schedule for each day. You can keep chatting to change it.

## Features

- **Agentic research:** the model chooses from 16 Python tools and combines their results into one plan.
- **Live progress:** each research step streams to the page as it happens, using server-sent events (SSE).
- **Checked itineraries:** plans with missing or empty days are repaired or rejected before they are saved. Schedules account for flight times, opening hours and distance between places.
- **Clear about uncertainty:** if a lookup fails, planning continues and the plan lists what still needs checking. Test fares are labelled.
- **Private trips without accounts:** in public mode, each browser sees only its own trips, with daily message limits.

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

1. FastAPI checks that the trip belongs to the visitor and that the daily limits aren't used up.
2. The agent loop asks for any missing essentials, then sends the conversation and the available tools to the model.
3. The model answers or requests a tool. Tools call travel services, or run plain Python for scheduling, budgets and validation.
4. Results return to the model until the plan is ready. Only plans that cover every day are saved.

## Tech stack

| Area | Technology |
| --- | --- |
| Backend | Python 3.11, FastAPI, SQLite |
| Frontend | React, Vite, MapLibre |
| LLM | NVIDIA API (`nvidia/nemotron-3.5-super-vl-120b-a12b`) |
| Travel data | Geoapify, TomTom, OpenWeather, Duffel, LiteAPI, Frankfurter, DuckDuckGo |
| Packaging | Docker |

## Getting started

You need Python 3.11, Node.js `^20.19.0 || >=22.12.0` and an [NVIDIA API key](https://build.nvidia.com).

1. Copy [`backend/backend.env.example`](backend/backend.env.example) to `backend/backend.env` and set `NVIDIA_API_KEY`. The travel keys are optional, but each one you leave out disables that lookup.

2. Start the backend:

   ```powershell
   cd backend
   python -m pip install -r requirements.txt
   python main.py
   ```

3. In a second terminal, start the frontend:

   ```powershell
   cd frontend
   npm ci
   npm run dev
   ```

4. Open <http://localhost:5173>.

## Tests

```powershell
cd backend
python -m unittest discover -s tests -t .
```

The tests use simulated services, so they need no API keys.

## Limitations

- Duffel and LiteAPI sandbox keys return test prices, not bookable ones.
- Weather forecasts cover only about the next five days.
- In public mode, clearing cookies removes access to saved trips.

## License

[MIT](LICENSE)
