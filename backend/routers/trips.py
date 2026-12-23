from fastapi import APIRouter, Depends

import database
from auth import own_trip, visitor
from models import CreateSessionRequest, RenameSessionRequest
from routers import chat
from tools.currency import preferred_currency
from tools.flights import convert_flight_prices

router = APIRouter(prefix="/api/sessions", tags=["sessions"])


@router.get("")
def list_sessions(owner: str = Depends(visitor)):
    return database.list_sessions(owner)


@router.post("")
def create_session(req: CreateSessionRequest, owner: str = Depends(visitor)):
    title = req.title or database.DEFAULT_TRIP_TITLE
    session_id = title == database.DEFAULT_TRIP_TITLE and database.reuse_empty_session(owner)
    session_id = session_id or database.create_session(title, owner)
    return own_trip(session_id, owner)


@router.get("/{session_id}")
async def get_session(session_id: str, owner: str = Depends(visitor)):
    session = own_trip(session_id, owner)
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
def rename_session(session_id: str, req: RenameSessionRequest, owner: str = Depends(visitor)):
    own_trip(session_id, owner)
    database.rename_session(session_id, req.title)
    return own_trip(session_id, owner)


@router.delete("/{session_id}")
async def delete_session(session_id: str, owner: str = Depends(visitor)):
    own_trip(session_id, owner)
    chat.stop(session_id)
    database.delete_session(session_id)
    return {"ok": True}
