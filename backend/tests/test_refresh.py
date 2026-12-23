import asyncio
import json
import unittest
from unittest.mock import patch

from fastapi import HTTPException

import database
from models import ChatRequest
from routers import chat, trips
from tests.test_agent_failures import ChatCase


class RefreshTest(ChatCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(chat.running.clear)

    async def agent(self, session_id, message, **_options):
        """Stands in for the AI: saves the message, then waits to be told to finish."""
        self.calls = getattr(self, "calls", 0) + 1
        database.add_message(session_id, "user", content=message)
        yield {"type": "tool_start", "tool": "search_places"}
        await self.finish.wait()
        database.add_message(session_id, "assistant", content="Your plan")
        yield {"type": "token", "content": "Your plan"}
        yield {"type": "done"}
        await self.summary.wait()

    def run_page(self, steps):
        async def main():
            self.finish, self.summary = asyncio.Event(), asyncio.Event()
            with patch.object(chat, "run_agent_turn", self.agent):
                await steps()
                self.finish.set()
                self.summary.set()
                await asyncio.gather(*chat.tasks, return_exceptions=True)

        asyncio.run(main())

    def send(self, message="Goa trip", **options):
        return chat.chat_stream(ChatRequest(session_id=self.session_id, message=message, **options), "")

    async def read(self, response, count=None):
        events = []
        async for chunk in response.body_iterator:
            if chunk.startswith("data:"):
                events.append(json.loads(chunk[5:]))
            if count and len(events) == count:
                break
        return [e.get("content") or e.get("message") or e["type"] for e in events]

    async def refresh(self, response):
        page = asyncio.create_task(self.read(response))
        await asyncio.sleep(0.01)
        page.cancel()
        await asyncio.sleep(0.01)

    def replies(self):
        return [m["content"] for m in database.get_messages(self.session_id) if m["role"] == "assistant"]

    def test_the_plan_is_finished_when_the_page_leaves(self):
        async def steps():
            await self.refresh(await self.send())
            self.assertEqual((await trips.get_session(self.session_id, ""))["running"], "Goa trip")
            self.finish.set()
            self.summary.set()
            await asyncio.gather(*chat.tasks)
            self.assertIsNone((await trips.get_session(self.session_id, ""))["running"])

        self.run_page(steps)
        self.assertEqual(self.replies(), ["Your plan"])

    def test_a_returning_page_sees_everything_from_the_start(self):
        async def steps():
            await self.refresh(await self.send())
            pages = [asyncio.create_task(self.read(await chat.follow_chat(self.session_id, ""))) for _ in range(2)]
            await asyncio.sleep(0.01)
            self.finish.set()
            self.summary.set()
            for page in pages:
                self.assertEqual(await page, ["tool_start", "Your plan", "done"])

        self.run_page(steps)
        self.assertEqual(self.calls, 1)

    def test_trying_again_joins_the_reply_instead_of_starting_another(self):
        async def steps():
            await self.refresh(await self.send())
            self.assertEqual(await self.read(await self.send(retry=True), 1), ["tool_start"])
            self.assertIn("still answering", (await self.read(await self.send("Another message")))[0])

        self.run_page(steps)
        self.assertEqual(self.calls, 1)

    def test_a_new_message_does_not_wait_for_the_hidden_summary(self):
        async def steps():
            self.finish.set()
            await self.read(await self.send(), 3)
            self.assertEqual(await self.read(await self.send("Add a beach"), 1), ["tool_start"])

        self.run_page(steps)
        self.assertEqual(self.calls, 2)

    def test_following_a_finished_trip_says_so(self):
        async def steps():
            with self.assertRaises(HTTPException) as caught:
                await chat.follow_chat(self.session_id, "")
            self.assertEqual(caught.exception.status_code, 404)

        self.run_page(steps)

    def test_deleting_a_trip_stops_its_reply(self):
        async def steps():
            await self.refresh(await self.send())
            await trips.delete_session(self.session_id, "")
            await asyncio.gather(*chat.tasks, return_exceptions=True)
            self.assertEqual(chat.running, {})

        self.run_page(steps)
        self.assertEqual(self.replies(), [])

    def test_a_stuck_reply_is_given_up(self):
        async def steps():
            with patch.object(chat, "MAX_SECONDS", 0.02):
                self.assertIn("too long", (await self.read(await self.send()))[-1])
            self.assertEqual(chat.running, {})

        self.run_page(steps)


if __name__ == "__main__":
    unittest.main()
