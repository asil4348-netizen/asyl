import csv
import io
from teacher_auth import TeacherAuth
"""Serve the school cabinet locally and persist its records in SQLite."""

import argparse
import getpass
import json
import re
import sqlite3
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unicodedata import category as unicode_category
from urllib.parse import urlsplit

from access_control import AccessControl, read_credentials, setup_access
from excel_records import COLUMNS, excel_bytes, import_records
from kmg_service import KmgService
from viewer_access import ViewerAccess

ROOT = Path(__file__).resolve().parent
ASSETS = {
    "/schedule_v3.js": ("schedule_v3.js", "application/javascript"),
    "/schedule_data.json": ("schedule_data.json", "application/json"),"/": ("index.html", "text/html"), "/index.html": ("index.html", "text/html"),
          "/app.js": ("app.js", "text/javascript"), "/kmg.js": ("kmg.js", "text/javascript"),
          "/style.css": ("style.css", "text/css")}
EMPTY = {"school": {}, "teachers": [], "students": []}
FIELDS = {
    "school": {"name", "address", "director", "phone", "email"},
    "teachers": {"id", "name", "group", "category", "classes", "assignments", "phone", "email", "gender", "iin"},
    "students": {"id", "name", "group", "letter", "gender", "shift"},
}
ASSIGNMENT = re.compile(r"(?:[0-9]|1[01])[АӘБВГҒДЕЁЖЗИІЙКҚЛМНҢОӨПРСТУҰҮФХҺЦЧШЩЪЫЬЭЮЯ]:(?:[12]|Толық сынып|ТОЛЫҚ СЫНЫП)")
EXCEL_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
# Match browser whitespace in studentClass(), including a possible Excel BOM.
CLASS_WHITESPACE = re.compile(r"[\u0009-\u000d\u0020\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff]+")
CLASS_PREFIX = re.compile(r"^(0?[0-9]|1[01])(?![0-9])(.*)$")


def valid_record(record, section):
    if not isinstance(record, dict):
        return False
    if record.get("gender", "") not in ("", "female", "male"):
        return False
    letter = record.get("letter", "")
    if section == "students" and (not isinstance(letter, str) or letter and (len(letter) != 1 or not letter.isalpha())):
        return False
    assignments = record.get("assignments", [])
    if section == "teachers" and (
        not isinstance(assignments, list)
        or not all(isinstance(item, str) and ASSIGNMENT.fullmatch(item) for item in assignments)
    ):
        return False
    required = {"name"} if section == "school" else {"id", "name", "group"}
    return (required <= record.keys() <= FIELDS[section]
            and all(isinstance(value, str) and len(value) <= 160
                    for key, value in record.items() if key != "assignments")
            and all(record[key].strip() for key in required))


def valid_state(state):
    if not isinstance(state, dict) or state.keys() != FIELDS.keys():
        return False
    if state["school"] != {} and not valid_record(state["school"], "school"):
        return False
    for section in ("teachers", "students"):
        records = state[section]
        if not isinstance(records, list) or not all(valid_record(item, section) for item in records):
            return False
        if len({item["id"] for item in records}) != len(records):
            return False
    used = set()
    for teacher in state["teachers"]:
        subject = " ".join(teacher["group"].split()).lower()
        for assignment in teacher.get("assignments", []):
            key = (subject, assignment)
            if key in used:
                return False
            used.add(key)
    return True


def normalized_class_text(value):
    return CLASS_WHITESPACE.sub(" ", value).strip(" ").lower()


def student_class(record):
    """Return the same grade and class distinction used by the admin overview."""
    match = CLASS_PREFIX.fullmatch(normalized_class_text(record["group"]))
    if not match:
        return None
    suffix = "".join(character for character in match[2]
                     if character not in " \"'«»“”‘’" and unicode_category(character) != "Pd")
    embedded = suffix.removeprefix("сынып") if suffix.startswith("сынып") else suffix.removesuffix("сынып")
    if embedded and (len(embedded) != 1 or not embedded.isalpha()):
        return None
    letter = normalized_class_text(record.get("letter") or "")
    if embedded and letter and embedded != letter:
        return None
    return int(match[1]), letter or embedded



def student_shift(record):
    raw = str((record or {}).get("shift") or "").strip()
    if raw in ("1", "2"):
        return int(raw)
    grp = str((record or {}).get("group") or "").strip().upper()
    letter = str((record or {}).get("letter") or "").strip().upper()
    parsed = student_class(record)
    grade = parsed[0] if parsed else None
    if grade == 0:
        if "Б" in grp or letter == "Б":
            return 2
        if "А" in grp or "Ә" in grp or letter in ("А", "Ә"):
            return 1
        return 1
    if grade in (2, 3, 5, 6, 7):
        return 2
    if grade in (1, 4, 8, 9, 10, 11):
        return 1
    return 0



def _shift_stage_rows(students, shift_num):
    import re
    stages = [
        ("МАД (0-сынып)", set(), 0),
        ("1–4-сыныптар", set(), 0),
        ("5–9-сыныптар", set(), 0),
        ("10–11-сыныптар", set(), 0),
    ]
    for s in students:
        if student_shift(s) != shift_num:
            continue
        grp = str(s.get("group") or "").strip().lower()
        ltr = str(s.get("letter") or "").strip().lower()
        m = re.search(r"(\d+)", grp)
        g = int(m.group(1)) if m else (-1 if ("мад" in grp or "мд" in grp) else None)
        if g == 0 or g == -1:
            idx = 0
        elif g is not None and 1 <= g <= 4:
            idx = 1
        elif g is not None and 5 <= g <= 9:
            idx = 2
        elif g is not None and 10 <= g <= 11:
            idx = 3
        else:
            continue
        label = (f"{g}{ltr}" if (g is not None and g >= 0 and ltr) else (grp + ltr)).strip()
        if label:
            stages[idx][1].add(label)
        stages[idx] = (stages[idx][0], stages[idx][1], stages[idx][2] + 1)
    return [
        {"stage": name, "classCount": len(classes), "studentCount": count}
        for name, classes, count in stages
    ]
def shift_class_labels(pupils, target_shift):
    import re
    labels = set()
    for s in pupils:
        if student_shift(s) != target_shift:
            continue
        parsed = student_class(s)
        if parsed:
            grade, letter = parsed
            letter = str(letter or "").strip()
            lbl = f"{grade}{letter}" if letter else str(grade)
            labels.add(lbl.strip())
    def _key(lbl):
        m = re.match(r"^(\d+)\s*([А-ЯӘІҢҒҮҰҚӨҺA-Z]?)$", lbl.upper())
        if not m:
            return (999, lbl)
        return (int(m.group(1)), m.group(2))
    return sorted(labels, key=_key)

def public_summary(data):
    """Expose only totals for the publicly accessible presentation."""
    pupils = data["students"]
    sections = [set() for _ in range(12)]
    counts = [0] * 12
    for student in pupils:
        parsed = student_class(student)
        if parsed is not None:
            grade, letter = parsed
            sections[grade].add(letter)
            counts[grade] += 1
    grades = [{"grade": grade, "classCount": len(sections[grade]), "studentCount": counts[grade]}
              for grade in range(12)]
    return {
        "teacherCount": len(data["teachers"]),
        "studentCount": len(pupils),
        "classCount": sum(grade["classCount"] for grade in grades),
        "grades": grades,
        "unclassifiedStudentCount": len(pupils) - sum(counts),
        "shift1Count": sum(1 for s in pupils if student_shift(s) == 1),
        "shift2Count": sum(1 for s in pupils if student_shift(s) == 2),
        "shift1Classes": shift_class_labels(pupils, 1),
        "shift2Classes": shift_class_labels(pupils, 2),
        "shift1Stages": _shift_stage_rows(pupils, 1),
        "shift2Stages": _shift_stage_rows(pupils, 2),
    }


class Handler(BaseHTTPRequestHandler):
    def log_request(self, code="-", size="-"):
        if self.server.viewer_access is not None and getattr(self, "path", "").startswith(("/view", "/api/viewer")):
            self.log_message("Viewer request %s", code)
            return
        super().log_request(code, size)

    def send_bytes(self, status, content, content_type, filename=None, cookie=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        if filename:
            _raw_name = str(filename or "download")
            _ascii_name = _raw_name.encode("ascii", "ignore").decode("ascii").strip() or "file"
            _ascii_name = _ascii_name.replace("\"", "_")
            from urllib.parse import quote
            _utf8_name = quote(_raw_name, safe="")
            _raw_name = str(filename or "download")
            _ascii_name = _raw_name.encode("ascii", "ignore").decode("ascii").strip() or "file"
            _ascii_name = _ascii_name.replace("\"", "_")
            from urllib.parse import quote
            _utf8_name = quote(_raw_name, safe="")
            self.send_header("Content-Disposition", f"attachment; filename=\"{_ascii_name}\"; filename*=UTF-8''{_utf8_name}")
        if cookie is not None:
            self.send_header("Set-Cookie", cookie)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.end_headers()
        self.wfile.write(content)

    def send_json(self, status, data, cookie=None):
        self.send_bytes(status, json.dumps(data, ensure_ascii=False).encode(),
                        "application/json; charset=utf-8", cookie=cookie)

    def read_json(self, limit):
        length = int(self.headers.get("Content-Length", "0"))
        if self.headers.get_content_type() != "application/json" or not 0 < length <= limit:
            raise ValueError
        return json.loads(self.rfile.read(length))

    def read_state(self):
        with closing(sqlite3.connect(self.server.database)) as db:
            version, payload = db.execute("SELECT version, payload FROM records WHERE id = 1").fetchone()
        return version, json.loads(payload)

    def write_state(self, version, data):
        with closing(sqlite3.connect(self.server.database)) as db, db:
            cursor = db.execute(
                "UPDATE records SET version = version + 1, payload = ? WHERE id = 1 AND version = ?",
                (json.dumps(data, ensure_ascii=False), version),
            )
        return cursor.rowcount == 1

    def reject_cross_site(self):
        origin = self.headers.get("Origin")
        host = self.headers.get("Host", "").strip()
        forwarded_proto = (self.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip().lower()
        allowed_origins = set()
        if self.server.https_origin:
            allowed_origins.add(self.server.https_origin.rstrip("/"))
        if host:
            allowed_origins.add(f"http://{host}")
            allowed_origins.add(f"https://{host}")
            if forwarded_proto in ("http", "https"):
                allowed_origins.add(f"{forwarded_proto}://{host}")
        fetch_site = (self.headers.get("Sec-Fetch-Site") or "").lower()
        if fetch_site == "cross-site" or (origin is not None and origin.rstrip("/") not in allowed_origins):
            self.send_json(403, {"error": "Қосымшаны өз мекенжайынан ашыңыз."})
            return True
        return False

    def session_role(self, allow_demo_viewer=True):
        role = self.server.access.role(self.headers.get("Cookie"))
        if role is None and allow_demo_viewer and self.server.public_demo_data is not None:
            return "viewer"
        return role

    def require_role(self, admin=False):
        if self.reject_cross_site():
            return None
        role = self.session_role(allow_demo_viewer=not admin)
        if not role:
            self.send_json(401, {"error": "Жалғастыру үшін жүйеге кіріңіз."})
            return None
        if admin and role != "admin":
            self.send_json(403, {"error": "Бұл әрекетті тек әкімші орындай алады."})
            return None
        return role

    def login(self):
        if self.reject_cross_site():
            return
        try:
            credentials = self.read_json(4096)
            role = credentials["role"]
            password = credentials["password"]
        except (ValueError, KeyError, TypeError):
            self.send_json(400, {"error": "Рөл мен құпиясөзді енгізіңіз."})
            return
        if self.server.public_demo_data is not None and role != "admin":
            self.send_json(401, {"error": "Рөл немесе құпиясөз қате."})
            return
        allowed = self.server.access.authenticate(role, password, self.client_address[0])
        if allowed is None:
            self.send_json(429, {"error": "Кіру әрекеті тым көп. Бірнеше минуттан кейін қайталаңыз."})
            return
        if not allowed:
            self.send_json(401, {"error": "Рөл немесе құпиясөз қате."})
            return
        cookie = self.server.access.create_session(role, self.headers.get("Cookie"))
        self.send_json(200, {"role": role}, cookie=cookie)

    def start_viewer_session(self):
        if self.reject_cross_site():
            return
        try:
            token = self.read_json(1024)["token"]
        except (ValueError, KeyError, TypeError):
            self.send_json(400, {"error": "Шақыру сілтемесі қажет."})
            return
        cookie = self.server.viewer_access.exchange(token, self.headers.get("Cookie"))
        if cookie is None:
            self.send_json(401, {"error": "Шақыру сілтемесі жарамсыз немесе мерзімі өткен."})
            return
        self.send_json(200, {"role": "viewer"}, cookie=cookie)

    def do_GET(self):
        from urllib.parse import urlparse
        parsed = urlparse(self.path)
        if parsed.path == "/api/kmg/ktp-template":
            from urllib.parse import parse_qs
            qs = parse_qs(parsed.query)
            grade_raw = (qs.get("grade", ["8"])[0] or "8").strip()
            parallel = (qs.get("parallel", ["А"])[0] or "А").strip()
            subject_q = (qs.get("subject", ["Пән"])[0] or "Пән").strip()
            try:
                topic_count = max(1, min(140, int(qs.get("topics", ["34"])[0])))
            except ValueError:
                topic_count = 34
            class_label = f"{grade_raw}{parallel}"
            safe_cls = "".join(ch for ch in class_label if ch.isalnum() or ch in ("-", "_")) or "KTP"
            buf = io.StringIO()
            writer = csv.writer(buf, delimiter=";")
            writer.writerow(["№", "Сынып", "Пән", "Бөлім", "Сабақ тақырыбы", "Оқу мақсаттары", "Сағат саны", "Мерзімі"])
            for i in range(1, topic_count + 1):
                writer.writerow([i, class_label, subject_q, f"{grade_raw}-сынып бөлімі", f"{class_label} · {i}-сабақ тақырыбы", "", "1", ""])
            raw = buf.getvalue().encode("utf-8-sig")
            _tr = {
                "А": "A", "а": "a", "Ә": "Ae", "ә": "ae", "Б": "B", "б": "b",
                "В": "V", "в": "v", "Г": "G", "г": "g", "Ғ": "Gh", "ғ": "gh",
                "Д": "D", "д": "d", "Е": "E", "е": "e", "Ё": "Yo", "ё": "yo",
                "Ж": "Zh", "ж": "zh", "З": "Z", "з": "z", "И": "I", "и": "i",
                "Й": "Y", "й": "y", "К": "K", "к": "k", "Қ": "Q", "қ": "q",
                "Л": "L", "л": "l", "М": "M", "м": "m", "Н": "N", "н": "n",
                "Ң": "Ng", "ң": "ng", "О": "O", "о": "o", "Ө": "Oe", "ө": "oe",
                "П": "P", "п": "p", "Р": "R", "р": "r", "С": "S", "с": "s",
                "Т": "T", "т": "t", "У": "U", "у": "u", "Ұ": "U", "ұ": "u",
                "Ү": "Ue", "ү": "ue", "Ф": "F", "ф": "f", "Х": "Kh", "х": "kh",
                "Һ": "H", "һ": "h", "Ц": "Ts", "ц": "ts", "Ч": "Ch", "ч": "ch",
                "Ш": "Sh", "ш": "sh", "Щ": "Shch", "щ": "shch", "Ъ": "", "ъ": "",
                "Ы": "Y", "ы": "y", "І": "I", "і": "i", "Ь": "", "ь": "",
                "Э": "E", "э": "e", "Ю": "Yu", "ю": "yu", "Я": "Ya", "я": "ya",
            }
            _ascii_cls = "".join(_tr.get(ch, ch) for ch in safe_cls)
            _ascii_cls = "".join(ch if ch.isascii() and (ch.isalnum() or ch in ("-", "_")) else "_" for ch in _ascii_cls) or "KTP"
            fname = f"KTZh_{_ascii_cls}_{topic_count}_takyryp.csv"
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", f'attachment; filename="{fname}"')
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        path = urlsplit(self.path).path
        if self.handle_teacher_auth("GET", path):
            return
        if self.handle_kmg("GET", path):
            return
        if path in ("/teacher", "/teacher/"):
            path = "/"
        if self.server.public_demo_data is not None and path in ("/admin", "/admin/", "/view", "/view/"):
            path = "/"
        if path in ASSETS:
            name, mime = ASSETS[path]
            self.send_bytes(200, (ROOT / name).read_bytes(), mime + "; charset=utf-8")
            return
        if path == "/api/demo" and self.server.public_demo_data is not None:
            if not self.reject_cross_site():
                _, data = self.read_state()
                self.send_json(200, {"summary": public_summary(data)})
            return
        viewer_access = self.server.viewer_access
        if viewer_access is not None and path == "/api/viewer/invite":
            if self.require_role(admin=True):
                self.send_json(200, viewer_access.status())
            return
        if viewer_access is not None and path == "/api/viewer/records":
            if self.reject_cross_site():
                return
            if not viewer_access.has_session(self.headers.get("Cookie")):
                self.send_json(401, {"error": "Деректерді ашу үшін жарамды шақыру сілтемесі қажет."})
                return
            version, data = self.read_state()
            self.send_json(200, {"version": version, "data": data})
            return
        if path == "/api/schedule":
            p = ROOT / "schedule_data.json"
            raw = p.read_bytes() if p.exists() else json.dumps({"title": "Sabak kestesi 2026-27", "entries": []}, ensure_ascii=False).encode("utf-8")
            self.send_bytes(200, raw, "application/json; charset=utf-8")
            return
        if path == "/api/session":
            if not self.reject_cross_site():
                session = {"role": self.session_role()}
                if self.server.public_demo_data is not None:
                    session["publicDemo"] = True
                self.send_json(200, session)
            return
        route = path.split("/")
        if len(route) == 5 and route[1:3] == ["api", "excel"] and route[3] in COLUMNS and route[4] in ("export", "template"):
            if not self.require_role(admin=True):
                return
            section, action = route[3:]
            records = self.read_state()[1][section] if action == "export" else []
            try:
                content = excel_bytes(section, records)
            except ValueError as error:
                self.send_json(400, {"error": str(error)})
                return
            self.send_bytes(200, content, EXCEL_MIME, f"{section}-{action}.xlsx")
            return
        if path != "/api/records":
            self.send_error(404)
            return
        role = self.require_role()
        if not role:
            return
        if self.server.public_demo_data is not None and role != "admin":
            version, data = 0, self.server.public_demo_data
        else:
            version, data = self.read_state()
        self.send_json(200, {"version": version, "data": data})

    def do_POST(self):
        path = urlsplit(self.path).path
        if self.handle_teacher_auth("POST", path):
            return
        if self.handle_kmg("POST", path):
            return
        if path == "/api/session":
            self.login()
            return
        viewer_access = self.server.viewer_access
        if viewer_access is not None and path == "/api/viewer/invite":
            if self.require_role(admin=True):
                self.send_json(200, viewer_access.create_invite())
            return
        if viewer_access is not None and path == "/api/viewer/session":
            self.start_viewer_session()
            return
        route = path.split("/")
        if len(route) != 5 or route[1:3] != ["api", "excel"] or route[3] not in COLUMNS or route[4] != "import":
            self.send_error(404)
            return
        if not self.require_role(admin=True):
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if self.headers.get_content_type() != EXCEL_MIME or not 0 < length <= 8_000_000:
            self.send_json(400, {"error": "Көлемі 8 МБ-тан аспайтын .xlsx файлын таңдаңыз."})
            return
        section = route[3]
        content = self.rfile.read(length)
        version, data = self.read_state()
        try:
            additions, updates, duplicates = import_records(section, content, data[section], valid_record, ASSIGNMENT)
        except ValueError as error:
            self.send_json(400, {"error": str(error)})
            return
        if additions or updates:
            if updates:
                changes = {item["id"]: item for item in updates}
                data[section] = [changes.get(item["id"], item) for item in data[section]]
            data[section].extend(additions)
            if not self.write_state(version, data):
                self.send_json(409, {"error": "Деректер басқа бетте өзгертілді. Бетті жаңартып, файлды қайта жүктеңіз."})
                return
            version += 1
        self.send_json(200, {"version": version, "data": data, "imported": len(additions),
                             "updated": len(updates), "duplicates": duplicates})

    def do_PUT(self):
        if urlsplit(self.path).path != "/api/records":
            self.send_error(404)
            return
        if not self.require_role(admin=True):
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if self.headers.get_content_type() != "application/json" or not 0 < length <= 8_000_000:
                raise ValueError
            request = json.loads(self.rfile.read(length))
            version, data = request["version"], request["data"]
            if type(version) is not int or not 0 <= version < 2**63 - 1 or not valid_state(data):
                raise ValueError
        except (ValueError, KeyError, TypeError):
            self.send_json(400, {"error": "invalid-data"})
            return

        if not self.write_state(version, data):
            self.send_json(409, {"error": "version-conflict"})
            return
        self.send_json(200, {"version": version + 1})

    def do_DELETE(self):
        path = urlsplit(self.path).path
        if self.handle_teacher_auth("DELETE", path):
            return
        if self.handle_kmg("DELETE", path):
            return
        viewer_access = self.server.viewer_access
        if viewer_access is not None and path == "/api/viewer/invite":
            if self.require_role(admin=True):
                viewer_access.revoke()
                self.send_json(200, {"active": False})
            return
        if viewer_access is not None and path == "/api/viewer/session":
            if not self.reject_cross_site():
                cookie = viewer_access.end_session(self.headers.get("Cookie"))
                self.send_json(200, {"role": None}, cookie=cookie)
            return
        if path != "/api/session":
            self.send_error(404)
            return
        if self.reject_cross_site():
            return
        cookie = self.server.access.end_session(self.headers.get("Cookie"))
        self.send_json(200, {"role": None}, cookie=cookie)

    def handle_teacher_auth(self, method, path):
        if path == "/api/public/summary" and method == "GET":
            if not self.reject_cross_site():
                _, data = self.read_state()
                self.send_json(200, {"summary": public_summary(data)})
            return True
        if path == "/api/admin/teachers":
            if not self.require_role(admin=True): return True
            auth = TeacherAuth(self.server.database)
            if method == "GET": self.send_json(200, {"teachers": auth.list_teachers()}); return True
            if method == "POST":
                try:
                    body = self.read_json(4096)
                    auth.add_teacher(body.get("fullName", ""), body.get("iin", ""))
                except ValueError as e: self.send_json(400, {"error": str(e) or "Деректер қате."}); return True
                self.send_json(201, {"teachers": auth.list_teachers()}); return True
        if path.startswith("/api/admin/teachers/") and method == "DELETE":
            if not self.require_role(admin=True): return True
            try:
                auth = TeacherAuth(self.server.database)
                auth.delete_teacher(int(path.rsplit("/", 1)[-1]))
            except ValueError as e: self.send_json(400, {"error": str(e) or "Қате ID."}); return True
            self.send_json(200, {"teachers": auth.list_teachers()}); return True
        if path == "/api/teacher/register" and method == "POST":
            if self.reject_cross_site(): return True
            try:
                body = self.read_json(4096)
                _raw_st = self.read_state(); _st = _raw_st[1] if isinstance(_raw_st, (tuple, list)) and len(_raw_st) > 1 else (_raw_st if isinstance(_raw_st, dict) else {}); teacher = self.server.kmg.register_unified_teacher(body.get("iin", ""), body.get("username", ""), body.get("password", ""), _st.get("teachers", []))
            except ValueError as e: self.send_json(400, {"error": str(e) or "Тіркелу деректері қате."}); return True
            self.send_json(201, {"role": "viewer", "teacher": teacher}, cookie=self._bind_teacher_session(teacher)); return True
        if path == "/api/teacher/login" and method == "POST":
            if self.reject_cross_site(): return True
            try:
                body = self.read_json(4096)
                _raw_st = self.read_state(); _st = _raw_st[1] if isinstance(_raw_st, (tuple, list)) and len(_raw_st) > 1 else (_raw_st if isinstance(_raw_st, dict) else {}); teacher = self.server.kmg.authenticate_unified_teacher(body.get("username", ""), body.get("password", ""), _st.get("teachers", []))
            except ValueError: self.send_json(400, {"error": "Логин мен құпиясөзді енгізіңіз."}); return True
            if not teacher: self.send_json(401, {"error": "Логин немесе құпиясөз қате."}); return True
            self.send_json(200, {"role": "viewer", "teacher": teacher}, cookie=self._bind_teacher_session(teacher)); return True
        return False

    def _bind_teacher_session(self, teacher):
        cookie = self.server.access.create_session("viewer", self.headers.get("Cookie"))
        token = cookie.split(";", 1)[0].split("=", 1)[-1]
        if teacher and isinstance(teacher, dict):
            self.server.kmg.bind_main_session_v2(token, teacher.get("teacher_id") or teacher.get("id") or "")
        return cookie

    def handle_kmg(self, method, path):
        if not path.startswith("/api/kmg/"):
            return False
        if not self.reject_cross_site():
            self.server.kmg.handle(self, method, path)
        return True


def https_origin(value):
    try:
        origin = urlsplit(value)
        if (origin.scheme != "https" or not origin.hostname or origin.username is not None
                or origin.password is not None or origin.path not in ("", "/")
                or origin.query or origin.fragment or any(character.isspace() for character in value)):
            raise ValueError
        port = origin.port
    except ValueError as error:
        raise argparse.ArgumentTypeError("HTTPS мекенжайын енгізіңіз, мысалы https://school.example") from error
    host = origin.hostname
    if ":" in host:
        host = "[" + host + "]"
    return "https://" + host + (f":{port}" if port is not None and port != 443 else "")


def initialize_records(database, initial=EMPTY):
    with closing(sqlite3.connect(database)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS records (
            id INTEGER PRIMARY KEY CHECK (id = 1), version INTEGER NOT NULL, payload TEXT NOT NULL
        )""")
        db.execute("INSERT OR IGNORE INTO records VALUES (1, 0, ?)", (json.dumps(initial),))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--database", type=Path, default=ROOT / "school.sqlite3")
    parser.add_argument("--setup-access", action="store_true", help="Әкімші мен көрушінің құпиясөздерін орнату")
    parser.add_argument("--https-origin", type=https_origin, help="HTTPS проксиінің сыртқы мекенжайы")
    parser.add_argument("--public-demo", action="store_true", help="Көрушілерге тек үлгі деректерді көрсету")
    args = parser.parse_args()
    if args.setup_access:
        try:
            setup_access(args.database)
        except (EOFError, KeyboardInterrupt, getpass.GetPassWarning):
            parser.exit(1, "Құпиясөздер сақталған жоқ. Пәрменді терминалда қайта іске қосыңыз.\n")
        except (ValueError, sqlite3.Error) as error:
            parser.exit(1, str(error) + "\n")
        print("Құпиясөздер орнатылды. Қосымшаны қайта іске қосыңыз.")
        return
    if args.host not in ("127.0.0.1", "localhost") and not args.https_origin:
        parser.error("Басқа құрылғыларға ашу үшін HTTPS проксиін және --https-origin параметрін орнатыңыз.")
    try:
        credentials = read_credentials(args.database)
    except (ValueError, sqlite3.Error) as error:
        parser.exit(1, str(error) + "\n")
    if credentials is None:
        parser.exit(1, "Алдымен құпиясөз орнатыңыз. python server.py --setup-access\n")

    public_demo_data = None
    if args.public_demo:
        from demo_data import DEMO_DATA

        if not valid_state(DEMO_DATA):
            parser.error("Үлгі деректер қолданба пішіміне сәйкес келмейді.")
        public_demo_data = DEMO_DATA

    initialize_records(args.database, EMPTY if public_demo_data is None else public_demo_data)

    with ThreadingHTTPServer((args.host, args.port), Handler) as server:
        server.database = args.database
        server.https_origin = args.https_origin
        server.access = AccessControl(credentials, secure_cookie=bool(args.https_origin))
        server.public_demo_data = public_demo_data
        server.viewer_access = ViewerAccess() if args.public_demo else None
        server.kmg = KmgService(args.database, secure_cookie=bool(args.https_origin))
        print(f"Мектеп кабинеті: http://{args.host}:{server.server_port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
