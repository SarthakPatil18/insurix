"""API Dependencies: Session Scoping, Database, and Settings."""

import re
import secrets
import time
from collections import defaultdict, deque
from typing import Deque, Dict, Optional

from fastapi import Header, Request, Response
from backend.core.config import settings, Settings
from backend.core.errors import RateLimitError

_SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
_HITS: Dict[str, Deque[float]] = defaultdict(deque)


def get_settings() -> Settings:
    return settings


def _valid_session(value: Optional[str]) -> Optional[str]:
    if value and _SESSION_RE.fullmatch(value):
        return value
    return None


def get_session_id(
    request: Request,
    response: Response,
    x_session_id: Optional[str] = Header(default=None),
) -> str:
    """Resolves the caller session from a header or cookie, and sets the cookie when missing."""
    session_id = _valid_session(x_session_id) or _valid_session(request.cookies.get("insurix_session"))
    if session_id is None:
        session_id = secrets.token_hex(16)
    response.set_cookie(
        key="insurix_session",
        value=session_id,
        max_age=settings.SESSION_TTL,
        httponly=True,
        samesite="lax",
        secure=settings.APP_ENV == "production",
        path="/",
    )
    return session_id


def enforce_rate_limit(bucket: str, session_id: str) -> None:
    """Sliding one-minute cap for expensive routes, keyed by session."""
    now = time.monotonic()
    key = f"{bucket}:{session_id}"
    hits = _HITS[key]
    window = 60.0
    while hits and now - hits[0] > window:
        hits.popleft()
    if len(hits) >= settings.RATE_LIMIT_PER_MINUTE:
        raise RateLimitError()
    hits.append(now)
