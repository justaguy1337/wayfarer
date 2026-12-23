import asyncio
import contextlib
import json
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import auth
import database
import main
from config import settings
from routers import chat
from tests.test_agent_failures import ChatCase, text
from tools import travel_requirements, web_search

PASSWORD = "a-long-test-password"


class LoginTest(ChatCase):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(settings, "app_password", PASSWORD))
        auth.failures.clear()
        self.addCleanup(auth.failures.clear)

    def login(self, password, client=None):
        return (client or self.client).post("/api/login", json={"password": password})

    def test_nothing_is_readable_or_changeable_without_signing_in(self):
        path = f"/api/sessions/{self.session_id}"
        for method, url, body in (
            ("GET", "/api/sessions", None), ("POST", "/api/sessions", {"title": "x"}), ("GET", path, None),
            ("PATCH", path, {"title": "x"}), ("DELETE", path, None),
            ("POST", "/api/chat/stream", {"session_id": self.session_id, "message": "hi"}),
        ):
            with self.subTest(method=method, url=url):
                self.assertEqual(self.client.request(method, url, json=body).status_code, 401)
        self.assertEqual(self.client.get("/api/health").status_code, 200)
        self.assertEqual(self.saved()["title"], "New trip")

    def test_the_password_signs_in(self):
        response = self.login(PASSWORD)
        self.assertEqual(response.status_code, 200)
        cookie = response.headers["set-cookie"].lower()
        self.assertIn("httponly", cookie)
        self.assertIn("samesite=strict", cookie)
        self.assertNotIn(PASSWORD, cookie)
        self.assertEqual(self.client.get("/api/sessions").status_code, 200)
        self.assertEqual(self.chat(text("Where from?"), force=False)[-1]["type"], "done")

    def test_the_cookie_is_https_only_on_an_https_site(self):
        secure = TestClient(main.app, base_url="https://testserver")
        self.assertIn("secure", self.login(PASSWORD, secure).headers["set-cookie"].lower())

    def test_wrong_forged_expired_and_old_cookies_are_refused(self):
        for wrong in ("", "nope", "пароль"):
            self.assertEqual(self.login(wrong).status_code, 401)
        good = auth.make_token()
        expiry, signature = good.split(".")
        for token in ("", "x", ".", "é.é", f"{int(expiry) + 99}.{signature}", auth.make_token(now=0)):
            with self.subTest(token=token):
                self.assertFalse(auth.valid_token(token))
        with patch.object(settings, "app_password", "a-different-password"):
            self.assertFalse(auth.valid_token(good))

    def test_guessing_is_stopped_without_signing_anyone_out(self):
        self.login(PASSWORD)
        stranger = TestClient(main.app)
        for _ in range(auth.MAX_FAILURES):
            self.assertEqual(self.login("wrong", stranger).status_code, 401)
        self.assertEqual(self.login(PASSWORD, stranger).status_code, 429)
        self.assertEqual(self.client.get("/api/sessions").status_code, 200)

    def test_an_online_copy_will_not_start_without_a_strong_password(self):
        self.enterContext(patch.object(settings, "require_login", True))
        for password, starts in (("", False), ("short", False), (PASSWORD, True)):
            with self.subTest(password=password), patch.object(settings, "app_password", password):
                with contextlib.nullcontext() if starts else self.assertRaises(RuntimeError):
                    auth.check_config()


class PublicTest(ChatCase):
    def setUp(self):
        super().setUp()  # self.session_id was made before the site opened to everyone, so it has no owner
        for name, value in (("public_access", True), ("app_password", PASSWORD), ("visitor_daily_limit", 2)):
            self.enterContext(patch.object(settings, name, value))
        self.other = TestClient(main.app)

    def open_trip(self, client):
        return client.post("/api/sessions", json={}).json()["id"]

    def titles(self, client):
        return [trip["title"] for trip in client.get("/api/sessions").json()]

    def test_each_browser_sees_only_its_own_trips(self):
        mine, theirs = self.open_trip(self.client), self.open_trip(self.other)
        self.assertEqual(len({mine, theirs, self.session_id}), 3)
        self.assertEqual([t["id"] for t in self.client.get("/api/sessions").json()], [mine])
        self.assertEqual(self.client.get(f"/api/sessions/{mine}").status_code, 200)

    def test_knowing_a_trips_address_is_not_enough(self):
        mine = self.open_trip(self.client)
        for trip in (mine, self.session_id):
            for method, url, body in (
                ("GET", f"/api/sessions/{trip}", None), ("PATCH", f"/api/sessions/{trip}", {"title": "x"}),
                ("DELETE", f"/api/sessions/{trip}", None), ("GET", f"/api/chat/{trip}/stream", None),
                ("POST", "/api/chat/stream", {"session_id": trip, "message": "hi"}),
            ):
                finished = chat.Run("secret plans")
                finished.publish(None)
                with self.subTest(method=method, url=url), patch.object(chat, "running", {trip: finished}):
                    self.assertEqual(self.other.request(method, url, json=body).status_code, 404)
        self.assertEqual(self.titles(self.client), ["New trip"])

    def test_the_browser_id_is_kept_out_of_reach(self):
        response = self.client.post("/api/sessions", json={})
        cookie = response.headers["set-cookie"].lower()
        self.assertIn("httponly", cookie)
        self.assertIn("samesite=strict", cookie)
        self.assertNotIn("owner", response.json())
        self.assertNotEqual(self.client.cookies[auth.VISITOR_COOKIE], "")
        self.other.cookies.set(auth.VISITOR_COOKIE, "")
        self.assertEqual(self.titles(self.other), [])

    def test_one_visitor_cannot_use_up_everyones_messages(self):
        self.enterContext(patch.object(settings, "daily_message_limit", 3))
        old = self.session_id
        self.session_id = self.open_trip(self.client)
        for _ in range(2):
            self.assertEqual(self.chat(text("Where from?"), force=False)[-1]["type"], "done")
        for _ in range(3):
            self.assertIn("your 2 messages", self.chat(force=False)[0]["message"])
        self.client = self.other
        self.session_id = self.open_trip(self.client)
        self.assertEqual(self.chat(text("Where from?"), force=False)[-1]["type"], "done")
        self.assertIn("Today's message limit", self.chat(force=False)[0]["message"])
        self.assertEqual(database.get_messages(old), [])

    def test_it_starts_without_a_password(self):
        with patch.object(settings, "require_login", True), patch.object(settings, "app_password", ""):
            auth.check_config()

    def test_the_page_is_told_whether_trips_are_private(self):
        self.assertTrue(self.client.get("/api/health").json()["public"])
        with patch.object(settings, "public_access", False):
            self.assertFalse(self.client.get("/api/health").json()["public"])


class LimitTest(ChatCase):
    def errors(self, events):
        return [e["message"] for e in events if e["type"] == "error"]

    def test_long_messages_and_titles_are_refused(self):
        body = {"session_id": self.session_id, "message": "x" * 4001}
        self.assertEqual(self.client.post("/api/chat/stream", json=body).status_code, 422)
        self.assertEqual(self.client.post("/api/sessions", json={"title": "x" * 201}).status_code, 422)
        self.assertEqual(database.get_messages(self.session_id), [])

    def test_the_daily_limit_counts_deleted_trips(self):
        self.enterContext(patch.object(settings, "daily_message_limit", 2))
        self.chat(text("Where from?"), force=False)
        self.client.delete(f"/api/sessions/{self.session_id}")
        self.session_id = database.create_session()
        self.chat(text("Where from?"), force=False)
        self.assertIn("Today", self.errors(self.chat(force=False))[0])
        self.assertEqual(len(self.prompts), 0)
        with patch.object(database, "_today", return_value="2099-01-01"):
            self.assertEqual(self.errors(self.chat(text("Where from?"), force=False)), [])

    def test_one_reply_at_a_time_per_trip_and_a_few_overall(self):
        for running in ({self.session_id: None}, {str(i): None for i in range(chat.MAX_RUNNING)}):
            with self.subTest(running=running), patch.object(chat, "running", running):
                before = dict(running)
                self.assertEqual(len(self.errors(self.chat(force=False))), 1)
                self.assertEqual(running, before)
        self.assertEqual(self.errors(self.chat(text("Where from?"), force=False)), [])
        self.assertEqual(chat.running, {})

    def test_a_quiet_reply_is_kept_open(self):
        async def slow():
            await asyncio.sleep(0.05)
            yield "data: {}\n\n"

        async def collect():
            return [chunk async for chunk in chat.keep_open(slow(), every=0.01)]

        chunks = asyncio.run(collect())
        self.assertEqual(chunks[-1], "data: {}\n\n")
        self.assertTrue(chunks[0].startswith(":"))


class BackupTest(ChatCase):
    def test_the_first_message_of_a_day_backs_up_and_keeps_a_week(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(settings, "backup_dir", os.path.join(folder, "backups")))
        for day in range(1, 10):
            with patch.object(database, "_today", return_value=f"2027-01-{day:02}"):
                self.chat(text("Where from?"), force=False)
        names = sorted(os.listdir(settings.backup_dir))
        self.assertEqual(names, [f"trips-2027-01-{day:02}.db" for day in range(3, 10)])
        with contextlib.closing(sqlite3.connect(os.path.join(settings.backup_dir, names[-1]))) as conn:
            self.assertEqual(conn.execute("SELECT id FROM sessions").fetchall(), [(self.session_id,)])

    def test_a_failed_backup_does_not_stop_the_chat(self):
        self.enterContext(patch.object(settings, "backup_dir", "\0bad"))
        self.assertEqual(self.chat(text("Where from?"), force=False)[-1]["type"], "done")


class WebSearchTest(unittest.TestCase):
    def test_an_empty_search_is_tried_once_more(self):
        for answers, expected in (([OSError(), [{"title": "a"}]], [{"title": "a"}]), ([[], [{"title": "b"}]], [{"title": "b"}])):
            with self.subTest(answers=answers), patch.object(web_search, "_search_sync", side_effect=answers):
                self.assertEqual(asyncio.run(web_search.web_search("visa")), expected)
        with patch.object(web_search, "_search_sync", side_effect=OSError) as search, self.assertRaises(OSError):
            asyncio.run(web_search.web_search("visa"))
        self.assertEqual(search.call_count, 2)

    def test_visa_search_uses_plain_words(self):
        with patch.object(web_search, "_search_sync", return_value=[{"title": "a"}]) as search:
            asyncio.run(travel_requirements.get_travel_requirements("Indian", "Japan", "2027-01-15"))
        self.assertNotIn("site:", search.call_args.args[0])


class CrossSiteTest(ChatCase):
    def test_other_websites_cannot_read_trips(self):
        for origin, allowed in (("http://localhost:5173", True), ("http://127.0.0.1:5199", True),
                                ("https://evil.example", False), ("http://localhost.evil.example", False)):
            with self.subTest(origin=origin):
                headers = self.client.get("/api/sessions", headers={"Origin": origin}).headers
                self.assertEqual("access-control-allow-origin" in headers, allowed)


if __name__ == "__main__":
    unittest.main()
