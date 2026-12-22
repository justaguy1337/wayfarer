import unittest

import database
from tests.test_agent_failures import ChatCase


class NewTripTest(ChatCase):
    def new(self):
        return self.client.post("/api/sessions", json={"title": "New trip"}).json()["id"]

    def test_an_unused_new_trip_is_reused(self):
        self.assertEqual(self.new(), self.session_id)
        database.create_session("Goa trip")
        self.assertEqual(self.new(), self.session_id)
        self.assertEqual(database.list_sessions()[0]["id"], self.session_id)

    def test_a_trip_with_messages_or_a_name_is_never_reused(self):
        database.add_message(self.session_id, "user", "hi")
        second = self.new()
        self.assertNotEqual(second, self.session_id)
        database.rename_session(second, "Goa ideas")
        self.assertNotIn(self.new(), (self.session_id, second))


if __name__ == "__main__":
    unittest.main()
