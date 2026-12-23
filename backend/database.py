import json
import logging
import sqlite3
import time
import uuid
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path

from config import settings

DEFAULT_TRIP_TITLE = "New trip"
UNAVAILABLE_MESSAGE = (
    "Couldn't save or load your trip. Check that the disk isn't full and no other program is using the trip database."
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL DEFAULT 'New trip',
    itinerary TEXT,
    budget TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT,
    tool_calls TEXT,
    tool_call_id TEXT,
    name TEXT,
    created_at REAL NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions (id)
);

CREATE TABLE IF NOT EXISTS usage (
    day TEXT PRIMARY KEY,
    messages INTEGER NOT NULL
);
"""

# Add new columns here, not in SCHEMA, which doesn't change a table that already exists.
SESSION_COLUMN_MIGRATIONS = {
    "trip_summary": "TEXT",
    "flight_options": "TEXT",
    "hotel_options": "TEXT",
    "owner": "TEXT NOT NULL DEFAULT ''",  # the browser it belongs to on a public copy, otherwise empty
}


@contextmanager
def get_db():
    conn = sqlite3.connect(settings.database_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    with get_db() as conn:
        conn.executescript(SCHEMA)
        existing = {row["name"] for row in conn.execute("PRAGMA table_info(sessions)")}
        for col, col_type in SESSION_COLUMN_MIGRATIONS.items():
            if col not in existing:
                conn.execute(f"ALTER TABLE sessions ADD COLUMN {col} {col_type}")


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _count(key: str) -> int:
    with get_db() as conn:
        return conn.execute(
            "INSERT INTO usage VALUES (?, 1) ON CONFLICT (day) DO UPDATE SET messages = messages + 1 RETURNING messages",
            (key,),
        ).fetchone()[0]


def count_visitor_message(owner: str) -> bool:
    """Like count_message, for one browser. Clearing cookies resets it, so the limit for everyone still matters."""
    return _count(f"{_today()} {owner}") <= settings.visitor_daily_limit


def count_message() -> bool:
    """Counts one message towards today's limit. Returns False if the limit was already reached."""
    count = _count(_today())
    if count == 1 and settings.backup_dir:
        try:
            _back_up()
        except (OSError, ValueError, sqlite3.Error):
            logging.exception("Backup failed")
    return not settings.daily_message_limit or count <= settings.daily_message_limit


def _back_up() -> None:
    folder = Path(settings.backup_dir)
    folder.mkdir(parents=True, exist_ok=True)
    with get_db() as source, closing(sqlite3.connect(folder / f"trips-{_today()}.db")) as copy:
        source.backup(copy)
    for old in sorted(folder.glob("trips-*.db"))[:-7]:
        old.unlink()


def create_session(title: str = "New trip", owner: str = "") -> str:
    session_id = str(uuid.uuid4())
    now = time.time()
    with get_db() as conn:
        conn.execute(
            "INSERT INTO sessions (id, title, itinerary, budget, created_at, updated_at, owner) VALUES (?, ?, NULL, NULL, ?, ?, ?)",
            (session_id, title, now, now, owner),
        )
    return session_id


def reuse_empty_session(owner: str = "") -> str | None:
    """An unused "New trip" moved to the top of the list, so opening the app doesn't pile up blank trips."""
    with get_db() as conn:
        row = conn.execute(
            """SELECT id FROM sessions s WHERE title = ? AND owner = ? AND itinerary IS NULL
               AND NOT EXISTS (SELECT 1 FROM messages WHERE session_id = s.id) ORDER BY updated_at DESC""",
            (DEFAULT_TRIP_TITLE, owner),
        ).fetchone()
        if row:
            conn.execute("UPDATE sessions SET updated_at = ? WHERE id = ?", (time.time(), row["id"]))
        return row["id"] if row else None


def list_sessions(owner: str = "") -> list[dict]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT id, title, created_at, updated_at FROM sessions WHERE owner = ? ORDER BY updated_at DESC", (owner,)
        ).fetchall()
        return [dict(r) for r in rows]


def get_session(session_id: str) -> dict | None:
    with get_db() as conn:
        row = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if not row:
            return None
        data = dict(row)
        data["itinerary"] = json.loads(data["itinerary"]) if data["itinerary"] else None
        data["budget"] = json.loads(data["budget"]) if data["budget"] else None
        data["flight_options"] = json.loads(data["flight_options"]) if data["flight_options"] else None
        data["hotel_options"] = json.loads(data["hotel_options"]) if data["hotel_options"] else None
        return data


def delete_session(session_id: str):
    with get_db() as conn:
        conn.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
        conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))


def rename_session(session_id: str, title: str, *, only_if_default: bool = False) -> bool:
    query = "UPDATE sessions SET title = ?, updated_at = ? WHERE id = ?"
    params = (title, time.time(), session_id)
    if only_if_default:
        query += " AND title = ?"
        params += (DEFAULT_TRIP_TITLE,)
    with get_db() as conn:
        return conn.execute(query, params).rowcount > 0


def save_itinerary(session_id: str, itinerary: dict):
    with get_db() as conn:
        conn.execute(
            "UPDATE sessions SET itinerary = ?, updated_at = ? WHERE id = ?",
            (json.dumps(itinerary), time.time(), session_id),
        )


def save_budget(session_id: str, budget: dict):
    with get_db() as conn:
        conn.execute(
            "UPDATE sessions SET budget = ?, updated_at = ? WHERE id = ?",
            (json.dumps(budget), time.time(), session_id),
        )


def save_trip_summary(session_id: str, summary: str):
    with get_db() as conn:
        conn.execute("UPDATE sessions SET trip_summary = ? WHERE id = ?", (summary, session_id))


def get_trip_summary(session_id: str) -> str | None:
    with get_db() as conn:
        row = conn.execute("SELECT trip_summary FROM sessions WHERE id = ?", (session_id,)).fetchone()
        return row["trip_summary"] if row else None


def save_flight_options(session_id: str, options: list[dict]):
    with get_db() as conn:
        conn.execute("UPDATE sessions SET flight_options = ? WHERE id = ?", (json.dumps(options), session_id))


def save_hotel_options(session_id: str, options: list[dict]):
    with get_db() as conn:
        conn.execute("UPDATE sessions SET hotel_options = ? WHERE id = ?", (json.dumps(options), session_id))


def add_message(
    session_id: str,
    role: str,
    content: str | None = None,
    tool_calls: list | None = None,
    tool_call_id: str | None = None,
    name: str | None = None,
):
    now = time.time()
    with get_db() as conn:
        conn.execute(
            """INSERT INTO messages (session_id, role, content, tool_calls, tool_call_id, name, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                session_id,
                role,
                content,
                json.dumps(tool_calls) if tool_calls else None,
                tool_call_id,
                name,
                now,
            ),
        )
        conn.execute("UPDATE sessions SET updated_at = ? WHERE id = ?", (now, session_id))


def delete_messages_after(session_id: str, message_id: int):
    with get_db() as conn:
        conn.execute("DELETE FROM messages WHERE session_id = ? AND id > ?", (session_id, message_id))


def get_messages(session_id: str) -> list[dict]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM messages WHERE session_id = ? ORDER BY id ASC", (session_id,)
        ).fetchall()
        result = []
        for r in rows:
            d = dict(r)
            d["tool_calls"] = json.loads(d["tool_calls"]) if d["tool_calls"] else None
            result.append(d)
        return result
