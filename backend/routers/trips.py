from fastapi import APIRouter, HTTPException

import database
from models import CreateSessionRequest, RenameSessionRequest
from routers import chat
from tools.currency import preferred_currency
from tools.flights import convert_flight_prices

router = APIRouter(prefix="/api/sessions", tags=["sessions"])


@router.get("")
def list_sessions():
    return database.list_sessions()


@router.post("")
def create_session(req: CreateSessionRequest):
    title = req.title or database.DEFAULT_TRIP_TITLE
    session_id = title == database.DEFAULT_TRIP_TITLE and database.reuse_empty_session()
    session_id = session_id or database.create_session(title)
    return database.get_session(session_id)


@router.get("/{session_id}")
async def get_session(session_id: str):
    session = database.get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    session["messages"] = [
        m for m in database.get_messages(session_id) if m["role"] in ("user", "assistant") and m["content"]
    ]
    run = chat.running.get(session_id)
    session["running"] = run.message if run else None
    currency = preferred_currency(session["messages"]) or (session["budget"] or {}).get("currency")
    itinerary = session["itinerary"] or {}
    chosen = itinerary.get("flight")
    options = session["flight_options"]
    if currency and (chosen or options):
        converted = await convert_flight_prices([*([chosen] if chosen else []), *(options or [])], currency)
        if chosen:
            itinerary["flight"] = converted.pop(0)
        if options:
            session["flight_options"] = converted
    return session


@router.patch("/{session_id}")
def rename_session(session_id: str, req: RenameSessionRequest):
    if database.get_session(session_id) is None:
        raise HTTPException(status_code=404, detail="Session not found")
    database.rename_session(session_id, req.title)
    return database.get_session(session_id)


@router.delete("/{session_id}")
async def delete_session(session_id: str):
    if database.get_session(session_id) is None:
        raise HTTPException(status_code=404, detail="Session not found")
    chat.stop(session_id)
    database.delete_session(session_id)
    return {"ok": True}
