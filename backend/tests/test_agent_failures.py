import json
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from google.genai import errors, types

import database
import main
from agent import chat_completions
from agent.registry import TOOL_FUNCTIONS
from config import settings
from tests.test_agent_turn import call, reply

TRIP = {"destination": "Tokyo", "start_date": "2027-01-10", "end_date": "2027-01-10"}
PLAN = call("optimize_itinerary", **TRIP, places=[{"name": "Park", "category": "park"}])
HOTELS = call("search_hotels", location="Tokyo", check_in="2027-01-10", check_out="2027-01-11")
FLIGHTS = call("search_flights", origin="BLR", destination="NRT", departure_date="2027-01-10")


def text(value):
    return reply(types.Part(text=value))


def tool(result):
    async def run(**_kwargs):
        return result

    return run


class ChatCase(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        for name, value in (
            ("database_path", os.path.join(folder, "test.db")), ("llm_provider", "openrouter"), ("openrouter_api_key", "test"),
        ):
            self.enterContext(patch.object(settings, name, value))
        database.init_db()
        self.session_id = database.create_session()
        self.client = TestClient(main.app)

    def chat(self, *script, message="Tokyo trip", **body):
        script = [*script, text("Summary")]
        self.prompts = []

        async def generate(**kwargs):
            self.prompts.append("".join(p.text or "" for c in kwargs["contents"] for p in c.parts))
            step = script.pop(0)
            if isinstance(step, Exception):
                raise step
            return step

        with patch.object(chat_completions, "generate_openrouter_content", generate):
            response = self.client.post(
                "/api/chat/stream", json={"session_id": self.session_id, "message": message, "force": True, **body}
            )

        return [json.loads(line[6:]) for line in response.text.split("\n\n") if line]

    def tools(self, **results):
        self.enterContext(patch.dict(TOOL_FUNCTIONS, {name: tool(result) for name, result in results.items()}))

    def saved(self):
        return database.get_session(self.session_id)

    def notices(self):
        return {notice["id"]: notice for notice in self.saved()["itinerary"]["notices"]}


class ChatFailureTest(ChatCase):
    def test_empty_replies_are_explained_and_keep_the_plan(self):
        for empty in (types.GenerateContentResponse(candidates=[]), text(""), text("  ")):
            events = self.chat(PLAN, empty)
            self.assertEqual(events[-1]["type"], "error")
            self.assertIn("empty reply", events[-1]["message"])
            self.assertIsNotNone(self.saved()["itinerary"])

    def test_unexpected_errors_are_not_shown_raw(self):
        cases = {
            "Something went wrong": KeyError("secret detail"),
            "Couldn't save": sqlite3.OperationalError("disk I/O error secret detail"),
            "GEMINI_API_KEY": errors.ClientError(403, {"error": {"message": "secret detail"}}),
            "request limit": errors.ClientError(429, {"error": {"message": "secret detail"}}),
            "temporarily": errors.ServerError(503, {"error": {"message": "secret detail"}}),
            "OpenRouter down": RuntimeError("OpenRouter down"),
        }
        for expected, error in cases.items():
            with self.subTest(expected=expected):
                message = self.chat(error)[-1]["message"]
                self.assertIn(expected, message)
                self.assertNotIn("secret detail", message)

    def test_retry_does_not_repeat_the_message(self):
        self.chat(RuntimeError("down"))
        self.chat(text("Hello"), retry=True)
        self.assertEqual([m["role"] for m in database.get_messages(self.session_id)], ["user", "assistant"])

    def test_retry_that_never_arrived_is_saved(self):
        self.chat(text("Hello"), retry=True)
        self.assertEqual([m["role"] for m in database.get_messages(self.session_id)], ["user", "assistant"])

    def test_database_errors_are_explained(self):
        with patch.object(database, "list_sessions", side_effect=sqlite3.OperationalError("secret detail")):
            response = self.client.get("/api/sessions")
        self.assertEqual(response.status_code, 503)
        self.assertIn("Couldn't", response.json()["detail"])
        self.assertNotIn("secret detail", response.text)

    def test_missing_lookups_are_listed_on_the_plan(self):
        self.tools(
            search_flights={"error": "x", "search_link": "https://www.google.com/travel/flights?q=a"},
            search_hotels={"hotels": [], "search_link": "https://www.google.com/travel/hotels?q=b"},
            search_events={"error": "x"},
            get_travel_requirements={"sources": []},
        )
        events = self.chat(
            FLIGHTS, HOTELS, call("search_events", location="Tokyo", start_date="a", end_date="b"),
            call("get_travel_requirements", nationality="Indian", destination="Japan", travel_date="a"), PLAN, text("Done"),
        )
        notices = self.notices()
        self.assertEqual(set(notices), {"flights:blr-nrt", "hotels:tokyo", "events:tokyo", "visa", "weather"})
        self.assertIn("flights", notices["flights:blr-nrt"]["url"])
        self.assertIn("hotels", notices["hotels:tokyo"]["url"])
        shown = [e["itinerary"]["notices"] for e in events if e["type"] == "itinerary_update"]
        self.assertEqual(shown[-1], self.saved()["itinerary"]["notices"])

    def test_notice_clears_when_a_later_search_works(self):
        self.tools(search_hotels={"error": "x"})
        self.chat(HOTELS, PLAN, text("Done"))
        self.assertIn("hotels:tokyo", self.notices())
        self.tools(search_hotels={"hotels": [{"name": "Inn", "price": 10}]})
        events = self.chat(HOTELS, text("Done"))
        self.assertNotIn("hotels:tokyo", self.notices())
        self.assertIn("itinerary_update", [e["type"] for e in events])

    def test_weather_notice_only_without_a_forecast(self):
        self.chat(PLAN, text("Done"))
        self.assertIn("weather", self.notices())
        forecast = {"2027-01-10": {"forecast_available": True, "rain_probability": 0}}
        self.chat(call("optimize_itinerary", **TRIP, places=[{"name": "Park"}], weather_by_date=forecast), text("Done"))
        self.assertNotIn("weather", self.notices())

    def test_costs_without_a_search_result_are_estimated(self):
        self.tools(
            search_flights={"offers": [{"id": "a", "price": 100, "currency": "USD"}]}, search_hotels={"error": "x"},
        )
        self.chat(FLIGHTS, HOTELS, PLAN, call("calculate_budget", flights=100, hotels=50, currency="USD"), text("Done"))
        self.assertEqual(self.saved()["budget"]["estimated"], ["hotels"])

    def test_converted_or_typed_fare_is_counted(self):
        self.tools(search_flights={"offers": [{"id": "a", "price": 500, "currency": "USD", "conversion_unavailable": True}]})
        self.chat(FLIGHTS, PLAN, call("calculate_budget", flights=41500, food=50, currency="INR"), text("Done"))
        self.assertEqual(self.saved()["budget"]["total_spend"], 41550)
        self.assertNotIn("currency", self.notices())

    def test_unconverted_price_is_left_out_even_after_a_converted_one(self):
        self.tools(search_flights={"offers": [
            {"id": "a", "price": 41000, "currency": "INR"},
            {"id": "b", "price": "500.00", "currency": "USD", "conversion_unavailable": True},
        ]})
        self.chat(FLIGHTS, PLAN, call("calculate_budget", flights=500, food=50, currency="INR"), text("Done"))
        self.assertEqual(self.saved()["budget"]["total_spend"], 50)

    def test_guess_after_a_failed_search_is_estimated(self):
        self.tools(search_hotels={"hotels": [{"name": "Inn", "price": 30000}]})
        self.chat(HOTELS, PLAN, text("Done"))
        self.tools(search_hotels={"error": "x"})
        for price, expected in ((50000, ["hotels"]), (30000, [])):
            with self.subTest(price=price):
                self.chat(HOTELS, call("calculate_budget", hotels=price), text("Done"))
                self.assertEqual(self.saved()["budget"]["estimated"], expected)

    def test_each_city_has_its_own_notice(self):
        def hotels(city):
            return call("search_hotels", location=city, check_in="a", check_out="b")

        async def search_hotels(location, **_kwargs):
            return {"error": "x"} if location in ("Tokyo", "Sydney") else {"hotels": [{"name": "Inn", "price": 10}]}

        with patch.dict(TOOL_FUNCTIONS, search_hotels=search_hotels):
            self.chat(hotels("Tokyo"), hotels("Kyoto"), PLAN, call("calculate_budget", hotels=50000), text("Done"))
            self.assertIn("Tokyo", self.notices()["hotels:tokyo"]["text"])
            self.assertEqual(self.saved()["budget"]["estimated"], ["hotels"])
            self.chat(hotels("Sydney"), hotels("Sydney CBD"), text("Done"))
            self.assertNotIn("hotels:sydney", self.notices())

    def test_failed_alternative_does_not_hide_found_flights(self):
        results = [{"offers": [{"id": "a", "price": 1}]}, {"error": "x"}]

        async def search_flights(**_kwargs):
            return results.pop(0)

        with patch.dict(TOOL_FUNCTIONS, search_flights=search_flights):
            self.chat(FLIGHTS, FLIGHTS, PLAN, text("Done"))
        self.assertFalse([key for key in self.notices() if key.startswith("flights")])

    def test_notices_survive_a_turn_that_ended_without_a_plan(self):
        self.tools(search_flights={"error": "x"})
        self.chat(FLIGHTS, text("Which dates?"))
        self.chat(PLAN, text("Done"), message="January")
        self.assertIn("flights:blr-nrt", self.notices())

    def test_retry_starts_from_a_clean_history(self):
        self.tools(search_flights={"error": "x"})
        self.chat(FLIGHTS, RuntimeError("down"))
        seen = []

        async def generate(contents, **_kwargs):
            seen.append(contents)
            return text("Hello")

        with patch.object(chat_completions, "generate_openrouter_content", generate):
            self.client.post("/api/chat/stream", json={
                "session_id": self.session_id, "message": "Tokyo trip", "force": True, "retry": True})
        self.assertEqual([content.role for content in seen[0]], ["user"])

    def test_retry_of_a_repeated_message_is_saved(self):
        self.chat(text("One"), message="continue")
        self.chat(text("Two"), message="continue", retry=True)
        self.assertEqual([m["role"] for m in database.get_messages(self.session_id)], ["user", "assistant"] * 2)

    def test_summary_failure_does_not_follow_a_finished_reply(self):
        real, calls = database.get_trip_summary, []

        def get_trip_summary(session_id):
            calls.append(1)
            if len(calls) > 1:
                raise sqlite3.OperationalError("locked")
            return real(session_id)

        with patch.object(database, "get_trip_summary", get_trip_summary):
            self.assertEqual(self.chat(text("Hello"))[-1]["type"], "done")

    def test_odd_weather_values(self):
        def edit(weather):
            day = {"day_number": 1, "date": "2027-01-10", "weather": weather, "activities": [{"name": "Park"}]}
            return call("modify_itinerary", day_number=1, itinerary={**TRIP, "days": [day]})

        self.assertEqual(self.chat(edit("Sunny"), text("Done"))[-1]["type"], "done")
        self.assertIn("weather", self.notices())
        self.chat(edit({"rain_probability": 90}), text("Done"))
        self.assertNotIn("weather", self.notices())

    def test_places_in_a_saved_plan_can_be_renamed(self):
        self.chat(PLAN, text("Done"))
        events = self.chat(call("rename_places", names=[{"old": "park", "new": "City Park"}, {"old": "Gone", "new": "X"}]), text("Done"))
        self.assertEqual(self.saved()["itinerary"]["days"][0]["activities"][0]["name"], "City Park")
        self.assertIn("itinerary_update", [e["type"] for e in events])
        result = next(e["result"] for e in events if e["type"] == "tool_end")
        self.assertEqual(result["not_found"], ["Gone"])

    def test_rename_without_a_match_or_plan_is_an_error(self):
        rename = call("rename_places", names=[{"old": "Gone", "new": "X"}])
        for script in ((rename,), (PLAN, rename)):
            events = self.chat(*script, text("Done"))
            self.assertIn("error", [e["result"] for e in events if e["type"] == "tool_end"][-1])

    def test_test_data_marker_cannot_be_lost_or_changed_by_the_model(self):
        self.tools(
            search_flights={"offers": [{"id": "off_1", "price": 100, "live_mode": False}]},
            search_hotels={"hotels": [{"name": "Inn", "price": 10, "live_mode": False}]},
        )
        for flight, hotel, expected in (
            ({"id": "off_1"}, {"name": "Inn"}, False),
            ({"id": "off_1", "live_mode": True}, {"name": "Inn", "live_mode": True}, False),
            ({"id": "off_9", "live_mode": True}, {"name": "Other", "live_mode": True}, None),
        ):
            with self.subTest(flight=flight):
                plan = call("optimize_itinerary", **TRIP, flight=flight, hotel=hotel, places=[{"name": "Park", "category": "park"}])
                self.chat(FLIGHTS, HOTELS, plan, text("Done"))
                saved = self.saved()["itinerary"]
                self.assertEqual([saved[k].get("live_mode") for k in ("flight", "hotel")], [expected] * 2)

    def test_guessed_hotel_saved_in_the_plan_stays_an_estimate(self):
        self.chat(call("optimize_itinerary", **TRIP, hotel={"name": "Guess", "price": 500}, places=[{"name": "Park", "category": "park"}]), text("Done"))
        self.chat(call("calculate_budget", hotels=500), text("Done"))
        self.assertEqual(self.saved()["budget"]["estimated"], ["hotels"])

    def test_unconverted_flight_price_stays_out_of_the_total(self):
        self.tools(search_flights={"offers": [{"id": "a", "price": 100, "currency": "USD", "conversion_unavailable": True}]})
        self.chat(FLIGHTS, PLAN, call("calculate_budget", flights=100, food=50, currency="INR"), text("Done"))
        self.assertEqual(self.saved()["budget"]["total_spend"], 50)
        self.assertIn("currency", self.notices())


if __name__ == "__main__":
    unittest.main()
