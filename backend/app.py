"""Wristband backend: stores data in SQLite, runs alert rules, serves the dashboard.

Several wristbands are supported. Each one has an id ("WB-01" is the real board), its own patient
record (name, room, condition ...), its own alert engine and its own readings, events, notes and AI
reviews. Demo wristbands ("SIM-..") come from simulator.py and run only while a user starts them.

Run:  python backend/app.py      then open http://127.0.0.1:8000
"""
import asyncio
import math
import os
import re
import sqlite3
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal, Optional

from fastapi import Body, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError

import ai
import auth
import discharge
import patient_rules
import security
import simulator
from alerts import OFFLINE_S, AlertEngine

ROOT = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get("WRISTBAND_DB", ROOT / "wristband.db"))   # tests use a temp file
DASHBOARD = ROOT.parent / "dashboard"
DEFAULT_DEVICE = "WB-01"                     # the real wristband; the gateway sends no device id
DEVICE_RE = re.compile(r"[A-Z0-9-]{2,16}")
# Hardware identity a gateway reports for a real wristband: its Bluetooth address ("BLE:FC:96:76:44:BB:C5") or,
# over USB, the board's serial number ("USB:..."). Both are fixed by the chip, so a board is always recognised.
HW_RE = re.compile(r"(BLE|USB):[A-Z0-9][A-Z0-9:._-]{3,39}")
MAX_REAL_DEVICES = 50        # automatic registration stops here (protects against a flood of fake identities)

PATIENT_FIELDS = patient_rules.FIELDS          # birth date instead of a typed age (age is calculated)
LEGACY_FIELDS = ("name", "age", "sex", "room", "condition", "status", "allergies", "medications", "doctor", "notes")

lock = threading.Lock()   # one lock for the DB and the engines (FastAPI runs handlers in threads)
db = sqlite3.connect(DB_PATH, check_same_thread=False)
db.executescript("""
CREATE TABLE IF NOT EXISTS vitals (
  ts REAL, seq INTEGER, hr INTEGER, spo2 INTEGER, temp_c REAL,
  battery_pct INTEGER, battery_mv INTEGER, ir INTEGER, activity_mg INTEGER,
  contact INTEGER, settling INTEGER, moving INTEGER, charging INTEGER);
CREATE INDEX IF NOT EXISTS vitals_ts ON vitals(ts);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, action TEXT, alert_key TEXT,
  level TEXT, message TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS patient (
  id INTEGER PRIMARY KEY CHECK (id = 1), name TEXT, age INTEGER, sex TEXT, room TEXT,
  condition TEXT, status TEXT, allergies TEXT, medications TEXT, doctor TEXT, notes TEXT,
  updated REAL);
CREATE TABLE IF NOT EXISTS patient_notes (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, author TEXT, text TEXT);
CREATE TABLE IF NOT EXISTS ai_reviews (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, hours REAL, model TEXT, text TEXT);
CREATE TABLE IF NOT EXISTS devices (
  id TEXT PRIMARY KEY, simulated INTEGER NOT NULL DEFAULT 0, name TEXT, national_id TEXT, age INTEGER, birth_date TEXT, sex TEXT,
  room TEXT, condition TEXT, status TEXT, allergies TEXT, medications TEXT, doctor TEXT, notes TEXT,
  updated REAL);
""")
# Upgrade a single-wristband database: older rows belong to the real wristband WB-01.
for _table in ("vitals", "events", "patient_notes", "ai_reviews"):
    if "device" not in [c[1] for c in db.execute(f"PRAGMA table_info({_table})")]:
        db.execute(f"ALTER TABLE {_table} ADD COLUMN device TEXT NOT NULL DEFAULT '{DEFAULT_DEVICE}'")
db.execute("CREATE INDEX IF NOT EXISTS vitals_dev_ts ON vitals(device, ts)")
for _col, _type in (("birth_date", "TEXT"), ("national_id", "TEXT"),   # older databases stored only an age
                    ("hw_id", "TEXT"), ("registered", "REAL")):          # hardware identity of a real wristband
    if _col not in [c[1] for c in db.execute("PRAGMA table_info(devices)")]:
        db.execute(f"ALTER TABLE devices ADD COLUMN {_col} {_type}")
db.execute("CREATE UNIQUE INDEX IF NOT EXISTS devices_hw ON devices(hw_id) WHERE hw_id IS NOT NULL")
if db.execute("SELECT COUNT(*) FROM devices WHERE id = ?", (DEFAULT_DEVICE,)).fetchone()[0] == 0:
    old = db.execute(f"SELECT {', '.join(LEGACY_FIELDS)}, updated FROM patient WHERE id = 1").fetchone()
    db.execute(f"INSERT INTO devices (id, simulated, {', '.join(LEGACY_FIELDS)}, updated) "
               f"VALUES (?, 0, {', '.join('?' * len(LEGACY_FIELDS))}, ?)",
               (DEFAULT_DEVICE, *(old or (None,) * (len(LEGACY_FIELDS) + 1))))
# Every reading, event, note and AI review is linked to the patient's National ID (CPR), so a patient's data never
# mixes with the next patient on the same wristband, and stays in the database after discharge.
if "admitted" not in [c[1] for c in db.execute("PRAGMA table_info(devices)")]:
    db.execute("ALTER TABLE devices ADD COLUMN admitted REAL")              # when the current patient was added
for _table in ("vitals", "events", "patient_notes", "ai_reviews"):
    if "national_id" not in [c[1] for c in db.execute(f"PRAGMA table_info({_table})")]:
        db.execute(f"ALTER TABLE {_table} ADD COLUMN national_id TEXT")
        # one-time upgrade: rows recorded so far belong to the wristband's current patient
        db.execute(f"UPDATE {_table} SET national_id = (SELECT d.national_id FROM devices d "
                   f"WHERE d.id = {_table}.device)")
db.execute("CREATE INDEX IF NOT EXISTS vitals_cpr_ts ON vitals(national_id, ts)")
db.executescript("""
CREATE TABLE IF NOT EXISTS discharges (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, device TEXT, national_id TEXT, name TEXT, admitted REAL,
  by_user TEXT, readings INTEGER, pdf TEXT, csv TEXT);
CREATE INDEX IF NOT EXISTS discharges_cpr ON discharges(national_id);
""")
db.commit()


def current_cpr(device):
    """National ID (CPR) of the patient on this wristband now, or None (no patient)."""
    row = db.execute("SELECT national_id FROM devices WHERE id = ?", (device,)).fetchone()
    return row[0] if row else None


def scope(device):
    """SQL condition + parameters for 'this patient's data': everything with the current patient's CPR (also from
    earlier stays and other wristbands), or, with no patient on the wristband, its rows that have no patient."""
    cpr = current_cpr(device)
    if cpr:
        return "national_id = ?", (cpr,)
    return "device = ? AND national_id IS NULL", (device,)


class DeviceRuntime:
    """Live state of one wristband: its alert engine, latest packet and last valid values."""

    def __init__(self, device):
        self.device = device
        self.engine = AlertEngine(self._log)
        self.latest: dict = {}
        # Last VALID value of each vital with its time ("last 77 bpm at 12:00:02") when the current
        # reading is not valid. Only for display: alerts and AI never use these.
        self.last_valid: dict = {}

    def _log(self, action, alert, now, note):
        db.execute("INSERT INTO events (ts, action, alert_key, level, message, note, device, national_id) "
                   "VALUES (?,?,?,?,?,?,?,?)", (now, action, alert.key, alert.level, alert.message, note, self.device,
                                                current_cpr(self.device)))
        db.commit()


runtimes: dict = {}
AUTH = auth.Auth(db, lock)


def rt(device) -> DeviceRuntime:
    if device not in runtimes:
        runtimes[device] = DeviceRuntime(device)
    return runtimes[device]


def device_exists(device) -> bool:
    return db.execute("SELECT 1 FROM devices WHERE id = ?", (device,)).fetchone() is not None


def check_device(device) -> str:
    """A known wristband id, or 404. Unknown ids are refused so nobody can invent devices."""
    if not isinstance(device, str) or not DEVICE_RE.fullmatch(device):
        raise HTTPException(404, "no such wristband")
    with lock:
        if not device_exists(device):
            raise HTTPException(404, "no such wristband")
    return device


async def ticker():
    while True:
        await asyncio.sleep(1)
        with lock:
            now = time.time()
            for r in list(runtimes.values()):
                if current_cpr(r.device):                # a free wristband (no patient) raises no alerts
                    r.engine.tick(now)


SIM = None   # set below, once process_packet exists


@asynccontextmanager
async def lifespan(_app):
    task = asyncio.create_task(ticker())
    yield
    task.cancel()
    SIM.stop()


# No /docs, /redoc or /openapi.json: they would list every endpoint to anyone who can reach the port.
app = FastAPI(title="Wristband backend", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
INGEST_TOKEN = security.load_token()


# API paths that work without a login: the gateway (uses the ingest token) and the login itself.
PUBLIC_API = {"/api/ingest", "/api/auth/login"}


@app.middleware("http")
async def protect(request, call_next):
    # 1. Host / origin / JSON / size / ingest-token checks and security headers (security.py).
    # 2. Every other /api/ path needs a valid login session; /api/admin/ needs the admin role.
    async def require_login(req):
        path = req.url.path
        if path.startswith("/api/") and path not in PUBLIC_API:
            user = AUTH.session_user(req.cookies.get(auth.COOKIE))
            if user is None:
                return JSONResponse({"detail": "Please log in"}, status_code=401)
            if path.startswith("/api/admin/") and user["role"] != "admin":
                return JSONResponse({"detail": "Admins only"}, status_code=403)
            req.state.user = user
        return await call_next(req)
    return await security.check_request(request, require_login, INGEST_TOKEN)


@app.exception_handler(auth.AuthError)
async def auth_error(_request, exc):
    return JSONResponse({"detail": exc.detail}, status_code=exc.status)


def _set_session(response: Response, token: str):
    # HttpOnly: page scripts cannot read it. SameSite=Strict: other sites cannot send it.
    response.set_cookie(auth.COOKIE, token, max_age=auth.SESSION_MAX_S, path="/", httponly=True,
                        samesite="strict")


# Closed system: there is no sign-up and no web setup page. The first admin is created on the
# laptop itself with `python tools/manage_users.py create-admin`.


@app.post("/api/auth/login")
def auth_login(response: Response, body: dict = Body(...)):
    token, user = AUTH.login(body.get("username"), body.get("password"))
    _set_session(response, token)
    return user


@app.post("/api/auth/logout")
def auth_logout(request: Request, response: Response):
    AUTH.logout(request.cookies.get(auth.COOKIE), request.state.user["username"])
    response.delete_cookie(auth.COOKIE, path="/")
    return {"ok": True}


@app.get("/api/auth/me")
def auth_me(request: Request):
    return request.state.user


# No "change my own password" on the website: a nurse's password is reset by an admin on the admin
# page, and an admin's password only on the host computer (python tools/manage_users.py reset-password).


# ---------- admin: user accounts and audit log ----------
@app.get("/api/admin/users")
def admin_users():
    return AUTH.list_users()


@app.post("/api/admin/users")
def admin_add_user(request: Request, body: dict = Body(...)):
    # The website creates nurse accounts only; admins are created on the host computer.
    if body.get("role", "nurse") != "nurse":
        raise HTTPException(403, auth.HOST_ONLY)
    return AUTH.create_user(body.get("username"), body.get("display_name"), body.get("password"),
                            "nurse", by=request.state.user["username"])


@app.put("/api/admin/users/{user_id}")
def admin_change_user(user_id: int, request: Request, body: dict = Body(...)):
    return AUTH.update_user(user_id, dict(body), request.state.user)


@app.get("/api/admin/audit")
def admin_audit(limit: int = 100):
    return AUTH.recent_audit(limit)


# ---------- validation of wristband packets (what gateway.py / the simulator send) ----------
# Ranges are the physical limits of the sensors and packet fields, so a corrupted or forged packet
# is refused instead of reaching the alert engine, the database or the dashboard.
class Vitals(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)
    kind: Literal["vitals"]
    seq: Optional[int] = Field(default=None, ge=0, le=65535)
    hr: Optional[int] = Field(default=None, ge=0, le=300)
    spo2: Optional[int] = Field(default=None, ge=0, le=100)
    temp_c: Optional[float] = Field(default=None, ge=-40, le=125, allow_inf_nan=False)
    battery_pct: Optional[int] = Field(default=None, ge=0, le=100)
    battery_mv: Optional[int] = Field(default=None, ge=0, le=10000)
    ir: Optional[int] = Field(default=None, ge=0, le=2**32 - 1)
    activity_mg: Optional[int] = Field(default=None, ge=0, le=65535)
    contact: bool = False
    hr_ok: bool = False
    spo2_ok: bool = False
    charging: bool = False
    moving: bool = False
    settling: bool = False
    temp_ok: bool = False
    sleep: bool = False


class Event(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)
    kind: Literal["event"]
    type: str = Field(pattern=r"^(fall|unknown_\d{1,3})$")
    seq: Optional[int] = Field(default=None, ge=0, le=65535)
    peak_g: float = Field(default=0.0, ge=0, le=100, allow_inf_nan=False)
    uptime_ms: Optional[int] = Field(default=None, ge=0, le=2**32 - 1)


def _validated(model, msg):
    try:
        return model.model_validate(msg).model_dump()
    except ValidationError as e:
        first = e.errors()[0]
        where = ".".join(str(p) for p in first.get("loc", ())) or "body"
        raise HTTPException(422, f"invalid packet: {where}: {first.get('msg', 'invalid value')}")


def _finite(x: float, lo: float, hi: float) -> float:
    return lo if not math.isfinite(x) else max(lo, min(x, hi))


def process_packet(device: str, msg: dict, now: float):
    """Store a validated packet and run the device's alert engine. Caller holds `lock`."""
    r = rt(device)
    cpr = current_cpr(device)
    if msg["kind"] == "vitals":
        # Sleep mode changes go into the event log so they can be seen afterwards.
        was_asleep = bool(r.latest.get("sleep")) if r.latest else None   # None = first packet
        asleep = bool(msg.get("sleep"))
        if was_asleep is not None and asleep != was_asleep:
            if asleep:
                text = "Wristband went to sleep (no skin contact or movement for 2 min)"
            else:
                text = f"Wristband woke up ({'skin contact' if msg.get('contact') else 'movement'})"
            db.execute("INSERT INTO events (ts, action, alert_key, level, message, note, device, national_id) "
                       "VALUES (?,?,?,?,?,?,?,?)", (now, "info", "sleep", "info", text, "", device, cpr))
        r.latest.clear()
        r.latest.update(msg, ts=now)
        for field in ("hr", "spo2", "temp_c"):
            if msg.get(field) is not None:
                r.last_valid[field] = {"value": msg[field], "ts": now}
        db.execute(
            "INSERT INTO vitals (ts, seq, hr, spo2, temp_c, battery_pct, battery_mv, ir, activity_mg, "
            "contact, settling, moving, charging, device, national_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (now, msg.get("seq"), msg.get("hr"), msg.get("spo2"), msg.get("temp_c"),
             msg.get("battery_pct"), msg.get("battery_mv"), msg.get("ir"), msg.get("activity_mg"),
             int(bool(msg.get("contact"))), int(bool(msg.get("settling"))),
             int(bool(msg.get("moving"))), int(bool(msg.get("charging"))), device, cpr))
        db.commit()
        if cpr:
            r.engine.on_vitals(msg, now)
        else:
            r.engine.last_seen = now          # still shown as online, but no alerts without a patient
    elif cpr:
        r.engine.on_event(msg, now)
    else:
        r.engine.last_seen = now


def device_for_hw(hw, now):
    """The wristband id for a hardware identity (call with the lock held). A board seen for the first time is
    registered at once, so a nurse only has to open it and add the patient: the first real board takes over WB-01
    (which keeps its history), later ones become WB-02, WB-03, ..."""
    row = db.execute("SELECT id FROM devices WHERE hw_id = ?", (hw,)).fetchone()
    if row:
        return row[0]
    if db.execute("SELECT hw_id FROM devices WHERE id = ?", (DEFAULT_DEVICE,)).fetchone()[0] is None:
        db.execute("UPDATE devices SET hw_id = ? WHERE id = ?", (hw, DEFAULT_DEVICE))
        db.commit()
        return DEFAULT_DEVICE
    real = [r[0] for r in db.execute("SELECT id FROM devices WHERE simulated = 0")]
    if len(real) >= MAX_REAL_DEVICES:
        raise HTTPException(429, "wristband limit reached")
    nums = [int(d[3:]) for d in real if re.fullmatch(r"WB-\d{2,4}", d)]
    new = f"WB-{max(nums, default=1) + 1:02d}"
    db.execute("INSERT INTO devices (id, simulated, hw_id, registered, updated) VALUES (?, 0, ?, ?, ?)",
               (new, hw, now, now))
    db.execute("INSERT INTO events (ts, action, alert_key, level, message, note, device) VALUES (?,?,?,?,?,?,?)",
               (now, "info", "registered", "info",
                f"New wristband {new} connected. Open it and add the patient's details.", "", new))
    db.commit()
    AUTH.audit("gateway", "wristband registered", f"{new} ({hw})")
    return new


@app.post("/api/ingest")
def ingest(msg: dict = Body(...)):
    now = time.time()   # server clock, so the offline timer and history use one clock
    hw = msg.get("hw")
    if hw is not None and (not isinstance(hw, str) or not HW_RE.fullmatch(hw)):
        raise HTTPException(400, "invalid wristband identity")
    if hw is None:                               # older gateways and tests: an explicit id, or the real WB-01
        device = msg.get("device", DEFAULT_DEVICE)
        check_device(device)
    kind = msg.get("kind")
    if kind == "vitals":
        msg = _validated(Vitals, msg)
    elif kind == "event":
        msg = _validated(Event, msg)
    else:
        raise HTTPException(400, "unknown kind")
    with lock:
        if hw is not None:                       # validated first, so a bad packet never registers a wristband
            device = device_for_hw(hw, now)
        process_packet(device, msg, now)
    return {"ok": True, "device": device}


def _sim_packet(device, msg, now):
    """Demo packets go through the same validation as real ones."""
    process_packet(device, _validated(Vitals if msg["kind"] == "vitals" else Event, msg), now)


SIM = simulator.Simulator(_sim_packet, lock, db, rt, runtimes)


def device_state(device, now):
    r = rt(device)
    seen = r.engine.last_seen
    return {
        "server_time": now,
        "online": seen is not None and now - seen < OFFLINE_S,
        "ever_seen": seen is not None,
        "last_seen_ago": None if seen is None else round(now - seen, 1),
        "latest": dict(r.latest),
        "last_valid": {k: dict(v) for k, v in r.last_valid.items()},
        "alerts": r.engine.active_list(),
    }


@app.get("/api/state")
def state(device: str = DEFAULT_DEVICE):
    check_device(device)
    with lock:
        return device_state(device, time.time())


@app.get("/api/devices")
def devices():
    """Every wristband in use, with its patient, room, latest values and active alerts.
    Demo (simulated) wristbands are listed only while the simulation runs."""
    now = time.time()
    with lock:
        rows = db.execute("SELECT id, simulated, name, age, birth_date, sex, room, condition, status FROM devices "
                          "ORDER BY simulated, id").fetchall()
        out = []
        for d, simulated, name, age, birth_date, sex, room, condition, status in rows:
            age = current_age(birth_date, age)
            if simulated and not SIM.running:
                continue
            s = device_state(d, now)
            v = s["latest"]
            out.append({"id": d, "simulated": bool(simulated), "name": name, "age": age, "sex": sex,
                        "room": room, "condition": condition, "status": status,
                        "online": s["online"], "ever_seen": s["ever_seen"], "last_seen_ago": s["last_seen_ago"],
                        "hr": v.get("hr"), "spo2": v.get("spo2"), "temp_c": v.get("temp_c"),
                        "contact": v.get("contact"), "sleep": v.get("sleep"), "battery_pct": v.get("battery_pct"),
                        "alerts": s["alerts"]})
    return {"server_time": now, "simulation": SIM.status(), "devices": out}


@app.get("/api/history")
def history(minutes: float = 30, device: str = DEFAULT_DEVICE):
    check_device(device)
    minutes = _finite(minutes, 1.0, 24 * 60)
    bucket = max(1, int(minutes * 60 / 600))     # at most ~600 points per series
    since = time.time() - minutes * 60
    with lock:
        where, params = scope(device)
        rows = db.execute(
            f"""SELECT CAST(ts / ? AS INTEGER) * ? AS t, AVG(hr), AVG(spo2), AVG(temp_c), AVG(activity_mg)
               FROM vitals WHERE {where} AND ts >= ? GROUP BY CAST(ts / ? AS INTEGER) ORDER BY t""",
            (bucket, bucket, *params, since, bucket)).fetchall()
    return {"bucket_s": bucket, "since": since,
            "points": [dict(zip(("t", "hr", "spo2", "temp_c", "activity_mg"), r)) for r in rows]}


@app.get("/api/events")
def events(limit: int = 50, device: str = DEFAULT_DEVICE):
    check_device(device)
    with lock:
        where, params = scope(device)
        rows = db.execute(f"SELECT id, ts, action, alert_key, level, message, note FROM events WHERE {where} "
                          "ORDER BY id DESC LIMIT ?", (*params, max(1, min(limit, 500)))).fetchall()
    return [dict(zip(("id", "ts", "action", "key", "level", "message", "note"), r)) for r in rows]


@app.get("/api/notifications")
def notifications(limit: int = 60):
    """Alert history of every wristband in use (newest first), labelled with the patient and room.
    The dashboard shows it as the notification log. Demo wristbands only while the simulation runs."""
    with lock:
        shown = [d for d, sim in db.execute("SELECT id, simulated FROM devices") if not sim or SIM.running]
        if not shown:
            return []
        rows = db.execute(
            f"""SELECT e.id, e.ts, e.device, d.name, d.room, d.simulated, e.action, e.alert_key, e.level,
                       e.message, e.note
                FROM events e JOIN devices d ON d.id = e.device
                WHERE (e.action != 'info' OR e.alert_key = 'registered')
                  AND e.device IN ({','.join('?' * len(shown))})
                  AND e.national_id IS d.national_id         -- only the current patient's alerts (not discharged ones)
                ORDER BY e.id DESC LIMIT ?""", (*shown, max(1, min(limit, 200)))).fetchall()
    return [dict(zip(("id", "ts", "device", "name", "room", "simulated", "action", "key", "level",
                      "message", "note"), (*r[:5], bool(r[5]), *r[6:]))) for r in rows]


@app.post("/api/alerts/{key}/ack")
def ack(key: str, request: Request, device: str = DEFAULT_DEVICE):
    check_device(device)
    if not re.fullmatch(r"[a-z0-9_]{1,40}", key):
        raise HTTPException(404, "no such active alert")
    with lock:
        if not rt(device).engine.ack(key, time.time(), by=request.state.user["display_name"]):
            raise HTTPException(404, "no such active alert")
    return {"ok": True}


# ---------- simulation of demo wristbands (any signed-in user can start and stop it; audited) ----------
@app.get("/api/sim")
def sim_status():
    return SIM.status()


@app.post("/api/sim/start")
def sim_start(request: Request):
    SIM.start()
    with lock:
        AUTH.audit(request.state.user["username"], "simulation started", f"{len(simulator.DEVICES)} demo wristbands")
    return SIM.status()


@app.post("/api/sim/stop")
def sim_stop(request: Request):
    SIM.stop()
    with lock:
        AUTH.audit(request.state.user["username"], "simulation stopped")
    return SIM.status()


# ---------- patient record (one per wristband) ----------
def current_age(birth_date, stored_age=None):
    """Age in whole years from the birth date (records made before birth dates existed keep their age)."""
    if birth_date:
        try:
            return patient_rules.age_from(patient_rules.date.fromisoformat(birth_date))
        except ValueError:
            return None
    return stored_age


def read_patient(device):
    row = db.execute(f"SELECT {', '.join(PATIENT_FIELDS)}, age, updated FROM devices WHERE id = ?",
                     (device,)).fetchone()
    if row is None:
        return {**{f: None for f in PATIENT_FIELDS}, "age": None, "updated": None}
    p = dict(zip((*PATIENT_FIELDS, "age", "updated"), row))
    p["age"] = current_age(p["birth_date"], p["age"])
    return p


@app.get("/api/patient")
def get_patient(device: str = DEFAULT_DEVICE):
    check_device(device)
    with lock:
        return read_patient(device)


_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")       # control characters (tab/newline allowed)


def clean_text(value, field: str, max_len: int, multiline: bool = True):
    """None or a trimmed string; refuses other types, control characters and over-long text."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise HTTPException(400, f"{field} must be text")
    value = value.strip()
    if not multiline:
        value = value.replace("\r", " ").replace("\n", " ")
    if _CTRL.search(value):
        raise HTTPException(400, f"{field} contains invalid characters")
    if len(value) > max_len:
        raise HTTPException(400, f"{field} is too long (max {max_len} characters)")
    return value or None


@app.put("/api/patient")
def put_patient(request: Request, body: dict = Body(...), device: str = DEFAULT_DEVICE):
    """Save a whole patient record. Every field is checked by patient_rules before anything is written."""
    check_device(device)
    try:
        data = patient_rules.validate(body)
    except ValueError as e:
        raise HTTPException(400, str(e))
    age = current_age(data["birth_date"])
    now = time.time()
    with lock:
        if db.execute("SELECT 1 FROM devices WHERE national_id = ? AND id != ? AND simulated = 0",
                      (data["national_id"], device)).fetchone():
            raise HTTPException(409, "Another wristband already has a patient with this National ID (CPR)")
        old_cpr, admitted = db.execute("SELECT national_id, admitted FROM devices WHERE id = ?", (device,)).fetchone()
        if not old_cpr:
            admitted = now                          # a new patient on this wristband: from now on, data is theirs
            action = "patient admitted"
        elif old_cpr != data["national_id"]:
            # A corrected CPR (typing mistake): this stay's data moves to the corrected number. A different patient
            # must be added only after the current one is discharged.
            for table in ("vitals", "events", "patient_notes", "ai_reviews"):
                db.execute(f"UPDATE {table} SET national_id = ? WHERE national_id = ? AND device = ? AND ts >= ?",
                           (data["national_id"], old_cpr, device, admitted or 0))
            action = "patient CPR corrected"
        else:
            action = "patient record changed"
        db.execute(f"UPDATE devices SET {', '.join(f + ' = ?' for f in PATIENT_FIELDS)}, age = ?, updated = ?, "
                   f"admitted = ? WHERE id = ?", (*[data[f] for f in PATIENT_FIELDS], age, now, admitted, device))
        db.commit()
        AUTH.audit(request.state.user["username"], action, device)
        return read_patient(device)


# ---------- discharge: export the patient's log (PDF + CSV, by CPR) and free the wristband ----------
@app.post("/api/patient/discharge")
def discharge_patient(request: Request, device: str = DEFAULT_DEVICE):
    check_device(device)
    user = request.state.user
    now = time.time()
    with lock:
        record = read_patient(device)
        cpr = record["national_id"]
        if not cpr:
            raise HTTPException(400, "This wristband has no patient to discharge")
        admitted = db.execute("SELECT admitted FROM devices WHERE id = ?", (device,)).fetchone()[0]
        since = admitted or 0                                   # this stay only (older stays were exported before)
        cols = {"vitals": ("ts", "device", "hr", "spo2", "temp_c", "activity_mg", "battery_pct", "contact", "moving"),
                "events": ("ts", "device", "action", "level", "message", "note"),
                "patient_notes": ("ts", "device", "author", "text"),
                "ai_reviews": ("ts", "device", "hours", "model", "text")}
        data = {t: [dict(zip(c, row)) for row in db.execute(
            f"SELECT {', '.join(c)} FROM {t} WHERE national_id = ? AND ts >= ? ORDER BY ts", (cpr, since))]
            for t, c in cols.items()}
        info = {"record": record, "device": device, "admitted": admitted, "discharged": now,
                "by": user["display_name"]}
        try:
            pdf, csv_path = discharge.export(info, data["vitals"], data["events"], data["patient_notes"],
                                             data["ai_reviews"])
        except Exception as e:                     # nothing has changed yet, so the patient simply stays
            raise HTTPException(500, f"The discharge log could not be saved ({type(e).__name__}); "
                                     "the patient was not discharged")
        # Active alerts end with the stay. They are closed before the record is cleared, so they keep the CPR.
        rt(device).engine.end_all(now, "patient discharged")
        db.execute("INSERT INTO events (ts, action, alert_key, level, message, note, device, national_id) "
                   "VALUES (?,?,?,?,?,?,?,?)", (now, "info", "discharged", "info",
                                                f"Patient discharged from wristband {device}",
                                                f"by {user['display_name']}", device, cpr))
        cur = db.execute("INSERT INTO discharges (ts, device, national_id, name, admitted, by_user, readings, pdf, csv) "
                         "VALUES (?,?,?,?,?,?,?,?,?)", (now, device, cpr, record["name"], admitted,
                                                        user["display_name"], len(data["vitals"]), str(pdf),
                                                        str(csv_path)))
        db.execute(f"UPDATE devices SET {', '.join(f + ' = NULL' for f in PATIENT_FIELDS)}, age = NULL, "
                   f"admitted = NULL, updated = ? WHERE id = ?", (now, device))
        db.commit()
        AUTH.audit(user["username"], "patient discharged", f"{device}, CPR {cpr}")
        return {"id": cur.lastrowid, "national_id": cpr, "pdf": pdf.name, "csv": csv_path.name,
                "folder": str(pdf.parent), "readings": len(data["vitals"])}


@app.get("/api/discharges")
def discharges(national_id: Optional[str] = None, limit: int = 50):
    """Saved discharge logs, newest first; optionally only one patient's (by CPR)."""
    if national_id is not None and not re.fullmatch(r"\d{9}", national_id):
        raise HTTPException(400, "National ID (CPR) must be 9 digits")
    with lock:
        where, params = ("WHERE national_id = ?", (national_id,)) if national_id else ("", ())
        rows = db.execute(f"SELECT id, ts, device, national_id, name, admitted, by_user, readings, pdf, csv "
                          f"FROM discharges {where} ORDER BY id DESC LIMIT ?",
                          (*params, max(1, min(limit, 200)))).fetchall()
    keys = ("id", "ts", "device", "national_id", "name", "admitted", "by", "readings", "pdf", "csv")
    return [{**dict(zip(keys, r)), "pdf": Path(r[8]).name, "csv": Path(r[9]).name} for r in rows]


@app.get("/api/discharges/{log_id}/{kind}")
def discharge_file(log_id: int, kind: Literal["pdf", "csv"], request: Request):
    with lock:
        row = db.execute(f"SELECT {kind}, national_id FROM discharges WHERE id = ?", (log_id,)).fetchone()
        if row:
            AUTH.audit(request.state.user["username"], "discharge log opened", f"CPR {row[1]} ({kind})")
    path = Path(row[0]).resolve() if row else None
    if path is None or not path.is_file() or discharge.EXPORT_DIR.resolve() not in path.parents:
        raise HTTPException(404, "no such discharge log")
    media = "application/pdf" if kind == "pdf" else "text/csv; charset=utf-8"
    return FileResponse(path, media_type=media, filename=path.name,
                        content_disposition_type="inline" if kind == "pdf" else "attachment")


@app.get("/api/patient/notes")
def get_notes(limit: int = 50, device: str = DEFAULT_DEVICE):
    check_device(device)
    with lock:
        where, params = scope(device)
        rows = db.execute(f"SELECT id, ts, author, text FROM patient_notes WHERE {where} ORDER BY id DESC LIMIT ?",
                          (*params, max(1, min(limit, 500)))).fetchall()
    return [dict(zip(("id", "ts", "author", "text"), r)) for r in rows]


MAX_NOTES = 10000          # keeps a flood of notes from filling the disk


@app.post("/api/patient/notes")
def add_note(request: Request, body: dict = Body(...), device: str = DEFAULT_DEVICE):
    check_device(device)
    text = clean_text(body.get("text"), "note", 4000)
    if not text:
        raise HTTPException(400, "note text is empty")
    if len(re.findall(r"[^\W\d_]", text)) < 2:
        raise HTTPException(400, "The note must be written in words")
    author = request.state.user["display_name"]          # the logged-in user, not a typed name
    with lock:
        if db.execute("SELECT COUNT(*) FROM patient_notes").fetchone()[0] >= MAX_NOTES:
            raise HTTPException(507, "note limit reached")
        cur = db.execute("INSERT INTO patient_notes (ts, author, text, device, national_id) VALUES (?,?,?,?,?)",
                         (time.time(), author, text, device, current_cpr(device)))
        db.commit()
    return {"ok": True, "id": cur.lastrowid}


# ---------- AI review ----------
@app.get("/api/ai/status")
def ai_status():
    return ai.status()


@app.get("/api/ai/reviews")
def ai_reviews(limit: int = 5, device: str = DEFAULT_DEVICE):
    check_device(device)
    with lock:
        where, params = scope(device)
        rows = db.execute(f"SELECT id, ts, hours, model, text FROM ai_reviews WHERE {where} ORDER BY id DESC LIMIT ?",
                          (*params, max(1, min(limit, 50)))).fetchall()
    return [dict(zip(("id", "ts", "hours", "model", "text"), r)) for r in rows]


def review_context(hours: float, now: float, device: str = DEFAULT_DEVICE):
    """Collect the patient record, notes, vitals and events for the AI. Name and room are left out."""
    since = now - hours * 3600
    with lock:
        patient = read_patient(device)
        where, params = scope(device)
        notes = [dict(zip(("ts", "author", "text"), r)) for r in db.execute(
            f"SELECT ts, author, text FROM patient_notes WHERE {where} AND ts >= ? ORDER BY ts", (*params, since))]
        vitals = [dict(zip(("ts", "hr", "spo2", "temp_c", "activity_mg", "battery_pct", "contact", "moving"), r))
                  for r in db.execute("SELECT ts, hr, spo2, temp_c, activity_mg, battery_pct, contact, moving "
                                      f"FROM vitals WHERE {where} AND ts >= ? ORDER BY ts", (*params, since))]
        events = [dict(zip(("ts", "action", "level", "message", "note"), r)) for r in db.execute(
            f"SELECT ts, action, level, message, note FROM events WHERE {where} AND ts >= ? ORDER BY ts",
            (*params, since))]
    for k in ("name", "room", "birth_date", "national_id"):         # identifying details stay on the laptop (age is sent)
        patient.pop(k, None)
    return ai.build_context(patient, notes, vitals, events, hours, now)


AI_COOLDOWN_S = 20                 # each review costs money: at most one every 20 s,
_ai_busy = threading.Lock()        # and never two at the same time
_ai_last = [0.0]


@app.post("/api/ai/review")
def ai_review(request: Request, body: dict = Body(default={}), device: str = DEFAULT_DEVICE):
    check_device(device)
    hours = body.get("hours", 6)
    if isinstance(hours, bool) or not isinstance(hours, (int, float)):
        raise HTTPException(400, "hours must be a number")
    hours = _finite(float(hours), 0.25, 72)
    if not _ai_busy.acquire(blocking=False):
        raise HTTPException(429, "A review is already being written. Please wait.")
    try:
        wait = AI_COOLDOWN_S - (time.time() - _ai_last[0])
        if wait > 0:
            raise HTTPException(429, f"Please wait {math.ceil(wait)} s before the next review.")
        _ai_last[0] = time.time()
        with lock:
            AUTH.audit(request.state.user["username"], "AI review requested", f"{device}, {hours:g} h")
        now = time.time()
        context = review_context(hours, now, device)
        try:
            # No DB lock here: the API call can take a while and must not block incoming vitals.
            text, model = ai.generate_review(context)
        except ai.AINotConfigured as e:
            raise HTTPException(503, str(e))
        except Exception as e:  # network, auth, rate limit, refusal: short message, no internals
            raise HTTPException(502, f"AI review failed ({type(e).__name__}): {str(e)[:200]}")
    finally:
        _ai_busy.release()
    with lock:
        cur = db.execute("INSERT INTO ai_reviews (ts, hours, model, text, device, national_id) VALUES (?,?,?,?,?,?)",
                         (now, hours, model, text, device, current_cpr(device)))
        db.commit()
    return {"id": cur.lastrowid, "ts": now, "hours": hours, "model": model, "text": text}


@app.get("/api/ai/context")
def ai_context(hours: float = 6, device: str = DEFAULT_DEVICE):
    """The exact text that would be sent to the AI (for checking what data leaves the laptop)."""
    check_device(device)
    return {"text": review_context(_finite(hours, 0.25, 72), time.time(), device)}


app.mount("/", StaticFiles(directory=DASHBOARD, html=True), name="dashboard")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="warning")
