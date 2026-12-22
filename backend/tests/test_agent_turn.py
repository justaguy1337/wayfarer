import os
import tempfile
import unittest
from unittest.mock import patch

from google.genai import types

import database
from agent import chat_completions, orchestrator
from agent.registry import TOOL_FUNCTIONS
from config import settings


def reply(*parts):
    return types.GenerateContentResponse(
        candidates=[types.Candidate(content=types.Content(role="model", parts=list(parts)))]
    )


def call(name, **args):
    return reply(types.Part(function_call=types.FunctionCall(id=name, name=name, args=args)))


class AgentTurnTest(unittest.IsolatedAsyncioTestCase):
    async def run_turn(self, script):
        async def generate(**_kwargs):
            return script.pop(0)

        with tempfile.TemporaryDirectory() as folder, \
                patch.object(settings, "database_path", os.path.join(folder, "test.db")), \
                patch.object(settings, "llm_provider", "openrouter"), \
                patch.object(settings, "openrouter_api_key", "test"), \
                patch.object(chat_completions, "generate_openrouter_content", generate):
            database.init_db()
            session_id = database.create_session()
            events = [e async for e in orchestrator.run_agent_turn(session_id, "Tokyo trip", force=True)]
            return events, database.get_session(session_id)["itinerary"]

    async def test_calls_over_the_limit_are_not_shown_as_failures(self):
        ran = []

        async def search_hotels(**_kwargs):
            ran.append(1)
            return {"hotels": []}

        searches = [call("search_hotels", location="Sydney", check_in="2027-01-04", check_out="2027-01-05") for _ in range(5)]
        with patch.dict(TOOL_FUNCTIONS, search_hotels=search_hotels):
            events, _ = await self.run_turn([*searches, reply(types.Part(text="Done")), reply(types.Part(text="Summary"))])
        self.assertEqual(len(ran), 3)
        self.assertEqual([e["type"] for e in events if e["type"].startswith("tool_")], ["tool_start", "tool_end"] * 3)

    async def test_typed_times_survive_an_edit_that_drops_them(self):
        day = {"day_number": 1, "date": "2027-01-10", "activities": []}
        added = {"name": "Cafe", "start_time": "17:30", "end_time": "18:30"}
        _, saved = await self.run_turn([
            call("optimize_itinerary", destination="Tokyo", start_date="2027-01-10", end_date="2027-01-10",
                 places=[{"name": "Park", "category": "park"}], landing_time="2027-01-10T14:00"),
            call("modify_itinerary", day_number=1, add_activity=added, itinerary={
                "destination": "Tokyo", "start_date": "2027-01-10", "end_date": "2027-01-10", "days": [day]}),
            reply(types.Part(text="Done")),
            reply(types.Part(text="Summary")),
        ])
        self.assertEqual(saved["days"][0]["activities"], [added])
        self.assertEqual(saved["landing_time"], "2027-01-10T14:00")
        self.assertIn("departure day", saved["schedule_note"])

    async def test_flight_times_survive_a_model_that_drops_them(self):
        offers = [
            {"id": f"off_{i}", "price": 100, "itineraries": [
                {"segments": [{"departure_time": "2027-01-10T02:00:00", "arrival_time": "2027-01-10T12:00:00"}]}
            ]}
            for i in range(10)
        ]
        script = [
            call("search_flights", origin="BLR", destination="NRT", departure_date="2027-01-10"),
            call("optimize_itinerary", destination="Tokyo", start_date="2027-01-10", end_date="2027-01-10",
                 places=[{"name": "Park", "category": "park"}], flight={"id": "off_7", "price": 100}),
            reply(types.Part(text="Done")),
            reply(types.Part(text="Summary")),
        ]

        async def search_flights(**_kwargs):
            return {"offers": offers}

        with patch.dict(TOOL_FUNCTIONS, search_flights=search_flights):
            events, saved = await self.run_turn(script)

        self.assertEqual(events[-1]["type"], "done")
        self.assertEqual(saved["days"][0]["activities"][0]["start_time"], "13:30")


if __name__ == "__main__":
    unittest.main()
