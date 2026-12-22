import unittest

import database
from agent.language import foreign_places, reader_script
from google.genai import errors
from tests.test_agent_failures import TRIP, ChatCase, call, text


def plan(*names):
    return call("optimize_itinerary", **TRIP, places=[{"name": n, "category": "park"} for n in names])


class ReaderScriptTest(unittest.TestCase):
    def test_follows_the_latest_clear_message(self):
        for messages, expected in (
            (["trip to russia"], "LATIN"),
            (["поездка в Россию"], "CYRILLIC"),
            (["trip to russia", "add Красная площадь to day one please"], "LATIN"),
            (["поездка в Россию", "ok"], "CYRILLIC"),
            (["поездка в Россию", "please continue in English"], "LATIN"),
            (["trip to russia", "да"], "CYRILLIC"),
            (["東京に行きたいです", "3"], "CJK"),
            (["123"], None),
        ):
            with self.subTest(messages=messages):
                rows = [{"role": "user", "content": m} for m in messages]
                self.assertEqual(reader_script([*rows, {"role": "assistant", "content": "Привет"}]), expected)

    def test_finds_names_the_reader_cannot_read(self):
        itinerary = {
            "destination": "Москва",
            "days": [{"activities": [{"name": "Red Square"}, {"name": "Исторический музей"}, {"name": None}, {"name": "1812"}]}],
            "unscheduled_places": [{"name": "시원라씨"}],
        }
        self.assertEqual(foreign_places(itinerary, "LATIN"), ["Москва", "Исторический музей", "시원라씨"])
        self.assertEqual(foreign_places(itinerary, "CYRILLIC"), ["Red Square", "시원라씨"])
        self.assertEqual(foreign_places(itinerary, None), [])


class PlanLanguageTest(ChatCase):
    def names(self):
        return [a["name"] for a in self.saved()["itinerary"]["days"][0]["activities"]]

    def test_plan_is_saved_in_the_language_of_the_message(self):
        for message, original, translated in (
            ("Tokyo trip", "Исторический музей", "State Historical Museum"),
            ("поездка в Токио", "Red Square", "Красная площадь"),
        ):
            with self.subTest(message=message):
                self.session_id = database.create_session()
                reply = f"1. {translated}" if message == "Tokyo trip" else f"1. Токио\n2. {translated}"
                events = self.chat(plan(original), text(reply), text("Done"), message=message)
                self.assertEqual(self.names(), [translated])
                shown = [e["itinerary"] for e in events if e["type"] == "itinerary_update"]
                self.assertNotIn(original, str(shown))
                self.assertNotIn(original, str([e["result"] for e in events if e["type"] == "tool_end"]))
                self.assertNotIn("language", self.notices())

    def test_older_plan_is_translated_on_the_next_message(self):
        self.chat(plan("Исторический музей"), text("1. Исторический музей"), text("Done"))
        self.assertEqual(self.names(), ["Исторический музей"])
        self.assertIn("language", self.notices())
        events = self.chat(text("1. State Historical Museum"), text("Done"), message="is my plan ready?")
        self.assertEqual(self.names(), ["State Historical Museum"])
        self.assertNotIn("language", self.notices())
        self.assertIn("itinerary_update", [e["type"] for e in events])

    def test_failed_translation_keeps_the_plan_and_says_so(self):
        for failure in (errors.APIError(503, {}), text("Sorry"), text("")):
            with self.subTest(failure=failure):
                self.session_id = database.create_session()
                events = self.chat(plan("Исторический музей"), failure, text("Done"), message="Tokyo trip")
                self.assertEqual(events[-1]["type"], "done")
                self.assertEqual(self.names(), ["Исторический музей"])
                self.assertIn("language", self.notices())


if __name__ == "__main__":
    unittest.main()
