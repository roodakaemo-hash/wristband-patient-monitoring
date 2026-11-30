"""Tests for the patient record, care notes and the AI review (no real API calls).
Run: python -m pytest backend -q"""
import importlib
import os
import sys
import types

import pytest

from datetime import date

import ai
import patient_rules
from conftest import patient


# ---------------- ai.py ----------------
def test_build_context_has_record_vitals_events_and_no_name():
    patient = {"age": 67, "sex": "Male", "condition": "COPD", "status": "Under observation",
               "allergies": None, "medications": "Salbutamol", "notes": ""}
    vitals = [{"ts": 3600 * 10 + i, "hr": 70 + i % 5, "spo2": 94, "temp_c": 33.5, "activity_mg": 5,
               "battery_pct": 80, "contact": 1, "moving": 0} for i in range(120)]
    events = [{"ts": 3600 * 10 + 30, "action": "raised", "level": "warning",
               "message": "SpO2 92 % for 60 s", "note": ""}]
    notes = [{"ts": 3600 * 10, "author": "Nurse A", "text": "Short of breath on exertion"}]
    text = ai.build_context(patient, notes, vitals, events, hours=6, now=3600 * 11)
    assert "COPD" in text and "Salbutamol" in text and "67" in text
    assert "Allergies: not recorded" in text
    assert "Short of breath" in text
    assert "120 readings" in text
    assert "Valid heart rate in 100 %" in text
    assert "Heart rate: 120 readings, min 70" in text
    assert "SpO2 92 % for 60 s" in text


def test_build_context_poor_signal_not_counted_as_readings():
    # 10 s of good HR, then 30 s on the skin with poor signal (firmware sends HR as not valid)
    vitals = [{"ts": 1000 + i, "hr": 76, "spo2": 98, "temp_c": 33.0, "activity_mg": 3,
               "battery_pct": 80, "contact": 1, "moving": 0} for i in range(10)]
    vitals += [{"ts": 1010 + i, "hr": None, "spo2": None, "temp_c": 33.0, "activity_mg": 3,
                "battery_pct": 80, "contact": 1, "moving": 0} for i in range(30)]
    text = ai.build_context({}, [], vitals, [], hours=1, now=2000)
    assert "Valid heart rate in 25 % of the readings with skin contact" in text
    assert "Heart rate: 10 readings" in text          # the 30 poor-signal seconds are not counted


def test_build_context_without_data():
    text = ai.build_context({}, [], [], [], hours=1, now=1_000_000)
    assert "no data received" in text and "none in this period" in text


def test_key_from_env_and_file(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(ai, "SECRETS", tmp_path / "secrets.env")
    assert ai.load_api_key() is None
    (tmp_path / "secrets.env").write_text("ANTHROPIC_API_KEY=PUT_YOUR_KEY_HERE\n")
    assert ai.load_api_key() is None                      # the placeholder doesn't count
    (tmp_path / "secrets.env").write_text("# comment\nANTHROPIC_API_KEY = 'sk-ant-test'\n")
    assert ai.load_api_key() == "sk-ant-test"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-env")
    assert ai.load_api_key() == "sk-ant-env"              # environment wins


def test_generate_review_without_key(monkeypatch, tmp_path):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(ai, "SECRETS", tmp_path / "none.env")
    with pytest.raises(ai.AINotConfigured):
        ai.generate_review("context")


def _fake_anthropic(captured, stop_reason="end_turn", text="Overview: stable."):
    class Messages:
        def create(self, **kw):
            captured.update(kw)
            block = types.SimpleNamespace(type="text", text=text)
            return types.SimpleNamespace(content=[block], stop_reason=stop_reason, model=kw["model"])

    class Client:
        def __init__(self, api_key):
            captured["api_key"] = api_key
            self.beta = types.SimpleNamespace(messages=Messages())

    return types.SimpleNamespace(Anthropic=Client)


def test_generate_review_request(monkeypatch):
    captured = {}
    monkeypatch.setitem(sys.modules, "anthropic", _fake_anthropic(captured))
    text, model = ai.generate_review("CONTEXT", api_key="sk-ant-x")
    assert text == "Overview: stable." and model == ai.MODEL
    assert captured["api_key"] == "sk-ant-x"
    assert captured["messages"] == [{"role": "user", "content": "CONTEXT"}]
    assert captured["system"] == ai.SYSTEM_PROMPT and "Do not diagnose" in ai.SYSTEM_PROMPT
    assert captured["fallbacks"] == "default" and "server-side-fallback-2026-07-01" in captured["betas"]


def test_generate_review_refusal(monkeypatch):
    monkeypatch.setitem(sys.modules, "anthropic", _fake_anthropic({}, stop_reason="refusal", text=""))
    with pytest.raises(RuntimeError):
        ai.generate_review("CONTEXT", api_key="sk-ant-x")


# ---------------- app.py endpoints (temporary database; "client" fixture is in conftest.py) ----------------

def test_patient_roundtrip(client):
    assert client.get("/api/patient").json()["condition"] is None
    r = client.put("/api/patient", json=patient())
    born = date(1958, 3, 14)
    assert r.status_code == 200 and r.json()["age"] == patient_rules.age_from(born)   # calculated, never typed
    assert client.get("/api/patient").json()["condition"] == "COPD"
    assert client.get("/api/patient").json()["birth_date"] == "1958-03-14"
    assert client.put("/api/patient", json=patient(birth_date="abc")).status_code == 400
    assert client.put("/api/patient", json=patient(status="Fine")).status_code == 400


def test_notes(client):
    assert client.post("/api/patient/notes", json={"text": "  "}).status_code == 400
    client.post("/api/patient/notes", json={"author": "Nurse A", "text": "Ate breakfast"})
    client.post("/api/patient/notes", json={"text": "Complains of dizziness"})
    notes = client.get("/api/patient/notes").json()
    assert [n["text"] for n in notes] == ["Complains of dizziness", "Ate breakfast"]   # newest first


def test_ai_context_leaves_out_name_and_room(client):
    client.put("/api/patient", json=patient(name="Secret Name", room="B12", condition="Asthma"))
    text = client.get("/api/ai/context?hours=6").json()["text"]
    assert "Asthma" in text and "Secret Name" not in text and "B12" not in text
    assert "1958" not in text and "Age:" in text                      # birth date stays, age is sent


def test_ai_review_not_configured(client):
    assert client.get("/api/ai/status").json() == {"configured": False, "model": ai.MODEL}
    r = client.post("/api/ai/review", json={"hours": 6})
    assert r.status_code == 503 and "API key" in r.json()["detail"]


def _packet(**kw):
    p = {"kind": "vitals", "seq": 1, "hr": 77, "spo2": 98, "temp_c": 33.1, "battery_pct": 80,
         "battery_mv": 3950, "ir": 120000, "activity_mg": 3, "contact": True, "settling": False,
         "moving": False, "charging": False}
    p.update(kw)
    return p


def test_state_keeps_last_valid_but_current_is_not_valid(client):
    client.post("/api/ingest", json=_packet(hr=77))
    client.post("/api/ingest", json=_packet(hr=None, spo2=None))   # poor signal
    s = client.get("/api/state").json()
    assert s["latest"]["hr"] is None                    # current reading: not valid, never the old 77
    assert s["last_valid"]["hr"]["value"] == 77         # shown only as "last 77 bpm at ..."
    assert s["last_valid"]["hr"]["ts"] <= s["server_time"]
    assert "spo2" in s["last_valid"]


def test_sleep_and_wake_are_logged(client):
    client.post("/api/ingest", json=_packet(contact=False, hr=None, spo2=None))
    client.post("/api/ingest", json=_packet(contact=False, hr=None, spo2=None, sleep=True))   # falls asleep
    client.post("/api/ingest", json=_packet(contact=False, hr=None, spo2=None, sleep=True))   # stays asleep
    client.post("/api/ingest", json=_packet(contact=False, hr=None, spo2=None, sleep=False))  # shaken awake
    client.post("/api/ingest", json=_packet(contact=False, hr=None, spo2=None, sleep=True))
    client.post("/api/ingest", json=_packet(contact=True, hr=None, spo2=None, sleep=False))   # finger on
    msgs = [e["message"] for e in reversed(client.get("/api/events").json()) if e["key"] == "sleep"]
    assert msgs == ["Wristband went to sleep (no skin contact or movement for 2 min)",
                    "Wristband woke up (movement)",
                    "Wristband went to sleep (no skin contact or movement for 2 min)",
                    "Wristband woke up (skin contact)"]


def test_poor_signal_reaches_no_pulse_alarm(client):
    # With stale values expired, contact without a valid HR now raises the no-pulse warning.
    import app as app_mod
    for t in range(16):
        app_mod.rt("WB-01").engine.on_vitals(_packet(hr=None, spo2=None), 1000.0 + t)
    assert "no_pulse_warning" in app_mod.rt("WB-01").engine.active


def test_ai_review_saved(client, monkeypatch):
    monkeypatch.setattr(ai, "generate_review", lambda ctx: ("Review text", ai.MODEL))
    r = client.post("/api/ai/review", json={"hours": 2})
    assert r.status_code == 200 and r.json()["text"] == "Review text"
    assert client.get("/api/ai/reviews").json()[0]["text"] == "Review text"
