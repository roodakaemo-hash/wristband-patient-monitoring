"""Demo wristbands for presentations: several simulated patients sending live data at once.

A signed-in user presses "Run simulation" on the dashboard; a background thread then sends one vitals
packet per second for every demo wristband through the same path as the real gateway (validation,
database, alert engine). "Stop" ends it; the demo wristbands then disappear from the table and their
live state is cleared, so they raise no "offline" alerts.

Every run makes NEW random fictional patients (name, CPR number, birth date, room, doctor, allergies, medicines),
checked by the same rules as a record typed on the dashboard (patient_rules.validate). The previous
run's demo readings, alerts, notes and AI reviews are deleted, so a new patient never shows another
one's history. Each wristband follows a repeating script so every kind of alert appears within minutes:
  SIM-01  stable after surgery              -> no alerts
  SIM-02  COPD, oxygen dips                 -> SpO2 warning (~2 min), then critical (~2.5 min), recovers
  SIM-03  pneumonia, fever and fast pulse   -> fever warning (~3 min), HR critical spikes (~2 min)
  SIM-04  fall risk, low battery            -> battery warning (~30 s), a fall every 3 min
"""
import math
import random
import threading
import time
from datetime import date, timedelta

import patient_rules

# What each demo wristband shows (its alert script) and the realistic range of its random patient.
SCENARIOS = [
    {"id": "SIM-01", "ages": (35, 80), "status": "Stable",
     "conditions": ["Recovery after hip replacement surgery", "Recovery after knee surgery",
                    "Recovery after appendix surgery"],
     "medications": ["Paracetamol 1 g every 6 h", "Enoxaparin 40 mg daily", "Omeprazole 20 mg daily"]},
    {"id": "SIM-02", "ages": (55, 88), "status": "Under observation",
     "conditions": ["COPD, on 2 L oxygen", "COPD exacerbation, on oxygen", "Chronic bronchitis, on oxygen"],
     "medications": ["Salbutamol inhaler as needed", "Tiotropium inhaler daily", "Prednisolone 30 mg daily"]},
    {"id": "SIM-03", "ages": (30, 75), "status": "Serious",
     "conditions": ["Pneumonia", "Community-acquired pneumonia", "Chest infection with fever"],
     "medications": ["Amoxicillin 1 g three times daily", "Paracetamol 1 g every 6 h", "IV fluids"]},
    {"id": "SIM-04", "ages": (70, 95), "status": "Under observation",
     "conditions": ["High fall risk, mild dementia", "High fall risk after a stroke", "Parkinson disease, fall risk"],
     "medications": ["Donepezil 5 mg daily", "Amlodipine 5 mg daily", "Vitamin D weekly"]},
]
IDS = [d["id"] for d in SCENARIOS]
MALE = ["Ali", "Yusuf", "Ahmed", "Hassan", "Omar", "Khalid", "Ebrahim", "Jassim", "Saeed", "Mahmood", "Abdulla", "Salman"]
FEMALE = ["Fatima", "Mariam", "Zainab", "Noora", "Aisha", "Layla", "Huda", "Sara", "Amina", "Khadija", "Reem", "Muna"]
FAMILY = ["Hassan", "Ahmed", "Karim", "Saleh", "Al-Mahmood", "Al-Khalifa", "Mansoor", "Haji", "Al-Sayed",
          "Abdulrahman", "Al-Jaber", "Yousif"]
DOCTORS = ["Dr. Noor Ali", "Dr. Hamad Isa", "Dr. Leila Fakhro", "Dr. Sami Rashid", "Dr. Dana Yousif"]
ALLERGIES = ["None known", "None known", "Penicillin", "Latex", "Peanuts", "Sulfa drugs", "Aspirin"]
DEVICES = []                     # the current run's patients: [{"id", "patient"}], filled by make_patients()


def make_patients(rng, today=None):
    """Random fictional patients, one per demo wristband, each passing patient_rules.validate."""
    today = today or date.today()
    rooms = rng.sample([f"{f}{n:02d}-{b}" for f in (2, 3) for n in range(1, 13) for b in "AB"], len(SCENARIOS))
    used, out = set(), []
    for sc, room in zip(SCENARIOS, rooms):
        sex = rng.choice(["Male", "Female"])
        while True:
            name = f"{rng.choice(MALE if sex == 'Male' else FEMALE)} {rng.choice(FAMILY)}"
            if name not in used:
                used.add(name)
                break
        age = rng.randint(*sc["ages"])
        birth = today - timedelta(days=int(age * 365.25) + rng.randint(1, 360))
        cpr = birth.strftime("%y%m") + f"{rng.randint(0, 99999):05d}"       # Bahrain CPR: YYMM + 5 digits
        record = {"name": name, "national_id": cpr, "birth_date": birth.isoformat(), "sex": sex, "room": room,
                  "condition": rng.choice(sc["conditions"]), "status": sc["status"],
                  "allergies": rng.choice(ALLERGIES),
                  "medications": "\n".join(rng.sample(sc["medications"], 2)),
                  "doctor": rng.choice(DOCTORS), "notes": "Fictional demonstration patient."}
        out.append({"id": sc["id"], "patient": patient_rules.validate(record, today)})
    return out


def _noise(rng, n):
    return rng.randint(-n, n)


def vitals_for(device_id, t, seq, rng):
    """One vitals packet for a demo wristband, t seconds after the simulation started."""
    hr, spo2, temp, act, batt, moving = 72, 97, 36.5, 6, 85, False
    if device_id == "SIM-01":                            # stable
        hr = 72 + round(3 * math.sin(t / 40)) + _noise(rng, 1)
        spo2 = 97 + rng.choice([0, 0, 1])
        temp = 36.5 + rng.uniform(-0.1, 0.1)
        act = rng.randint(3, 12)
        batt = max(20, 88 - t // 600)
    elif device_id == "SIM-02":                          # COPD: oxygen dips every 5 minutes
        c = t % 300
        hr = 88 + _noise(rng, 3)
        if c < 60 or c >= 210:
            spo2 = 94 + rng.choice([0, 1])
        elif 140 <= c < 165:
            spo2 = 83 + rng.choice([0, 1])               # below 85 % for 25 s -> critical
            hr = 104 + _noise(rng, 3)
        else:
            spo2 = 90 + rng.choice([-1, 0, 1])           # 92 % or below for > 60 s -> warning
        temp = 36.8 + rng.uniform(-0.1, 0.1)
        act = rng.randint(2, 8)
        batt = 76
    elif device_id == "SIM-03":                          # pneumonia: fever + fast pulse
        c = t % 240
        hr = (166 + _noise(rng, 2)) if 120 <= c < 150 else (112 + _noise(rng, 4))
        spo2 = 94 + rng.choice([-1, 0, 0, 1])
        temp = 38.4 + rng.uniform(-0.1, 0.1)
        act = rng.randint(2, 10)
        batt = 64
    elif device_id == "SIM-04":                          # fall risk: walks about, low battery
        c = t % 180
        moving = 30 <= c < 80                            # walking (HR/SpO2 rules pause while moving)
        hr = (92 if moving else 78) + _noise(rng, 3)
        spo2 = 96 + rng.choice([-1, 0, 0])
        temp = 36.2 + rng.uniform(-0.1, 0.1)
        act = rng.randint(80, 220) if moving else rng.randint(1, 6)
        batt = 18                                        # below 20 % and not charging -> warning
    return {
        "kind": "vitals", "seq": seq % 65536, "hr": int(hr), "spo2": int(min(100, spo2)),
        "temp_c": round(float(temp), 2), "battery_pct": int(batt), "battery_mv": int(3300 + batt * 9),
        "ir": 110000 + rng.randint(0, 5000), "activity_mg": int(act),
        "contact": True, "hr_ok": True, "spo2_ok": True, "temp_ok": True,
        "charging": False, "moving": moving, "settling": False, "sleep": False,
    }


def fall_event(t, seq):
    """SIM-04 falls 90 s into every 3-minute cycle."""
    if t % 180 == 90:
        return {"kind": "event", "type": "fall", "seq": seq % 65536, "peak_g": 3.1, "uptime_ms": int(t * 1000)}
    return None


class Simulator:
    def __init__(self, process_packet, lock, db, get_runtime, runtimes):
        self.process_packet, self.lock, self.db = process_packet, lock, db
        self.get_runtime, self.runtimes = get_runtime, runtimes
        self.thread = None
        self.stop_flag = threading.Event()
        self.started = None

    @property
    def running(self):
        return self.thread is not None and self.thread.is_alive()

    def status(self):
        return {"running": self.running, "started": self.started, "devices": IDS}

    def _register(self, rng=None):
        """New random patients for the demo wristbands, and a clean slate for their stored data."""
        global DEVICES
        DEVICES = make_patients(rng or random.Random())
        fields = patient_rules.FIELDS
        marks = ",".join("?" * len(IDS))
        for table in ("vitals", "events", "patient_notes", "ai_reviews"):
            self.db.execute(f"DELETE FROM {table} WHERE device IN ({marks})", IDS)
        for d in DEVICES:
            p = d["patient"]
            age = patient_rules.age_from(date.fromisoformat(p["birth_date"]))
            self.db.execute(f"INSERT OR REPLACE INTO devices (id, simulated, {', '.join(fields)}, age, updated, admitted) "
                            f"VALUES (?, 1, {', '.join('?' * len(fields))}, ?, ?, ?)",
                            (d["id"], *[p[f] for f in fields], age, time.time(), time.time()))
        self.db.commit()

    def start(self):
        with self.lock:
            if self.running:
                return
            self._register()
            for i in IDS:                                # fresh live state every run
                self.runtimes.pop(i, None)
            self.stop_flag.clear()
            self.started = time.time()
            self.thread = threading.Thread(target=self._run, name="simulator", daemon=True)
            self.thread.start()

    def stop(self):
        self.stop_flag.set()
        if self.thread is not None:
            self.thread.join(timeout=5)
        self.thread = None
        self.started = None
        with self.lock:
            for i in IDS:                                # no "offline" alerts for stopped demo bands
                self.runtimes.pop(i, None)

    def step(self, t, seq, rng, now=None):
        """Send one second of data for every demo wristband (also used by the tests)."""
        now = now or time.time()
        with self.lock:
            for device_id in IDS:
                self.process_packet(device_id, vitals_for(device_id, t, seq, rng), now)
            ev = fall_event(t, seq)
            if ev:
                self.process_packet("SIM-04", ev, now)

    def _run(self):
        rng = random.Random()
        t0 = time.time()
        seq = 0
        while not self.stop_flag.is_set():
            t = int(time.time() - t0)
            try:
                self.step(t, seq, rng)
            except Exception as e:                       # never let a bad tick kill the thread silently
                print("simulator error:", e)
            seq += 1
            self.stop_flag.wait(max(0.0, t0 + seq - time.time()))   # one packet per second, no drift
