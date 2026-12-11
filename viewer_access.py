"""Track one revocable, short-lived invitation for the hosted school cabinet."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from http.cookies import CookieError, SimpleCookie
from math import ceil
import re
import secrets
from threading import Lock
import time

COOKIE_NAME = "school_viewer_session"
TOKEN_FORMAT = re.compile(r"[A-Za-z0-9_-]{43}")
INVITE_SECONDS = 7 * 24 * 60 * 60
SESSION_LIMIT = 1_024


@dataclass(frozen=True)
class Invite:
    digest: bytes
    deadline: float
    expires_at: str


def token_digest(token):
    if not isinstance(token, str) or not TOKEN_FORMAT.fullmatch(token):
        return None
    return sha256(token.encode("ascii")).digest()


def cookie_digest(header):
    if not header:
        return None
    cookie = SimpleCookie()
    try:
        cookie.load(header)
    except CookieError:
        return None
    viewer = cookie.get(COOKIE_NAME)
    return token_digest(viewer.value) if viewer else None


def session_cookie(token, max_age):
    return f"{COOKIE_NAME}={token}; Path=/api/viewer; Max-Age={max_age}; HttpOnly; SameSite=Strict; Secure"


class ViewerAccess:
    def __init__(self):
        self._lock = Lock()
        self._invite = None
        self._sessions = {}

    def _active_locked(self, now):
        if self._invite and self._invite.deadline <= now:
            self._invite = None
            self._sessions.clear()
        return self._invite

    def status(self):
        with self._lock:
            invite = self._active_locked(time.monotonic())
            if invite:
                return {"active": True, "expiresAt": invite.expires_at}
            return {"active": False}

    def create_invite(self):
        token = secrets.token_urlsafe(32)
        with self._lock:
            expires = datetime.now(timezone.utc) + timedelta(seconds=INVITE_SECONDS)
            self._invite = Invite(
                token_digest(token),
                time.monotonic() + INVITE_SECONDS,
                expires.isoformat(),
            )
            self._sessions.clear()
            return {"token": token, "expiresAt": self._invite.expires_at}

    def revoke(self):
        with self._lock:
            self._invite = None
            self._sessions.clear()

    def exchange(self, token, old_cookie):
        digest = token_digest(token)
        if digest is None:
            return None
        with self._lock:
            now = time.monotonic()
            invite = self._active_locked(now)
            if not invite or not secrets.compare_digest(invite.digest, digest):
                return None
            session_token = secrets.token_urlsafe(32)
            self._sessions.pop(cookie_digest(old_cookie), None)
            if len(self._sessions) >= SESSION_LIMIT:
                self._sessions.pop(next(iter(self._sessions)))
            self._sessions[token_digest(session_token)] = None
            return session_cookie(session_token, ceil(invite.deadline - now))

    def has_session(self, header):
        digest = cookie_digest(header)
        with self._lock:
            return self._active_locked(time.monotonic()) is not None and digest in self._sessions

    def end_session(self, header):
        with self._lock:
            self._sessions.pop(cookie_digest(header), None)
        return session_cookie("", 0)
