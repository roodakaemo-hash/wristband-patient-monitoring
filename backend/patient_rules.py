"""Checks for a patient record before it is saved. Every value must be realistic, not only the right type.

Used by the PUT /api/patient endpoint and by the simulator's random demo patients (so the demo data
obeys the same rules). Errors are ValueError with a message the dashboard can show as it is.

Rules
- name: 2-80 characters, letters (any alphabet, e.g. Arabic) with single spaces, dots, apostrophes or
  hyphens between them. No digits or symbols. Required.
- national_id: the Bahrain CPR number, exactly 9 digits. Its first 4 digits are the birth year and month
  (YYMM), so they must match the birth date. Required. Two patients cannot share one (checked in app.py).
  It identifies the patient, so it is never sent to the AI.
- birth_date: a real calendar date "YYYY-MM-DD", not in the future, at most 120 years ago. Required.
  The age shown on the dashboard is calculated from it, so it can never be negative or out of date.
- sex: Male or Female. Required.
- room: 1-20 characters, letters and digits, groups joined by one space, "-" or "/" (e.g. 204-A, ICU 3).
  Required.
- status: one of the fixed list. Required.
- doctor: optional, same rule as a name ("Dr. " allowed).
- condition, allergies, medications, notes: optional free text with a length limit, no control
  characters, and at least two letters (so "...." or "123" is refused).
"""
import re
from datetime import date

FIELDS = ("name", "national_id", "birth_date", "sex", "room", "condition", "status", "allergies",
          "medications", "doctor", "notes")
REQUIRED = ("name", "national_id", "birth_date", "sex", "room", "status")
STATUS = ("Stable", "Under observation", "Serious", "Critical")
SEX = ("Male", "Female")
MAX_AGE = 120
MAX_LEN = {"name": 80, "national_id": 9, "doctor": 80, "room": 20, "condition": 300, "allergies": 300,
           "medications": 1000, "notes": 2000}
LABEL = {"name": "Name", "national_id": "National ID (CPR)", "birth_date": "Birth date", "sex": "Sex", "room": "Room", "condition": "Condition",
         "status": "Status", "allergies": "Allergies", "medications": "Medications", "doctor": "Doctor",
         "notes": "General notes"}

L = r"[^\W\d_]"                                         # one letter in any alphabet
NAME_RE = re.compile(rf"{L}+(?:(?:[.'\-]| |\. ){L}+)*\.?")
ROOM_RE = re.compile(r"[A-Za-z0-9]+(?:[ /\-][A-Za-z0-9]+)*")
CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def age_from(birth: date, today: date = None) -> int:
    today = today or date.today()
    return today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))


def parse_birth_date(value, today: date = None) -> date:
    today = today or date.today()
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
        raise ValueError("Birth date must be a date (YYYY-MM-DD)")
    try:
        d = date.fromisoformat(value.strip())
    except ValueError:
        raise ValueError("Birth date is not a real calendar date")
    if d > today:
        raise ValueError("Birth date cannot be in the future")
    if age_from(d, today) > MAX_AGE:
        raise ValueError(f"Birth date gives an age over {MAX_AGE} years")
    return d


def _text(value, field):
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{LABEL[field]} must be text")
    if CTRL_RE.search(value):
        raise ValueError(f"{LABEL[field]} contains invalid characters")
    multiline = field in ("medications", "notes")
    value = value.strip() if multiline else re.sub(r"\s+", " ", value).strip()
    if len(value) > MAX_LEN.get(field, 300):
        raise ValueError(f"{LABEL[field]} is too long (max {MAX_LEN.get(field, 300)} characters)")
    return value or None


def check_person_name(value, field="name"):
    if not NAME_RE.fullmatch(value) or len(re.findall(L, value)) < 2:
        raise ValueError(f"{LABEL[field]} may contain only letters, spaces, dots, apostrophes and hyphens")
    return value


def check_national_id(value, birth: date):
    if not re.fullmatch(r"\d{9}", value):
        raise ValueError("National ID (CPR) must be exactly 9 digits")
    if value[:4] != birth.strftime("%y%m"):
        raise ValueError(f"National ID (CPR) must start with the birth year and month ({birth.strftime('%y%m')})")
    return value


def validate(body: dict, today: date = None) -> dict:
    """The cleaned record (all FIELDS), or ValueError naming the first problem."""
    if not isinstance(body, dict):
        raise ValueError("The record must be an object")
    unknown = set(body) - set(FIELDS) - {"updated", "age"}       # age is shown, never stored from input
    if unknown:
        raise ValueError(f"Unknown field: {sorted(unknown)[0][:40]}")
    out = {}
    for f in FIELDS:
        if f == "birth_date":
            continue
        out[f] = _text(body.get(f), f)
    for f in REQUIRED:
        if f != "birth_date" and not out[f]:
            raise ValueError(f"{LABEL[f]} is required")
    raw_bd = body.get("birth_date")
    if raw_bd in (None, ""):
        raise ValueError("Birth date is required")
    out["birth_date"] = parse_birth_date(raw_bd, today).isoformat()

    check_person_name(out["name"])
    check_national_id(out["national_id"], date.fromisoformat(out["birth_date"]))
    if out["doctor"]:
        check_person_name(out["doctor"], "doctor")
    if out["sex"] not in SEX:
        raise ValueError("Sex must be Male or Female")
    if out["status"] not in STATUS:
        raise ValueError("Status must be one of: " + ", ".join(STATUS))
    if not ROOM_RE.fullmatch(out["room"]):
        raise ValueError("Room may contain only letters and digits, joined by a space, - or / (e.g. 204-A)")
    for f in ("condition", "allergies", "medications", "notes"):
        if out[f] and len(re.findall(L, out[f])) < 2:
            raise ValueError(f"{LABEL[f]} must be written in words")
    return out
