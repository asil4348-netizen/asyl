"""Fictional records for the public school cabinet demo."""

_TEACHERS = (
    ("Информатика", "Педагог", "female", ("5А:1", "6А:1")),
    ("Информатика", "Педагог-модератор", "male", ("5А:2", "6А:2")),
    ("Қазақ тілі", "Педагог-сарапшы", "female", ("7А:1", "8А:1")),
    ("Математика", "Педагог-зерттеуші", "male", ("9А:1", "10А:1")),
    ("Ағылшын тілі", "Педагог-шебер", "female", ("10А:1", "11А:1")),
    ("Бастауыш сынып", "Педагог", "female", ("1А:1", "1Ә:1", "2А:1")),
)

_CLASS_SIZES = (
    (0, "А", 2),
    (1, "А", 3), (1, "Ә", 2),
    (2, "А", 3),
    (3, "А", 2),
    (4, "А", 2),
    (5, "А", 3), (5, "Ә", 2),
    (6, "А", 3),
    (7, "А", 2),
    (8, "А", 2),
    (9, "А", 3),
    (10, "А", 2),
    (11, "А", 2),
)

DEMO_DATA = {
    "school": {"name": "«Үлгі мектебі» демо нұсқасы"},
    "teachers": [
        {
            "id": f"demo-teacher-{index}",
            "name": f"Демо мұғалім {index:02d}",
            "group": subject,
            "category": category,
            "gender": gender,
            "assignments": list(assignments),
        }
        for index, (subject, category, gender, assignments) in enumerate(_TEACHERS, start=1)
    ],
    "students": [
        {
            "id": f"demo-student-{grade}-{letter}-{index}",
            "name": f"Демо оқушы {grade}{letter}-{index:02d}",
            "group": str(grade),
            "letter": letter,
            "gender": "female" if (grade + index) % 2 else "male",
        }
        for grade, letter, size in _CLASS_SIZES
        for index in range(1, size + 1)
    ],
}
