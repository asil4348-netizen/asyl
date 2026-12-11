"""Store teacher accounts, sessions, and lesson plans in the cabinet database."""

import base64
import binascii
import hmac
import json
import re
import secrets
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import date, datetime, timezone
from hashlib import sha256
from http.cookies import CookieError, SimpleCookie
from pathlib import PureWindowsPath
from threading import BoundedSemaphore, Lock
from uuid import uuid4

from access_control import (
    ATTEMPT_LIMIT,
    ATTEMPT_SECONDS,
    MAX_TRACKED_CLIENTS,
    SESSION_SECONDS,
    credential_from_password,
    digest_password,
    password_bytes,
)
from kmg_review import (
    MAX_DOCUMENT_BYTES,
    ReviewFailed,
    ReviewUnavailable,
    ai_configured,
    check_structure,
    extract_document,
    review_plan,
)


INVITE_SECONDS = 7 * 24 * 60 * 60
TEACHER_COOKIE = "school_teacher_session"
USERNAME = re.compile(r"[a-zA-Z0-9._-]{3,50}")
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
CLASS_LABEL = re.compile(
    r"\s*(0?[0-9]|1[01])\s*[- ]?(?:сынып\s*)?"
    r"(?:[«\"']?([^\W\d_])[»\"']?(?:\s*-?\s*сынып)?(?:\s*:\s*[12])?)?\s*",
    re.IGNORECASE,
)
CLASS_SEPARATORS = re.compile(r"[,;\n]+")
SUBMISSION_PATH = re.compile(r"/api/kmg/(admin|teacher)/submissions/([a-f0-9]{32})/(file|decision|review)")
MAX_UPLOAD_JSON = ((MAX_DOCUMENT_BYTES + 2) // 3) * 4 + 4096
MEDIA_TYPES = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pdf": "application/pdf",
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS kmg_accounts (
    teacher_id TEXT PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    salt BLOB NOT NULL,
    digest BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS kmg_invites (
    teacher_id TEXT PRIMARY KEY,
    digest BLOB UNIQUE NOT NULL,
    expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS kmg_sessions (
    digest BLOB PRIMARY KEY,
    teacher_id TEXT NOT NULL REFERENCES kmg_accounts(teacher_id) ON DELETE CASCADE,
    expires_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS kmg_session_teacher ON kmg_sessions(teacher_id);
CREATE TABLE IF NOT EXISTS kmg_submissions (
    id TEXT PRIMARY KEY,
    teacher_id TEXT NOT NULL,
    teacher_name TEXT NOT NULL,
    subject TEXT NOT NULL,
    class_name TEXT NOT NULL,
    topic TEXT NOT NULL,
    lesson_date TEXT NOT NULL,
    filename TEXT NOT NULL,
    content BLOB NOT NULL,
    status TEXT NOT NULL DEFAULT 'submitted' CHECK (status IN ('submitted', 'approved', 'changes_requested')),
    comment TEXT NOT NULL DEFAULT '',
    submitted_at TEXT NOT NULL,
    structure TEXT NOT NULL,
    ai_status TEXT NOT NULL CHECK (ai_status IN ('pending', 'unavailable', 'completed', 'failed')),
    ai_review TEXT
);
CREATE INDEX IF NOT EXISTS kmg_submitted_at ON kmg_submissions(submitted_at DESC, id);
CREATE INDEX IF NOT EXISTS kmg_teacher_submitted ON kmg_submissions(teacher_id, submitted_at DESC, id);
"""
SUMMARY_COLUMNS = (
    "id", "teacher_id", "teacher_name", "subject", "class_name", "topic", "lesson_date",
    "filename", "status", "comment", "submitted_at", "structure", "ai_status", "ai_review",
)
SUMMARY_QUERY = ", ".join(SUMMARY_COLUMNS)
API_FIELD_NAMES = (
    "id", "teacherId", "teacherName", "subject", "className", "topic", "lessonDate",
    "filename", "status", "comment", "submittedAt", "structure", "aiStatus", "aiReview",
)


class KmgError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def token_digest(token):
    if isinstance(token, str) and TOKEN.fullmatch(token):
        return sha256(token.encode("ascii")).digest()
    return None


def cookie_digest(header):
    cookie = SimpleCookie()
    try:
        cookie.load(header or "")
    except CookieError:
        return None
    value = cookie.get(TEACHER_COOKIE)
    return token_digest(value.value) if value else None


def iso_timestamp(epoch=None):
    if epoch is None:
        return datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="seconds")


def assigned_classes(record):
    candidates = record.get("assignments", []) + CLASS_SEPARATORS.split(record.get("classes", ""))
    classes = set()
    for value in candidates:
        match = CLASS_LABEL.fullmatch(value)
        if match:
            classes.add((int(match[1]), (match[2] or "").upper()))
    grades_with_letters = {grade for grade, letter in classes if letter}
    return [f"{grade}{letter}" for grade, letter in sorted(classes) if letter or grade not in grades_with_letters]


def teacher_info(record):
    return {"id": record["id"], "name": record["name"], "subject": record["group"],
            "classes": assigned_classes(record)}


def summarize(row):
    result = {key: row[column] for key, column in zip(API_FIELD_NAMES, SUMMARY_COLUMNS)}
    result["structure"] = json.loads(result["structure"])
    result["aiReview"] = json.loads(result["aiReview"]) if result["aiReview"] is not None else None
    return result


def text_value(body, key, limit):
    value = body.get(key)
    if not isinstance(value, str) or len(value) > limit or not value.strip():
        raise ValueError
    return value.strip()


class KmgService:
    def __init__(self, database, secure_cookie):
        self.database = database
        self.secure_cookie = secure_cookie
        self.lock = Lock()
        self.reviews = set()
        self.failed_logins = {}
        self.password_slots = BoundedSemaphore(4)
        self.review_slots = BoundedSemaphore(2)
        self.dummy_salt = secrets.token_bytes(32)
        with self.connect() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def connect(self, writing=False):
        with closing(sqlite3.connect(self.database)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            if writing:
                db.execute("BEGIN IMMEDIATE")
            yield db

    def cookie(self, token=""):
        secure = "; Secure" if self.secure_cookie else ""
        max_age = SESSION_SECONDS if token else 0
        return f"{TEACHER_COOKIE}={token}; Path=/api/kmg/teacher; Max-Age={max_age}; HttpOnly; SameSite=Strict{secure}"

    @staticmethod
    def read_json(handler, limit=4096):
        try:
            body = handler.read_json(limit)
            if isinstance(body, dict):
                return body
        except (ValueError, TypeError):
            pass
        raise KmgError(400, "Сұраудың деректері жарамсыз.")

    @staticmethod
    def teacher(handler, teacher_id):
        _, state = handler.read_state()
        return next((record for record in state["teachers"] if record["id"] == teacher_id), None)

    def current_teacher(self, handler):
        digest = cookie_digest(handler.headers.get("Cookie"))
        if not digest:
            return None
        with self.connect() as db:
            session = db.execute(
                "SELECT teacher_id FROM kmg_sessions WHERE digest = ? AND expires_at > ?",
                (digest, int(time.time())),
            ).fetchone()
        return self.teacher(handler, session["teacher_id"]) if session else None

    def new_session(self, db, handler, teacher_id):
        token = secrets.token_urlsafe(32)
        now = int(time.time())
        db.execute("DELETE FROM kmg_sessions WHERE expires_at <= ?", (now,))
        previous = cookie_digest(handler.headers.get("Cookie"))
        db.execute("DELETE FROM kmg_sessions WHERE digest = ?", (previous,))
        db.execute(
            "DELETE FROM kmg_sessions WHERE digest IN (SELECT digest FROM kmg_sessions "
            "WHERE teacher_id = ? ORDER BY expires_at DESC, rowid DESC LIMIT -1 OFFSET 15)",
            (teacher_id,),
        )
        db.execute("INSERT INTO kmg_sessions VALUES (?, ?, ?)", (token_digest(token), teacher_id, now + SESSION_SECONDS))
        return self.cookie(token)

    def create_invite(self, handler):
        body = self.read_json(handler)
        teacher_id = body.get("teacherId")
        if not isinstance(teacher_id, str) or not self.teacher(handler, teacher_id):
            raise KmgError(404, "Мұғалім тізімнен табылмады.")
        token = secrets.token_urlsafe(32)
        deadline = int(time.time()) + INVITE_SECONDS
        with self.connect(writing=True) as db:
            db.execute("DELETE FROM kmg_invites WHERE expires_at <= ?", (int(time.time()),))
            db.execute(
                "INSERT INTO kmg_invites VALUES (?, ?, ?) ON CONFLICT(teacher_id) DO UPDATE "
                "SET digest = excluded.digest, expires_at = excluded.expires_at",
                (teacher_id, token_digest(token), deadline),
            )
        handler.send_json(200, {"token": token, "expiresAt": iso_timestamp(deadline)})

    def register(self, handler):
        body = self.read_json(handler)
        invite = token_digest(body.get("token"))
        username = body.get("username")
        if not isinstance(username, str) or not USERNAME.fullmatch(username):
            raise KmgError(400, "Логинге 3–50 латын әрпін, санды, нүктені, сызықшаны немесе астыңғы сызықты қолданыңыз.")
        username = username.lower()

        with self.connect() as db:
            entry = db.execute(
                "SELECT teacher_id FROM kmg_invites WHERE digest = ? AND expires_at > ?",
                (invite, int(time.time())),
            ).fetchone()
        if not entry or not (teacher := self.teacher(handler, entry["teacher_id"])):
            raise KmgError(401, "Тіркелу сілтемесі жарамсыз немесе мерзімі өткен.")
        if not self.password_slots.acquire(blocking=False):
            raise KmgError(429, "Бір сәт күтіп, қайта көріңіз.")
        try:
            try:
                credential = credential_from_password(body.get("password"))
            except ValueError as failure:
                raise KmgError(400, str(failure)) from failure
        finally:
            self.password_slots.release()

        try:
            with self.connect(writing=True) as db:
                consumed = db.execute(
                    "DELETE FROM kmg_invites WHERE teacher_id = ? AND digest = ? AND expires_at > ?",
                    (teacher["id"], invite, int(time.time())),
                )
                if consumed.rowcount != 1:
                    raise KmgError(401, "Тіркелу сілтемесі жарамсыз немесе мерзімі өткен.")
                db.execute(
                    "INSERT INTO kmg_accounts VALUES (?, ?, ?, ?) ON CONFLICT(teacher_id) DO UPDATE SET "
                    "username = excluded.username, salt = excluded.salt, digest = excluded.digest",
                    (teacher["id"], username, credential.salt, credential.digest),
                )
                db.execute("DELETE FROM kmg_sessions WHERE teacher_id = ?", (teacher["id"],))
                cookie = self.new_session(db, handler, teacher["id"])
        except sqlite3.IntegrityError as failure:
            raise KmgError(409, "Бұл логин қолданылып тұр. Басқа логин таңдаңыз.") from failure
        handler.send_json(200, {"teacher": teacher_info(teacher)}, cookie=cookie)

    def login(self, handler):
        body = self.read_json(handler)
        username = body.get("username")
        if not isinstance(username, str) or not USERNAME.fullmatch(username):
            raise KmgError(401, "Логин немесе құпиясөз қате.")
        username = username.lower()
        key = handler.client_address[0], username
        now = time.monotonic()
        with self.lock:
            deadline, count = self.failed_logins.get(key, (0, 0))
            if deadline > now and count >= ATTEMPT_LIMIT:
                raise KmgError(429, "Кіру әрекеті тым көп. Бірнеше минуттан кейін қайталаңыз.")
        if not self.password_slots.acquire(blocking=False):
            raise KmgError(429, "Бір сәт күтіп, қайта көріңіз.")
        try:
            with self.connect() as db:
                account = db.execute("SELECT * FROM kmg_accounts WHERE username = ?", (username,)).fetchone()
            try:
                password = password_bytes(body.get("password"))
                digest = digest_password(password, account["salt"] if account else self.dummy_salt)
                valid = account is not None and hmac.compare_digest(digest, account["digest"])
            except ValueError:
                valid = False
        finally:
            self.password_slots.release()

        teacher = self.teacher(handler, account["teacher_id"]) if valid else None
        with self.lock:
            if teacher is not None:
                self.failed_logins.pop(key, None)
            else:
                if len(self.failed_logins) >= MAX_TRACKED_CLIENTS:
                    self.failed_logins = {client: attempt for client, attempt in self.failed_logins.items() if attempt[0] > now}
                    if len(self.failed_logins) >= MAX_TRACKED_CLIENTS:
                        self.failed_logins.pop(next(iter(self.failed_logins)))
                deadline, count = self.failed_logins.get(key, (0, 0))
                if deadline <= now:
                    deadline, count = now + ATTEMPT_SECONDS, 0
                self.failed_logins[key] = deadline, count + 1
        if not teacher:
            raise KmgError(401, "Логин немесе құпиясөз қате.")

        with self.connect(writing=True) as db:
            unchanged = db.execute(
                "SELECT 1 FROM kmg_accounts WHERE teacher_id = ? AND username = ? AND digest = ?",
                (teacher["id"], username, account["digest"]),
            ).fetchone()
            if not unchanged:
                raise KmgError(401, "Логин немесе құпиясөз қате.")
            cookie = self.new_session(db, handler, teacher["id"])
        handler.send_json(200, {"teacher": teacher_info(teacher)}, cookie=cookie)

    def logout(self, handler):
        digest = cookie_digest(handler.headers.get("Cookie"))
        if digest:
            with self.connect(writing=True) as db:
                db.execute("DELETE FROM kmg_sessions WHERE digest = ?", (digest,))
        handler.send_json(200, {"teacher": None}, cookie=self.cookie())

    def list_submissions(self, handler, teacher):
        where = " WHERE teacher_id = ?" if teacher else ""
        parameters = (teacher["id"],) if teacher else ()
        with self.connect() as db:
            rows = db.execute(
                "SELECT " + SUMMARY_QUERY + " FROM kmg_submissions" + where + " ORDER BY submitted_at DESC, id",
                parameters,
            ).fetchall()
        handler.send_json(200, {"submissions": [summarize(row) for row in rows]})

    def get_submission(self, submission_id, teacher=None, with_content=False):
        fields = SUMMARY_QUERY + (", content" if with_content else "")
        with self.connect() as db:
            row = db.execute("SELECT " + fields + " FROM kmg_submissions WHERE id = ?", (submission_id,)).fetchone()
        if not row or teacher is not None and row["teacher_id"] != teacher["id"]:
            raise KmgError(404, "ҚМЖ табылмады.")
        return row

    def submit(self, handler, teacher):
        body = self.read_json(handler, MAX_UPLOAD_JSON)
        try:
            class_name = text_value(body, "className", 16)
            topic = text_value(body, "topic", 200)
            filename = PureWindowsPath(text_value(body, "filename", 255)).name
            lesson_date = text_value(body, "lessonDate", 10)
            if date.fromisoformat(lesson_date).isoformat() != lesson_date:
                raise ValueError
            content = base64.b64decode(text_value(body, "contentBase64", MAX_UPLOAD_JSON), validate=True)
        except (ValueError, TypeError, binascii.Error) as failure:
            raise KmgError(400, "Сыныпты, сабақ күнін, тақырыпты және ҚМЖ файлын тексеріңіз.") from failure
        if class_name not in assigned_classes(teacher):
            raise KmgError(403, "ҚМЖ-ны өзіңізге бекітілген сыныпқа ғана жүктей аласыз.")
        if PureWindowsPath(filename).suffix.lower() not in MEDIA_TYPES or not 0 < len(content) <= MAX_DOCUMENT_BYTES:
            raise KmgError(400, "Көлемі 5 МБ-тан аспайтын DOCX немесе PDF файлын таңдаңыз.")
        try:
            structure = check_structure(extract_document(filename, content))
        except ValueError as failure:
            raise KmgError(400, str(failure)) from failure
        submission_id = uuid4().hex
        with self.connect(writing=True) as db:
            db.execute(
                """INSERT INTO kmg_submissions (id, teacher_id, teacher_name, subject, class_name,
                    topic, lesson_date, filename, content, submitted_at, structure, ai_status)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (submission_id, teacher["id"], teacher["name"], teacher["group"], class_name, topic,
                 lesson_date, filename, content, iso_timestamp(), json.dumps(structure, ensure_ascii=False),
                 "pending" if ai_configured() else "unavailable"),
            )
        self.send_submission(handler, submission_id)

    def send_submission(self, handler, submission_id):
        handler.send_json(200, {"submission": summarize(self.get_submission(submission_id))})

    def send_file(self, handler, submission_id, teacher):
        row = self.get_submission(submission_id, teacher, with_content=True)
        suffix = PureWindowsPath(row["filename"]).suffix.lower()
        handler.send_bytes(200, row["content"], MEDIA_TYPES[suffix], filename=f"qmj-{submission_id[:8]}{suffix}")

    def decide(self, handler, submission_id):
        body = self.read_json(handler)
        decision = body.get("decision")
        comment = body.get("comment", "")
        if (decision not in ("approved", "changes_requested") or not isinstance(comment, str)
                or len(comment) > 500 or decision == "changes_requested" and not comment.strip()):
            raise KmgError(400, "Қайтару себебін жазыңыз. Пікір 500 таңбадан аспасын.")
        self.get_submission(submission_id)
        with self.connect(writing=True) as db:
            updated = db.execute(
                "UPDATE kmg_submissions SET status = ?, comment = ? WHERE id = ? AND status = 'submitted'",
                (decision, comment.strip(), submission_id),
            )
            if updated.rowcount != 1:
                raise KmgError(409, "Бұл ҚМЖ бойынша шешім қабылданған. Бетті жаңартыңыз.")
        self.send_submission(handler, submission_id)

    def review(self, handler, submission_id, teacher):
        row = self.get_submission(submission_id, teacher, with_content=True)
        if row["ai_status"] == "completed":
            handler.send_json(200, {"submission": summarize(row)})
            return
        with self.lock:
            if submission_id in self.reviews or not self.review_slots.acquire(blocking=False):
                raise KmgError(409, "Тексеру жүріп жатыр. Біраздан кейін қайта көріңіз.")
            self.reviews.add(submission_id)
        try:
            # Another request may have completed between the initial row read and acquisition.
            row = self.get_submission(submission_id, teacher, with_content=True)
            if row["ai_status"] == "completed":
                handler.send_json(200, {"submission": summarize(row)})
                return
            status, result = "completed", None
            try:
                if not ai_configured():
                    raise ReviewUnavailable
                document = extract_document(row["filename"], row["content"])
                result = review_plan(document, row["subject"], row["class_name"], row["topic"])
            except ReviewUnavailable:
                status = "unavailable"
            except (ReviewFailed, ValueError):
                status = "failed"
            with self.connect(writing=True) as db:
                db.execute("UPDATE kmg_submissions SET ai_status = ?, ai_review = ? WHERE id = ?",
                           (status, json.dumps(result, ensure_ascii=False) if result is not None else None, submission_id))
        finally:
            with self.lock:
                self.reviews.remove(submission_id)
                self.review_slots.release()
        self.send_submission(handler, submission_id)

    def require_teacher(self, handler):
        teacher = self.current_teacher(handler)
        if teacher is None:
            raise KmgError(401, "Мұғалім кабинетіне кіріңіз.")
        return teacher

    def handle(self, handler, method, path):
        try:
            self.dispatch(handler, method, path)
        except KmgError as failure:
            handler.send_json(failure.status, {"error": str(failure)})
        except sqlite3.Error:
            handler.send_json(503, {"error": "ҚМЖ деректер базасына қосылу мүмкін болмады. Қайта көріңіз."})

    def dispatch(self, handler, method, path):
        admin_route = path.startswith("/api/kmg/admin/")
        if admin_route and not handler.require_role(admin=True):
            return
        if path == "/api/kmg/admin/invite" and method == "POST":
            self.create_invite(handler)
            return
        if path == "/api/kmg/admin/submissions" and method == "GET":
            self.list_submissions(handler, None)
            return

        if path == "/api/kmg/teacher/register" and method == "POST":
            self.register(handler)
            return
        if path == "/api/kmg/teacher/session":
            if method == "GET":
                teacher = self.current_teacher(handler)
                handler.send_json(200, {"teacher": teacher_info(teacher) if teacher else None})
                return
            if method == "POST":
                self.login(handler)
                return
            if method == "DELETE":
                self.logout(handler)
                return
        if path == "/api/kmg/teacher/submissions" and method in ("GET", "POST"):
            teacher = self.require_teacher(handler)
            if method == "GET":
                self.list_submissions(handler, teacher)
            else:
                self.submit(handler, teacher)
            return

        item = SUBMISSION_PATH.fullmatch(path)
        if item:
            _, submission_id, action = item.groups()
            if action == "decision" and method == "POST" and admin_route:
                self.decide(handler, submission_id)
                return
            if (action, method) in (("file", "GET"), ("review", "POST")):
                teacher = None if admin_route else self.require_teacher(handler)
                if action == "file":
                    self.send_file(handler, submission_id, teacher)
                else:
                    self.review(handler, submission_id, teacher)
                return
        raise KmgError(404, "ҚМЖ бөлімі табылмады.")
