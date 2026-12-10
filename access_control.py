"""Password setup and server-side sessions for the school cabinet."""

import getpass
import hashlib
import secrets
import sqlite3
import time
import warnings
from contextlib import closing
from dataclasses import dataclass
from http.cookies import CookieError, SimpleCookie
from threading import BoundedSemaphore, Lock

ROLES = ("admin", "viewer")
ROLE_LABELS = {"admin": "Әкімші", "viewer": "Көруші"}
COOKIE_NAME = "school_session"
PASSWORD_MIN = 12
PASSWORD_MAX = 256
PBKDF2_ITERATIONS = 600_000
SESSION_SECONDS = 8 * 60 * 60
ATTEMPT_SECONDS = 5 * 60
ATTEMPT_LIMIT = 8
MAX_TRACKED_CLIENTS = 1_024
MAX_SESSIONS = 1_024


@dataclass(frozen=True)
class Credential:
    salt: bytes
    digest: bytes


def password_bytes(password):
    if not isinstance(password, str) or not PASSWORD_MIN <= len(password) <= PASSWORD_MAX:
        raise ValueError("Құпиясөз 12–256 таңбадан тұруы керек.")
    if not password.strip():
        raise ValueError("Құпиясөзге кемінде бір бос емес таңба енгізіңіз.")
    return password.encode("utf-8")


def digest_password(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password, salt, PBKDF2_ITERATIONS)


def credential_from_password(password):
    salt = secrets.token_bytes(32)
    return Credential(salt, digest_password(password_bytes(password), salt))


def read_credentials(database):
    if not database.is_file():
        return None
    with closing(sqlite3.connect(database)) as db:
        exists = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'access_credentials'"
        ).fetchone()
        if not exists:
            return None
        rows = db.execute("SELECT role, salt, digest FROM access_credentials").fetchall()
    credentials = {role: Credential(salt, digest) for role, salt, digest in rows}
    if credentials.keys() != set(ROLES) or any(
        not isinstance(value.salt, bytes) or len(value.salt) != 32
        or not isinstance(value.digest, bytes) or len(value.digest) != 32
        for value in credentials.values()
    ):
        raise ValueError("Кіру баптауларын оқу мүмкін болмады. --setup-access пәрменін қайта орындаңыз.")
    return credentials


def store_credentials(database, passwords):
    if passwords.keys() != set(ROLES):
        raise ValueError("Әкімші мен көрушіге құпиясөз тағайындаңыз.")
    if passwords["admin"] == passwords["viewer"]:
        raise ValueError("Әкімші мен көрушінің құпиясөздері әртүрлі болуы керек.")
    values = {role: credential_from_password(password) for role, password in passwords.items()}
    with closing(sqlite3.connect(database)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS access_credentials (
            role TEXT PRIMARY KEY CHECK (role IN ('admin', 'viewer')),
            salt BLOB NOT NULL,
            digest BLOB NOT NULL
        )""")
        db.executemany(
            "INSERT OR REPLACE INTO access_credentials (role, salt, digest) VALUES (?, ?, ?)",
            [(role, credentials.salt, credentials.digest) for role, credentials in values.items()],
        )


def setup_access(database):
    passwords = {}
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        for role in ROLES:
            label = ROLE_LABELS[role]
            while True:
                password = getpass.getpass(f"{label} құпиясөзі (кемінде {PASSWORD_MIN} таңба): ")
                try:
                    password_bytes(password)
                except ValueError as error:
                    print(error)
                    continue
                if password in passwords.values():
                    print("Әкімші мен көрушінің құпиясөздері әртүрлі болуы керек.")
                    continue
                if password != getpass.getpass(f"{label} құпиясөзін қайталаңыз: "):
                    print("Құпиясөздер сәйкес келмеді. Қайта енгізіңіз.")
                    continue
                passwords[role] = password
                break
    store_credentials(database, passwords)


def token_from_cookie(header):
    if not header:
        return None
    cookies = SimpleCookie()
    try:
        cookies.load(header)
    except CookieError:
        return None
    cookie = cookies.get(COOKIE_NAME)
    return cookie.value if cookie and len(cookie.value) == 43 else None


class AccessControl:
    def __init__(self, credentials, secure_cookie=False):
        self.credentials = credentials
        self.secure_cookie = secure_cookie
        self.sessions = {}
        self.failures = {}
        self.lock = Lock()
        self.password_checks = BoundedSemaphore(4)

    def authenticate(self, role, password, client):
        credential = self.credentials.get(role) if isinstance(role, str) else None
        if credential is None:
            return False
        key = (client, role)
        now = time.monotonic()
        with self.lock:
            expires, failures = self.failures.get(key, (0, 0))
            if expires > now and failures >= ATTEMPT_LIMIT:
                return None
        if not self.password_checks.acquire(blocking=False):
            return None
        try:
            try:
                candidate = digest_password(password_bytes(password), credential.salt)
                valid = secrets.compare_digest(candidate, credential.digest)
            except ValueError:
                valid = False
        finally:
            self.password_checks.release()

        with self.lock:
            if valid:
                self.failures.pop(key, None)
            else:
                if len(self.failures) >= MAX_TRACKED_CLIENTS:
                    self.failures = {key: item for key, item in self.failures.items() if item[0] > now}
                    if len(self.failures) >= MAX_TRACKED_CLIENTS:
                        self.failures.pop(next(iter(self.failures)))
                expires, failures = self.failures.get(key, (0, 0))
                if expires <= now:
                    expires, failures = now + ATTEMPT_SECONDS, 0
                self.failures[key] = expires, failures + 1
        return valid

    def role(self, cookie_header):
        token = token_from_cookie(cookie_header)
        if token is None:
            return None
        with self.lock:
            session = self.sessions.get(token)
            if session is None:
                return None
            role, expires = session
            if expires > time.monotonic():
                return role
            self.sessions.pop(token)
        return None

    def create_session(self, role, old_cookie):
        token = secrets.token_urlsafe(32)
        now = time.monotonic()
        with self.lock:
            self.sessions.pop(token_from_cookie(old_cookie), None)
            self.sessions = {key: session for key, session in self.sessions.items() if session[1] > now}
            if len(self.sessions) >= MAX_SESSIONS:
                self.sessions.pop(next(iter(self.sessions)))
            self.sessions[token] = role, now + SESSION_SECONDS
        return self.cookie(token)

    def end_session(self, cookie_header):
        with self.lock:
            self.sessions.pop(token_from_cookie(cookie_header), None)
        return self.cookie("")

    def cookie(self, token):
        max_age = SESSION_SECONDS if token else 0
        secure = "; Secure" if self.secure_cookie else ""
        return f"{COOKIE_NAME}={token}; Path=/; Max-Age={max_age}; HttpOnly; SameSite=Strict{secure}"
