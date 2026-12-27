import unittest
from datetime import date

import database
from tests.test_agent_failures import PLAN, ChatCase, text


class OpeningQuestionTest(ChatCase):
    def test_question_uses_the_chat_so_far_and_one_call(self):
        events = self.chat(text("DESTINATION: Goa\nORIGIN: MISSING\nDATES: long weekend\nBUDGET: MISSING\n\nWhich dates suit you?"), message="long weekend in Goa for two", force=False)
        self.assertEqual([e["content"] for e in events if e["type"] == "token"], ["Which dates suit you?"])
        self.assertEqual(len(self.prompts), 1)
        self.assertIn(str(date.today().year), self.prompts[0])

        self.chat(text("And your budget?"), message="1. Bangalore", force=False)
        for earlier in ("long weekend in Goa for two", "Which dates suit you?", "1. Bangalore"):
            self.assertIn(earlier, self.prompts[0])

        self.chat(text("And your dates?"), message="50000 rupees", force=False)
        self.assertIn("1. Bangalore", self.prompts[0])
        self.assertNotIn("Which dates suit you?", self.prompts[0])  # examples in old questions were taken as answers

    def test_first_summary_covers_the_messages_before_the_plan(self):
        self.chat(text("Which dates?"), message="Tokyo from Bangalore", force=False)
        self.chat(text("ORIGIN: Bangalore\nDATES: 10 January\nBUDGET: 50000 rupees\nHow many travelers?"), PLAN, text("Done"), message="10 January, 50000 rupees", force=False)
        self.assertIn("Tokyo from Bangalore", self.prompts[-1])
        self.assertIn("10 January, 50000 rupees", self.prompts[-1])
        self.assertEqual(self.saved()["trip_summary"], "Summary")

    def test_labels_in_another_style_still_work(self):
        for reply in ("**ORIGIN:** Pune\n**DATES:** 10 January\n**BUDGET:** no limit", "- origin: Pune\n\n- budget: any", "DESTINATION: MISSING\nORIGIN: any"):
            with self.subTest(reply=reply):
                events = self.chat(text(reply), PLAN, text("Done"), message="Tokyo, 10 January, no limit", force=False)
                self.assertEqual([e["content"] for e in events if e["type"] == "token"], ["Done"])
                self.session_id = database.create_session()


if __name__ == "__main__":
    unittest.main()
