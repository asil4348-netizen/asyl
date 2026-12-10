"""Map Excel rows to the school cabinet's records."""

from collections import defaultdict
import re
from uuid import uuid4

from xlsx_io import read_xlsx, write_xlsx

COLUMNS = {
    "teachers": (
        ("name", "Аты-жөні"), ("group", "Пән"), ("category", "Санаты"),
        ("assignments", "Сыныптар мен топтар"), ("classes", "Бұрын енгізілген сыныптар"),
        ("phone", "Телефон"), ("email", "Электрондық пошта"), ("gender", "Жынысы"),
    ),
    "students": (("name", "Аты-жөні"), ("group", "Сынып"), ("letter", "Литера"), ("gender", "Жынысы")),
}

GENDER_LABELS = {
    "teachers": {"female": "Әйел", "male": "Ер"},
    "students": {"female": "Қыз", "male": "Ұл"},
}
GENDER_INPUT = {
    "әйел": "female", "қыз": "female", "female": "female",
    "ер": "male", "ұл": "male", "male": "male", "": "",
}


def normalize(value):
    return " ".join(value.split()).lower()


def identity(section, record):
    group = record["group"] + (record.get("letter", "") if section == "students" else "")
    key = (normalize(record["name"]), normalize(group))
    if section == "teachers":
        key += tuple(normalize(record.get(field, "")) for field in ("category", "classes", "phone", "email"))
        key += (tuple(sorted(record.get("assignments", []))),)
    return key


def excel_bytes(section, records):
    columns = COLUMNS[section]
    rows = [[heading for _, heading in columns]]
    for record in records:
        values = {**record,
                  "assignments": ", ".join(record.get("assignments", [])),
                  "gender": GENDER_LABELS[section].get(record.get("gender", ""), "")}
        rows.append([values.get(key, "") for key, _ in columns])
    return write_xlsx(rows)


def import_records(section, content, existing, valid_record, assignment_pattern):
    columns = COLUMNS[section]
    headings = {normalize(heading): key for key, heading in columns}
    records = read_xlsx(content)
    if not records:
        raise ValueError("Excel файлы бос. Үлгіні жүктеп, деректерді толтырыңыз.")

    header_row, header = records[0]
    fields = [headings.get(normalize(value)) for value in header]
    if not {"name", "group"} <= set(fields) or len(set(fields)) != len(fields) or None in fields:
        raise ValueError(f"{header_row}-жол. Баған атауларын тексеріңіз немесе осы бөлімнің Excel үлгісін пайдаланыңыз.")

    known = defaultdict(list)
    for record in existing:
        known[identity(section, record)].append(record)
    occupied = {(normalize(record["group"]), assignment) for record in existing
                for assignment in record.get("assignments", [])}
    additions = {}
    updates = {}
    genders_in_file = {}
    duplicates = 0
    for row_number, cells in records[1:]:
        if not any(value.strip() for value in cells):
            continue
        if any(value.strip() for value in cells[len(fields):]):
            raise ValueError(f"{row_number}-жол. Тақырыбы жоқ бағанға дерек енгізілген.")
        entry = dict(zip(fields, (value.strip() for value in cells)))
        entry["id"] = uuid4().hex
        if not entry.get("name") or not entry.get("group"):
            raise ValueError(f"{row_number}-жол. Аты-жөні мен «{columns[1][1]}» бағандарын толтырыңыз.")
        if "letter" in entry:
            entry["letter"] = entry["letter"].upper()
        if "gender" in entry:
            gender = GENDER_INPUT.get(normalize(entry["gender"]))
            if gender is None:
                options = "» немесе «".join(GENDER_LABELS[section].values())
                raise ValueError(f"{row_number}-жол. «Жынысы» бағанына «{options}» деп жазыңыз.")
            entry["gender"] = gender
        if "assignments" in entry:
            assignments = entry["assignments"].strip()
            entry["assignments"] = [item.strip().upper() for item in re.split(r"[,;\n]+", assignments)] if assignments else []
            if any(not assignment_pattern.fullmatch(item) for item in entry["assignments"]):
                raise ValueError(f"{row_number}-жол. Сынып пен топты 5А:1 түрінде жазыңыз. Бірнешеуін үтірмен бөліңіз.")
        if not valid_record(entry, section):
            raise ValueError(f"{row_number}-жол. Мәтін өрісінің ұзындығын және литераны тексеріңіз. Литераға бір әріп енгізіледі.")

        key = identity(section, entry)
        gender = entry.get("gender", "")
        if gender:
            previous_gender = genders_in_file.setdefault(key, gender)
            if previous_gender != gender:
                raise ValueError(f"{row_number}-жол. Осы жазбаға Excel файлында екі түрлі жыныс көрсетілген.")

        if key in additions:
            if gender:
                additions[key]["gender"] = gender
            duplicates += 1
            continue
        matches = known.get(key)
        if matches:
            if gender and len(matches) > 1:
                raise ValueError(f"{row_number}-жол. Осы деректерге бірнеше жазба сәйкес келді. Жынысын қолданбада жеке өңдеңіз.")
            original = matches[0]
            current = updates.get(original["id"], original)
            if gender and gender != current.get("gender", ""):
                updates[original["id"]] = {**current, "gender": gender}
            else:
                duplicates += 1
            continue
        for assignment in entry.get("assignments", []):
            slot = (normalize(entry["group"]), assignment)
            if slot in occupied:
                raise ValueError(f"{row_number}-жол. Осы пән бойынша {assignment} тобы бұрын тағайындалған.")
            occupied.add(slot)
        additions[key] = entry
    if not additions and not updates and not duplicates:
        raise ValueError("Импорттайтын жазба табылмады. Баған атауларынан кейін деректерді енгізіңіз.")
    return list(additions.values()), list(updates.values()), duplicates
