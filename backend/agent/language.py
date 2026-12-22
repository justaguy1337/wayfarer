"""Keeps the plan readable for the user, whatever language the place data came back in."""

import re
import unicodedata
from collections import Counter

from google.genai import types

from tools.modifier import rename_places

# Japanese mixes three scripts, and Chinese shares one of them.
SCRIPT_GROUPS = {"HIRAGANA": "CJK", "KATAKANA": "CJK"}
CLEAR_LENGTH = 10


def _main_script(text: str) -> str | None:
    scripts = Counter(unicodedata.name(c, "?").split()[0] for c in text or "" if c.isalpha())
    if not scripts:
        return None
    script = scripts.most_common(1)[0][0]
    return SCRIPT_GROUPS.get(script, script)


def _reader_message(rows: list[dict]) -> str:
    """The latest message that shows the user's language. A short "ok" could come from anyone."""
    messages = [row["content"] for row in rows if row["role"] == "user" and _main_script(row["content"])]
    for message in reversed(messages):
        if _main_script(message) != "LATIN" or sum(c.isalpha() for c in message) >= CLEAR_LENGTH:
            return message
    return messages[-1] if messages else ""


def reader_script(rows: list[dict]) -> str | None:
    return _main_script(_reader_message(rows))


def foreign_places(itinerary: dict, script: str | None) -> list[str]:
    """Names in the plan written in another script than the user's."""
    # shortcut: French and English share a script, so those rely on the prompt; compare languages if that proves weak
    places = [a for day in itinerary.get("days", []) for a in day.get("activities", [])]
    places += itinerary.get("unscheduled_places") or []
    names = [itinerary.get("destination"), *(p.get("name") for p in places)]
    return list(dict.fromkeys(n for n in names if script and _main_script(n) not in (None, script)))


async def translate_places(generate, itinerary: dict, rows: list[dict]) -> bool:
    """Translates foreign names in place. Returns False if any had to stay as they were."""
    script = reader_script(rows)
    names = foreign_places(itinerary, script)
    if not names:
        return True
    prompt = (
        "Translate these place names into the language of the traveller's message, as a guidebook in that language "
        "would print them. Translate words such as museum, garden or street, and respell only people's and proper "
        "names in that language's alphabet. Reply with only the translations, one per line, keeping the numbers.\n\n"
        f'Traveller\'s message: "{_reader_message(rows)[:300]}"\n\n'
        + "\n".join(f"{i}. {name}" for i, name in enumerate(names, 1))
    )
    try:
        response = await generate(
            contents=[types.Content(role="user", parts=[types.Part(text=prompt)])],
            config=types.GenerateContentConfig(temperature=0),
        )
        lines = re.findall(r"^\W*(\d+)[.)]\s*(.+?)[\s*]*$", response.text or "", re.MULTILINE)
    except Exception:
        return False  # the plan matters more than its language, and a notice tells the user
    translated = {names[int(n) - 1]: text for n, text in lines if 0 < int(n) <= len(names) and _main_script(text) == script}
    itinerary["destination"] = translated.get(itinerary.get("destination"), itinerary.get("destination"))
    rename_places(itinerary, [{"old": old, "new": new} for old, new in translated.items()])
    return not foreign_places(itinerary, script)


def language_notice(itinerary: dict, rows: list[dict]) -> list[dict]:
    if not foreign_places(itinerary, reader_script(rows)):
        return []
    return [{"id": "language", "text": "Some place names couldn't be translated. Send another message and I'll try again."}]
