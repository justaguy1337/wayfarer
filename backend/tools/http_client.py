import asyncio

import httpx

from config import settings

RETRY_DELAY = 1
TEMPORARY_STATUSES = {502, 503, 504}


class ServiceError(Exception):
    """A lookup failed. The message is safe to show: it never contains the request address or key."""


async def request_json(service: str, setting: str, method: str, url: str, *, timeout: float = 20, expected: type = dict, **request):
    """Calls a travel service, retrying once after a temporary failure. setting names its key in backend.env."""
    key = getattr(settings, setting.lower())
    if not key:
        raise ServiceError(f"{setting} is not configured in backend.env")

    async with httpx.AsyncClient(timeout=timeout) as client:
        for attempt in range(2):
            if attempt:
                await asyncio.sleep(RETRY_DELAY)
            try:
                response = await client.request(method, url, **request)
            except httpx.RequestError:
                response = None
                continue
            except (UnicodeError, httpx.InvalidURL):
                raise ServiceError(f"{setting} in backend.env contains invalid characters. Tell the user to copy it again.") from None
            if response.status_code not in TEMPORARY_STATUSES:
                break

    if response is None:
        raise ServiceError(f"Could not reach {service}. Continue without it and tell the user it is unavailable.")
    status = response.status_code
    if status in (401, 403):
        raise ServiceError(
            f"{service} rejected {setting} in backend.env. Tell the user to check that the whole key was "
            "copied, then restart the backend. Do not call this tool again."
        )
    if status == 429:
        raise ServiceError(f"{service}'s request limit was reached. Continue without it and tell the user to try later.")
    if status >= 500:
        raise ServiceError(f"{service} is temporarily unavailable. Continue without it and tell the user.")
    if status >= 400:
        raise ServiceError(f"{service} refused the request (HTTP {status}): {response.text.replace(key, '[key]')[:300]}")
    try:
        data = response.json()
    except ValueError:
        data = None
    if not isinstance(data, expected):
        raise ServiceError(f"{service} sent an unreadable reply. Continue without it and tell the user.")
    return data
