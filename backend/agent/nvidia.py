"""The only place that talks to the AI model. Messages use the Chat Completions format throughout."""

import asyncio
import json

import httpx

from agent.tool_schemas import TOOLS
from config import settings

URL = "https://integrate.api.nvidia.com/v1/chat/completions"


class NvidiaUnavailableError(RuntimeError):
    """A rate limit or a lost connection, so asking again soon may work."""


async def generate(messages: list[dict], *, tools: bool = False, temperature: float, max_tokens: int | None = None) -> dict:
    """The model's reply as {"content": text, "tool_calls": [{"id", "name", "args"}]}."""
    payload = {
        "model": settings.nvidia_model,
        "messages": messages,
        "temperature": temperature,
        "stream": True,
        "chat_template_kwargs": {"enable_thinking": tools},
    }
    if tools:
        payload["tools"] = TOOLS
        payload["chat_template_kwargs"].update(medium_effort=True, force_nonempty_content=True)
    if max_tokens is not None:
        payload["max_tokens"] = max_tokens

    try:
        async with (
            asyncio.timeout(150),
            httpx.AsyncClient(timeout=httpx.Timeout(60, connect=10)) as client,
            client.stream(
                "POST", URL, headers={"Authorization": f"Bearer {settings.nvidia_api_key}"}, json=payload,
            ) as response,
        ):
            if response.status_code == 429:
                raise NvidiaUnavailableError("NVIDIA is rate-limiting requests. Please try again shortly.")
            if response.status_code == 404:
                raise RuntimeError("NVIDIA no longer offers this AI model. The site owner needs to set NVIDIA_MODEL to another one.")
            if response.status_code >= 500:
                raise RuntimeError("NVIDIA's model endpoint is temporarily unavailable. Please try again.")
            if not response.is_success:
                raise RuntimeError(f"NVIDIA rejected the request (HTTP {response.status_code}). Check your NVIDIA API key and model settings.")
            if "application/json" in response.headers.get("content-type", ""):
                await response.aread()
                return _parse_response(response)
            return _parse_message(await _collect_stream(response))
    except httpx.ConnectTimeout as exc:
        raise NvidiaUnavailableError("Connecting to NVIDIA timed out. Please try again shortly.") from exc
    except (httpx.TimeoutException, TimeoutError) as exc:
        raise NvidiaUnavailableError("NVIDIA took too long to respond. Please try again shortly.") from exc
    except httpx.RequestError as exc:
        raise NvidiaUnavailableError("The connection to NVIDIA failed. Please try again shortly.") from exc


async def _collect_stream(response: httpx.Response) -> dict:
    text = []
    calls = {}
    finished = False
    lines = response.aiter_lines()
    try:
        async for line in lines:
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                finished = True
                break
            chunk = json.loads(data)
            if chunk.get("error"):
                raise NvidiaUnavailableError("NVIDIA interrupted its response. Please try again shortly.")
            for choice in chunk.get("choices") or []:
                delta = choice.get("delta") or {}
                if content := delta.get("content"):
                    text.append(content)
                for update in delta.get("tool_calls") or []:
                    call = calls.setdefault(update["index"], {
                        "id": "", "function": {"name": "", "arguments": ""},
                    })
                    if update.get("id"):
                        call["id"] = update["id"]
                    function = update.get("function") or {}
                    for key in ("name", "arguments"):
                        call["function"][key] += function.get(key) or ""
                if choice.get("finish_reason") in ("stop", "tool_calls"):
                    finished = True
                elif choice.get("finish_reason"):
                    raise NvidiaUnavailableError("NVIDIA stopped before finishing its response. Please try again.")
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise NvidiaUnavailableError("NVIDIA returned an invalid stream. Please try again.") from exc
    finally:
        await lines.aclose()
    if not finished:
        raise NvidiaUnavailableError("NVIDIA closed the stream before finishing. Please try again shortly.")
    return {"content": "".join(text), "tool_calls": [calls[index] for index in sorted(calls)]}


def _parse_response(response: httpx.Response) -> dict:
    try:
        message = response.json()["choices"][0]["message"]
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise RuntimeError("NVIDIA returned an invalid or empty response. Please try again.") from exc
    return _parse_message(message)


def _parse_message(message: dict) -> dict:
    try:
        calls = [
            {"id": call["id"], "name": call["function"]["name"], "args": json.loads(call["function"]["arguments"])}
            for call in message.get("tool_calls") or []
        ]
        content = message.get("content") or ""
        if not (content or calls) or not all(isinstance(call["args"], dict) for call in calls):
            raise ValueError("Unusable response")
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise RuntimeError("NVIDIA returned an invalid or empty response. Please try again.") from exc
    return {"content": content, "tool_calls": calls}
