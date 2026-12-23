"""Who may open the app, and whose trips they see.

APP_PASSWORD puts one shared password on an online copy. PUBLIC_ACCESS opens it to everyone instead, and keeps
each browser's trips private. With neither, the app stays open, for use on your own computer.
"""

import hashlib
import hmac
import secrets
import time
from functools import lru_cache

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

import database
from config import settings

COOKIE = "wayfarer_login"
VISITOR_COOKIE = "wayfarer_visitor"
VISITOR_SECONDS = 365 * 24 * 3600
LOGIN_SECONDS = 7 * 24 * 3600
MAX_FAILURES = 20
FAILURE_WINDOW = 15 * 60
MIN_PASSWORD_LENGTH = 12

# Counted for everyone together, because a visitor's address can be faked. People already signed in aren't affected.
# shortcut: kept in memory, move to the database if the app ever runs as several processes
failures: list[float] = []

router = APIRouter(prefix="/api", tags=["login"])


class LoginRequest(BaseModel):
    password: str = Field(max_length=200)


def check_config() -> None:
    if settings.require_login and not settings.public_access and len(settings.app_password) < MIN_PASSWORD_LENGTH:
        raise RuntimeError(f"Set APP_PASSWORD to at least {MIN_PASSWORD_LENGTH} characters before putting Wayfarer online.")


@lru_cache(maxsize=4)
def _key(password: str) -> bytes:
    # Slow on purpose: a leaked cookie can't be used to guess the password quickly.
    return hashlib.scrypt(password.encode(), salt=b"wayfarer-login", n=2**14, r=8, p=1)


def _sign(expiry: str) -> str:
    return hmac.new(_key(settings.app_password), expiry.encode(), "sha256").hexdigest()


def make_token(now: float | None = None) -> str:
    expiry = str(int((time.time() if now is None else now) + LOGIN_SECONDS))
    return f"{expiry}.{_sign(expiry)}"


def valid_token(token: str) -> bool:
    expiry, _, signature = token.partition(".")
    if not hmac.compare_digest(signature.encode(), _sign(expiry).encode()):
        return False
    return int(expiry) > time.time()


def require_login(request: Request) -> None:
    if settings.app_password and not settings.public_access and not valid_token(request.cookies.get(COOKIE, "")):
        raise HTTPException(status_code=401, detail="Sign in to continue.")


def visitor(request: Request, response: Response) -> str:
    """The owner of this browser's trips. Empty unless the app is public, because then everyone shares them."""
    if not settings.public_access:
        return ""
    owner = request.cookies.get(VISITOR_COOKIE) or secrets.token_urlsafe(32)
    # Sent every time, so the year starts again with each visit.
    response.set_cookie(
        VISITOR_COOKIE, owner, max_age=VISITOR_SECONDS, httponly=True, samesite="strict", secure=request.url.scheme == "https",
    )
    return owner


def own_trip(session_id: str, owner: str) -> dict:
    """Someone else's trip looks the same as one that doesn't exist."""
    session = database.get_session(session_id)
    if session is None or session.pop("owner") != owner:
        raise HTTPException(status_code=404, detail="Session not found")
    return session


@router.post("/login")
def login(req: LoginRequest, request: Request, response: Response):
    now = time.time()
    failures[:] = [t for t in failures if t > now - FAILURE_WINDOW]
    if len(failures) >= MAX_FAILURES:
        raise HTTPException(status_code=429, detail="Too many wrong passwords. Wait 15 minutes, then try again.")
    if not hmac.compare_digest(req.password.encode(), settings.app_password.encode()):
        failures.append(now)
        raise HTTPException(status_code=401, detail="That password isn't right. Try again.")
    response.set_cookie(
        COOKIE, make_token(), max_age=LOGIN_SECONDS, httponly=True, samesite="strict", secure=request.url.scheme == "https",
    )
    return {"ok": True}
