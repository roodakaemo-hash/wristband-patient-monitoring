"""Tests for several wristbands (one patient each) and the demo simulation.
Run: python -m pytest backend -q"""
import random
import time

import patient_rules
import simulator
from conftest import patient

NURSE = {"username": "nurse.a", "display_name": "Nurse A", "password": "Ward2026a", "role": "nurse"}


def vitals(**kw):
    p = {"kind": "vitals", "seq": 1, "hr": 77, "spo2": 98, "temp_c": 33.1, "battery_pct": 80,
         "battery_mv": 3950, "ir": 120000, "activity_mg": 3, "contact": True, "settling": False,
         "moving": False, "charging": False}
    p.update(kw)
    return p


def run_scenarios(app_mod, seconds):
    """Drive the demo patients without the background thread (fake clock, fixed random seed)."""
    with app_mod.lock:
        app_mod.SIM._register()
    rng = random.Random(1)
    base = time.time() + 5          # fake clock starting now (never behind the server's offline ticker)
    for t in range(seconds):
        app_mod.SIM.step(t, t, rng, now=base + t)


def test_real_wristband_listed_by_default(client):
    r = client.get("/api/devices").json()
    assert [d["id"] for d in r["devices"]] == ["WB-01"]
    assert r["simulation"]["running"] is False and r["devices"][0]["simulated"] is False


def test_unknown_or_bad_device_ids_refused(client):
    for dev in ("XX-99", "wb-01", "../etc", "A" * 40, ""):
        assert client.get("/api/state", params={"device": dev}).status_code == 404
    r = client.post("/api/ingest", json={**vitals(), "device": "FAKE-1"})
    assert r.status_code == 404                                        # cannot invent devices
    assert client.post("/api/ingest", json={**vitals(), "device": 5}).status_code == 404


def test_simulation_start_stop_by_any_user(client, make_client, raw_client):
    client.post("/api/admin/users", json=NURSE)
    nurse = make_client()
    nurse.post("/api/auth/login", json={"username": "nurse.a", "password": "Ward2026a"})
    assert raw_client.post("/api/sim/start").status_code == 401        # signed-in users only
    assert nurse.post("/api/sim/start").json()["running"] is True
    ids = [d["id"] for d in client.get("/api/devices").json()["devices"]]
    assert ids == ["WB-01"] + simulator.IDS
    sim02 = next(d for d in nurse.get("/api/devices").json()["devices"] if d["id"] == "SIM-02")
    assert sim02["simulated"] and sim02["name"] and 55 <= sim02["age"] <= 89 and sim02["room"]
    rec = nurse.get("/api/patient", params={"device": "SIM-02"}).json()
    patient_rules.validate({k: rec[k] for k in patient_rules.FIELDS})   # random patient obeys the rules
    assert client.post("/api/sim/stop").json()["running"] is False
    assert [d["id"] for d in client.get("/api/devices").json()["devices"]] == ["WB-01"]
    actions = [a["action"] for a in client.get("/api/admin/audit").json()]
    assert "simulation started" in actions and "simulation stopped" in actions


def test_simulated_packets_pass_validation():
    rng = random.Random(7)
    import app as app_mod
    for dev in simulator.IDS:
        for t in range(0, 400, 7):
            app_mod._validated(app_mod.Vitals, simulator.vitals_for(dev, t, t, rng))   # raises if invalid


def test_scenarios_raise_the_intended_alerts(client, app_mod):
    run_scenarios(app_mod, 300)                                        # one full 5-minute cycle
    raised = {d: {k for (k,) in app_mod.db.execute(
        "SELECT alert_key FROM events WHERE device = ? AND action = 'raised'", (d,))} for d in simulator.IDS}
    assert raised["SIM-01"] == set()                                   # stable patient: no alerts
    assert {"spo2_warning", "spo2_critical"} <= raised["SIM-02"]       # COPD dip, then below 85 %
    assert {"temp_warning", "hr_critical"} <= raised["SIM-03"]         # fever + HR above 160
    assert {"battery_low", "fall"} <= raised["SIM-04"]                 # low battery + fall at 90 s
    # and they resolve again when the values recover
    resolved = {k for (k,) in app_mod.db.execute(
        "SELECT alert_key FROM events WHERE device = 'SIM-02' AND action = 'resolved'")}
    assert "spo2_warning" in resolved or "spo2_critical" in resolved


def test_each_wristband_keeps_its_own_data(client, app_mod):
    run_scenarios(app_mod, 100)                                        # includes SIM-04's fall at 90 s
    client.post("/api/patient/notes", params={"device": "SIM-01"}, json={"text": "Walked to the window"})
    assert client.get("/api/patient/notes").json() == []               # WB-01 has no notes
    assert client.get("/api/patient/notes", params={"device": "SIM-01"}).json()[0]["text"] == "Walked to the window"
    client.put("/api/patient", params={"device": "SIM-03"}, json=patient(name="Renamed Patient", room="301"))
    assert client.get("/api/patient", params={"device": "SIM-03"}).json()["room"] == "301"
    assert client.get("/api/patient").json()["name"] is None          # real band's record untouched
    h = client.get("/api/history", params={"device": "SIM-02", "minutes": 1440}).json()
    assert h["points"] == [] or all(p["spo2"] is not None for p in h["points"])
    assert client.get("/api/history").json()["points"] == []           # no real data in this test
    ev = client.get("/api/events", params={"device": "SIM-04", "limit": 50}).json()
    assert any("Fall detected" in e["message"] for e in ev)
    assert not any("Fall detected" in e["message"] for e in client.get("/api/events").json())


def test_ack_uses_the_right_wristband(client, app_mod):
    run_scenarios(app_mod, 100)                                        # SIM-04 fell at 90 s
    assert client.post("/api/alerts/fall/ack").status_code == 404      # WB-01 has no fall
    assert client.post("/api/alerts/fall/ack", params={"device": "SIM-04"}).status_code == 200
    assert "fall" not in app_mod.rt("SIM-04").engine.active


def test_ai_context_is_per_wristband(client, app_mod):
    run_scenarios(app_mod, 70)
    text = client.get("/api/ai/context", params={"device": "SIM-03", "hours": 72}).json()["text"]
    p = next(d["patient"] for d in simulator.DEVICES if d["id"] == "SIM-03")
    assert "neumonia" in text or "Chest infection" in text
    assert p["name"] not in text and f"Room: {p['room']}" not in text and p["birth_date"] not in text


def test_real_gateway_packets_still_go_to_wb01(client):
    assert client.post("/api/ingest", json=vitals(hr=81)).status_code == 200
    assert client.get("/api/state").json()["latest"]["hr"] == 81
    assert next(d for d in client.get("/api/devices").json()["devices"] if d["id"] == "WB-01")["hr"] == 81
