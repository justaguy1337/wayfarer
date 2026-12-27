import json
import unittest
from unittest.mock import patch

import httpx

from agent import nvidia
from agent.orchestrator import _build_messages
from config import settings

REAL_CLIENT = httpx.AsyncClient


def stream(*deltas, finish="stop", done=True):
    lines = [json.dumps({"choices": [{"delta": delta}]}) for delta in deltas]
    lines.append(json.dumps({"choices": [{"delta": {}, "finish_reason": finish}]}))
    body = "".join(f"data: {line}\n\n" for line in [*lines, *(["[DONE]"] if done else [])])
    return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})


class NvidiaTest(unittest.IsolatedAsyncioTestCase):
    async def ask(self, response, **options):
        def answer(request):
            self.sent, self.headers = json.loads(request.content), request.headers
            if isinstance(response, Exception):
                raise response
            return response

        with patch.object(settings, "nvidia_api_key", "test-key"), patch.object(
            httpx, "AsyncClient", lambda **kwargs: REAL_CLIENT(transport=httpx.MockTransport(answer), **kwargs)
        ):
            return await nvidia.generate([{"role": "user", "content": "hi"}], temperature=0.5, **options)

    async def test_a_streamed_reply_is_joined(self):
        reply = await self.ask(stream({"content": "Hel"}, {"content": "lo"}), max_tokens=10)
        self.assertEqual(reply, {"content": "Hello", "tool_calls": []})
        self.assertEqual(self.headers["authorization"], "Bearer test-key")
        self.assertEqual(self.sent["max_tokens"], 10)
        self.assertNotIn("tools", self.sent)

    async def test_streamed_tool_calls_are_joined(self):
        reply = await self.ask(stream(
            {"tool_calls": [{"index": 0, "id": "a", "function": {"name": "get_weather", "arguments": '{"loc'}}]},
            {"tool_calls": [{"index": 0, "function": {"arguments": 'ation": "Goa"}'}}]},
            finish="tool_calls",
        ), tools=True)
        self.assertEqual(reply["tool_calls"], [{"id": "a", "name": "get_weather", "args": {"location": "Goa"}}])
        self.assertEqual(self.sent["tools"], nvidia.TOOLS)

    async def test_failures_are_explained(self):
        cut_off = httpx.Response(200, text='data: {"choices": [{"delta": {"content": "Hi"}}]}\n\n', headers={"content-type": "text/event-stream"})
        bad_args = stream({"tool_calls": [{"index": 0, "id": "a", "function": {"name": "x", "arguments": "[]"}}]})
        for response, retryable, expected in (
            (httpx.Response(429), True, "rate-limiting"), (httpx.Response(503), False, "unavailable"),
            (httpx.Response(401), False, "API key"), (httpx.Response(404), False, "NVIDIA_MODEL"), (httpx.ConnectError("x"), True, "connection"),
            (httpx.ReadTimeout("x"), True, "too long"), (cut_off, True, "before finishing"),
            (stream({"content": "Hi"}, finish="length"), True, "before finishing"),
            (stream(), False, "empty"), (bad_args, False, "invalid"),
        ):
            with self.subTest(expected=expected), self.assertRaises(RuntimeError) as caught:
                await self.ask(response)
            self.assertIn(expected, str(caught.exception))
            self.assertEqual(isinstance(caught.exception, nvidia.NvidiaUnavailableError), retryable)


class HistoryTest(unittest.TestCase):
    def test_every_saved_tool_call_gets_one_answer(self):
        def row(role, content=None, calls=None):
            return {"role": role, "content": content, "tool_calls": calls}

        calls = [{"id": "", "name": "get_weather", "arguments": "{}"}, {"id": "", "name": "search_hotels", "arguments": None}]
        messages = _build_messages("rules", [
            row("user", "Goa"), row("assistant", calls=calls), row("tool", '{"ok": 1}'), row("user", "again"),
        ])
        self.assertEqual([m["role"] for m in messages], ["system", "user", "assistant", "tool", "tool", "user"])
        asked = [call["id"] for call in messages[2]["tool_calls"]]
        self.assertEqual([m["tool_call_id"] for m in messages[3:5]], asked)
        self.assertEqual(len(set(asked)), 2)
        self.assertEqual(messages[3]["content"], '{"ok": 1}')
        self.assertIn("error", messages[4]["content"])


if __name__ == "__main__":
    unittest.main()
