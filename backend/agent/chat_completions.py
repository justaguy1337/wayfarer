import asyncio
import json

import httpx
from google.genai import types

from agent.tool_schemas import TOOLS


class ChatCompletionsRateLimitError(RuntimeError):
    pass


class NvidiaConnectionError(RuntimeError):
    pass


def _rate_limit_source(response: httpx.Response) -> str | None:
    try:
        return (response.json().get("error", {}).get("metadata") or {}).get("limit_source")
    except (AttributeError, ValueError):
        return None


def _messages(contents: list[types.Content], system_instruction: str | None) -> list[dict]:
    messages = []
    if system_instruction:
        messages.append({"role": "system", "content": system_instruction})

    pending = []
    for index, content in enumerate(contents):
        parts = content.parts or []
        if parts and all(part.function_response for part in parts):
            for part in parts:
                if pending:
                    messages.append({
                        "role": "tool",
                        "tool_call_id": pending.pop(0),
                        "content": json.dumps(part.function_response.response),
                    })
            continue

        # A saved turn can end partway through a batch of tool calls.
        for call_id in pending:
            messages.append({
                "role": "tool",
                "tool_call_id": call_id,
                "content": '{"error":"The previous turn ended before this tool completed."}',
            })
        pending.clear()

        message = {
            "role": "assistant" if content.role == "model" else "user",
            "content": "".join(part.text or "" for part in parts),
        }
        calls = []
        for part_index, part in enumerate(parts):
            call = part.function_call
            if call:
                call_id = call.id or f"call_{index}_{part_index}"
                pending.append(call_id)
                calls.append({
                    "id": call_id,
                    "type": "function",
                    "function": {"name": call.name, "arguments": json.dumps(call.args or {})},
                })
        if calls:
            message["tool_calls"] = calls
        messages.append(message)

    return messages


def _payload(contents: list[types.Content], config: types.GenerateContentConfig) -> dict:
    payload = {"messages": _messages(contents, config.system_instruction)}
    if config.temperature is not None:
        payload["temperature"] = config.temperature
    if config.tools:
        payload["tools"] = TOOLS
    if config.max_output_tokens is not None:
        payload["max_tokens"] = config.max_output_tokens
    return payload


async def generate_openrouter_content(
    *,
    api_key: str,
    model: str,
    contents: list[types.Content],
    config: types.GenerateContentConfig,
    fallback_model: str = "",
) -> types.GenerateContentResponse:
    payload = _payload(contents, config)
    payload["reasoning"] = {"enabled": False}
    if fallback_model and fallback_model != model:
        payload["models"] = [model, fallback_model]
    else:
        payload["model"] = model
    try:
        async with httpx.AsyncClient(timeout=45) as client:
            for attempt in range(2):
                response = await client.post(
                    "https://openrouter.ai/api/v1/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}"},
                    json=payload,
                )
                if response.status_code != 429:
                    break
                source = _rate_limit_source(response)
                if source != "upstream_provider_shared_pool" or attempt:
                    break
                retry_after = response.headers.get("Retry-After", "2")
                if not retry_after.isascii() or not retry_after.isdecimal() or len(retry_after) > 2:
                    break
                delay = int(retry_after)
                if delay > 5:
                    break
                await asyncio.sleep(max(delay, 1))
    except httpx.RequestError as exc:
        raise RuntimeError("Could not reach OpenRouter. Please try again in a moment.") from exc

    if response.status_code == 429:
        if source == "upstream_provider_shared_pool":
            raise ChatCompletionsRateLimitError("OpenRouter's model providers are temporarily rate-limited. Please try again shortly.")
        if source == "openrouter_free_tier_daily":
            raise ChatCompletionsRateLimitError("Your OpenRouter free daily request limit was reached. Try again after it resets.")
        if source == "openrouter_free_tier_per_minute":
            raise ChatCompletionsRateLimitError("Your OpenRouter free per-minute limit was reached. Please try again shortly.")
        raise ChatCompletionsRateLimitError("OpenRouter returned a rate limit (429). The request can be retried after the limit resets.")
    if response.status_code == 404:
        raise RuntimeError("OpenRouter could not route the request. Check the configured models' availability.")
    if response.status_code >= 500:
        raise RuntimeError("OpenRouter or the model provider is temporarily unavailable. Please try again.")
    if not response.is_success:
        raise RuntimeError(f"OpenRouter rejected the request (HTTP {response.status_code}). Check your API key and model settings.")
    return _parse_response(response, "OpenRouter")


async def generate_nvidia_content(
    *, api_key: str, model: str, contents: list[types.Content], config: types.GenerateContentConfig
) -> types.GenerateContentResponse:
    payload = _payload(contents, config)
    payload["model"] = model
    payload["stream"] = True
    payload["chat_template_kwargs"] = {"enable_thinking": bool(config.tools)}
    if config.tools:
        payload["chat_template_kwargs"].update(medium_effort=True, force_nonempty_content=True)

    try:
        async with (
            asyncio.timeout(150),
            httpx.AsyncClient(timeout=httpx.Timeout(60, connect=10)) as client,
            client.stream(
                "POST",
                "https://integrate.api.nvidia.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json=payload,
            ) as response,
        ):
            if response.status_code == 429:
                raise ChatCompletionsRateLimitError("NVIDIA is rate-limiting requests. Please try again shortly.")
            if response.status_code >= 500:
                raise RuntimeError("NVIDIA's model endpoint is temporarily unavailable. Please try again.")
            if not response.is_success:
                raise RuntimeError(f"NVIDIA rejected the request (HTTP {response.status_code}). Check your NVIDIA API key and model settings.")
            if "application/json" in response.headers.get("content-type", ""):
                await response.aread()
                return _parse_response(response, "NVIDIA")
            return _parse_message(await _collect_nvidia_stream(response), "NVIDIA")
    except httpx.ConnectTimeout as exc:
        raise NvidiaConnectionError("Connecting to NVIDIA timed out. Please try again shortly.") from exc
    except (httpx.TimeoutException, TimeoutError) as exc:
        raise NvidiaConnectionError("NVIDIA took too long to respond. Please try again shortly.") from exc
    except httpx.RequestError as exc:
        raise NvidiaConnectionError("The connection to NVIDIA failed. Please try again shortly.") from exc


async def _collect_nvidia_stream(response: httpx.Response) -> dict:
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
                raise NvidiaConnectionError("NVIDIA interrupted its response. Please try again shortly.")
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
                    raise NvidiaConnectionError("NVIDIA stopped before finishing its response. Please try again.")
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise NvidiaConnectionError("NVIDIA returned an invalid stream. Please try again.") from exc
    finally:
        await lines.aclose()
    if not finished:
        raise NvidiaConnectionError("NVIDIA closed the stream before finishing. Please try again shortly.")
    return {"content": "".join(text), "tool_calls": [calls[index] for index in sorted(calls)]}


def _parse_response(response: httpx.Response, provider: str) -> types.GenerateContentResponse:
    try:
        message = response.json()["choices"][0]["message"]
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise RuntimeError(f"{provider} returned an invalid or empty response. Please try again.") from exc
    return _parse_message(message, provider)


def _parse_message(message: dict, provider: str) -> types.GenerateContentResponse:
    try:
        parts = [types.Part(text=message["content"])] if message.get("content") else []
        for tool_call in message.get("tool_calls") or []:
            function = tool_call["function"]
            parts.append(types.Part(function_call=types.FunctionCall(
                id=tool_call["id"], name=function["name"], args=json.loads(function["arguments"]),
            )))
        if not parts:
            raise ValueError("Empty response")
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise RuntimeError(f"{provider} returned an invalid or empty response. Please try again.") from exc

    return types.GenerateContentResponse(
        candidates=[types.Candidate(content=types.Content(role="model", parts=parts))]
    )
