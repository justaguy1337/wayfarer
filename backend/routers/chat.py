import asyncio
import json
import logging
import sqlite3

import httpx
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from google.genai import errors

import database
from agent.orchestrator import run_agent_turn
from auth import own_trip, visitor
from config import settings
from models import ChatRequest

router = APIRouter(prefix="/api/chat", tags=["chat"])

MAX_RUNNING = 3
MAX_SECONDS = 15 * 60  # a reply nobody is watching must not hold its place forever


class Run:
    """One reply. It works on its own, so pages can leave and come back without stopping it."""

    def __init__(self, message: str):
        self.message = message
        self.chunks: list[str] = []
        self.finished = False
        self.task: asyncio.Task | None = None
        self._news = asyncio.Event()

    def publish(self, event: dict | None) -> None:
        """Passes an event to every page watching. None means there are no more."""
        if event is None:
            self.finished = True
        else:
            self.chunks.append(f"data: {json.dumps(event, default=str)}\n\n")
        news, self._news = self._news, asyncio.Event()
        news.set()

    async def follow(self):
        """Everything so far, then the rest as it happens."""
        sent = 0
        while True:
            news = self._news
            while sent < len(self.chunks):
                yield self.chunks[sent]
                sent += 1
            if self.finished:
                return
            if news is self._news:
                await news.wait()


# shortcut: kept in memory, so restarting the backend stops replies. Move to a job queue if that becomes a problem
running: dict[str, Run] = {}
tasks: set[asyncio.Task] = set()  # Python can drop a task that nothing refers to


def _refusal(session_id: str, owner: str) -> str | None:
    if session_id in running:
        return "Wayfarer is still answering your last message on this trip. Wait for it to finish, then try again."
    if len(running) >= MAX_RUNNING:
        return "Wayfarer is busy with other trips. Try again in a minute."
    if owner and not database.count_visitor_message(owner):
        return f"You've used your {settings.visitor_daily_limit} messages for today. Your trips are saved, so come back tomorrow."
    if not database.count_message():
        return "Today's message limit has been reached. Your trips are saved, so come back tomorrow."
    return None


async def keep_open(chunks, every: float = 15):
    """Sends a comment while the AI is quiet, because hosting services close connections that look idle."""
    chunks = aiter(chunks)
    waiting = None
    try:
        while True:
            waiting = asyncio.ensure_future(anext(chunks))
            while not (await asyncio.wait({waiting}, timeout=every))[0]:
                yield ": still working\n\n"
            try:
                yield waiting.result()
            except StopAsyncIteration:
                return
    finally:
        if waiting:
            waiting.cancel()


def _error_message(exc: Exception) -> str:
    """Text that is safe and useful to show. Details go to the server log."""
    if isinstance(exc, RuntimeError):  # raised by our own code with a readable message
        return str(exc)
    logging.error("Chat turn failed", exc_info=exc)
    if isinstance(exc, sqlite3.Error):
        return database.UNAVAILABLE_MESSAGE
    if isinstance(exc, TimeoutError):
        return "That took too long, so Wayfarer stopped. Anything already on your plan is saved. Try again."
    if isinstance(exc, httpx.RequestError):
        return "Couldn't reach the AI model. Check your internet connection and try again."
    if isinstance(exc, errors.APIError):
        if exc.code == 429:
            return "Gemini's request limit was reached. Wait a little, then try again."
        if exc.code in (401, 403) or "API key" in str(exc):
            return "Gemini rejected GEMINI_API_KEY in backend.env. Check the key, then restart the backend."
        if exc.code >= 500:
            return "Gemini is temporarily overloaded. Try again in a moment."
    return "Something went wrong while planning. Your saved trip is unchanged, so try again."


async def _answer(req: ChatRequest, run: Run) -> None:
    def release():
        if running.get(req.session_id) is run:
            del running[req.session_id]

    try:
        async with asyncio.timeout(MAX_SECONDS):
            async for event in run_agent_turn(req.session_id, req.message, force=req.force, retry=req.retry):
                if event["type"] == "done":
                    release()  # only the hidden trip summary is left, so the next message can start
                run.publish(event)
    except Exception as exc:
        run.publish({"type": "error", "message": _error_message(exc)})
    finally:
        release()
        run.publish(None)


def stop(session_id: str) -> None:
    if run := running.get(session_id):
        run.task.cancel()


def _stream(run: Run) -> StreamingResponse:
    return StreamingResponse(
        keep_open(run.follow()),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/stream")
async def chat_stream(req: ChatRequest, owner: str = Depends(visitor)):
    own_trip(req.session_id, owner)

    current = running.get(req.session_id)
    if current and req.retry and current.message == req.message:
        return _stream(current)

    run = Run(req.message)
    if refusal := _refusal(req.session_id, owner):
        run.publish({"type": "error", "message": refusal})
        run.publish(None)
        return _stream(run)

    running[req.session_id] = run
    run.task = asyncio.create_task(_answer(req, run))
    tasks.add(run.task)
    run.task.add_done_callback(tasks.discard)
    return _stream(run)


@router.get("/{session_id}/stream")
async def follow_chat(session_id: str, owner: str = Depends(visitor)):
    """Rejoins a reply that is still being written, for example after the page was refreshed."""
    own_trip(session_id, owner)
    if (run := running.get(session_id)) is None:
        raise HTTPException(status_code=404, detail="That reply has already finished.")
    return _stream(run)
