import unittest
from datetime import date

import database
from tests.test_agent_failures import PLAN, ChatCase, text


class OpeningQuestionTest(ChatCase):
    def test_question_uses_the_chat_so_far_and_one_call(self):
        events = self.chat(text("MISSING: dates, budget\nWhich dates suit you?"), message="long weekend in Goa for two", force=False)
        self.assertEqual([e["content"] for e in events if e["type"] == "token"], ["Which dates suit you?"])
        self.assertEqual(len(self.prompts), 1)
        self.assertIn(str(date.today().year), self.prompts[0])

        self.chat(text("And your budget?"), message="1. Bangalore", force=False)
        for earlier in ("long weekend in Goa for two", "Which dates suit you?", "1. Bangalore"):
            self.assertIn(earlier, self.prompts[0])

    def test_first_summary_covers_the_messages_before_the_plan(self):
        self.chat(text("Which dates?"), message="Tokyo from Bangalore", force=False)
        self.chat(text("MISSING: none\nHow many travelers?"), PLAN, text("Done"), message="10 January, 50000 rupees", force=False)
        self.assertIn("Tokyo from Bangalore", self.prompts[-1])
        self.assertIn("10 January, 50000 rupees", self.prompts[-1])
        self.assertEqual(self.saved()["trip_summary"], "Summary")

    def test_a_missing_line_in_another_style_still_works(self):
        for reply in ("**MISSING:** None", "missing: none.", "MISSING:"):
            with self.subTest(reply=reply):
                events = self.chat(text(reply), PLAN, text("Done"), message="Tokyo, 10 January, no limit", force=False)
                self.assertEqual([e["content"] for e in events if e["type"] == "token"], ["Done"])
                self.session_id = database.create_session()


if __name__ == "__main__":
    unittest.main()
