from config import settings
from tools.http_client import request_json

DUFFEL_BASE = "https://api.duffel.com"


def _headers() -> dict:
    return {
        "Authorization": f"Bearer {settings.duffel_api_key}",
        "Duffel-Version": "v2",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }


async def duffel_post(path: str, data: dict) -> dict:
    return await request_json(
        "Duffel", "DUFFEL_API_KEY", "POST", f"{DUFFEL_BASE}{path}", timeout=30, json={"data": data}, headers=_headers()
    )
