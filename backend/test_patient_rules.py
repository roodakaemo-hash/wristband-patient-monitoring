"""Tests for realistic patient records (birth date, national ID, names, room ...), care notes,
nurse names, random demo patients and the notification log.
Run: python -m pytest backend -q"""
import random
from datetime import date, timedelta

import pytest

import patient_rules as pr
import simulator
from conftest import patient

TODAY = date(2026, 11, 29)


def ok(**kw):
    return pr.validate(patient(**kw), TODAY)


def bad(**kw):
    with pytest.raises(ValueError):
        pr.validate(patient(**kw), TODAY)


def test_good_record_is_cleaned():
    r = ok(name="  Fatima   Ahmed ", room=" 204-B ")
    assert r["name"] == "Fatima Ahmed" and r["room"] == "204-B" and r["birth_date"] == "1958-03-14"


@pytest.mark.parametrize("name", ["Fatima Ahmed", "Abdulla Al-Jaber", "Sara O'Neil", "فاطمة أحمد", "Dr. Noor Ali"])
def test_real_names_accepted(name):
    ok(name=name, doctor=name)


@pytest.mark.parametrize("name", ["", "A", "Ali2", "123", "Ali  -  Hassan!", "<b>Ali</b>", "Ali_Hassan", "x" * 81])
def test_unrealistic_names_refused(name):
    bad(name=name)


def test_birth_date_rules():
    assert pr.age_from(date(1958, 3, 14), TODAY) == 68
    assert pr.age_from(date(2000, 11, 30), TODAY) == 25            # birthday tomorrow
    ok(birth_date="2026-11-29", national_id="261112345")            # born today: age 0
    for d in ("2026-11-30", "1900-01-01", "2026-02-30", "29/11/1990", "", None, 19580314, True):
        bad(birth_date=d)


def test_national_id_rules():
    ok(national_id="580312345")
    for cpr in ("58031234", "5803123456", "58031234a", "590312345", "", None, 580312345):
        bad(national_id=cpr)                                        # wrong length, letters, wrong YYMM, missing


def test_required_and_fixed_choices():
    for field in ("name", "national_id", "birth_date", "sex", "room", "status"):
        bad(**{field: None})
    bad(sex="Robot")
    bad(status="Fine")
    bad(room="204A!!")
    bad(room="-204")
    ok(room="ICU 3")
    ok(room="2/14")


def test_free_text_must_be_words():
    ok(condition="COPD", allergies="None known", medications="Salbutamol 100 mcg\nTiotropium")
    for f in ("condition", "allergies", "medications", "notes"):
        bad(**{f: "...."})
        bad(**{f: "12345"})
    bad(notes="x" * 2001)
    bad(condition="bad\x07bell")


def test_age_is_never_taken_from_input(client):
    r = client.put("/api/patient", json=patient(age=-5)).json()
    assert r["age"] >= 0 and r["age"] == pr.age_from(date(1958, 3, 14))


def test_same_national_id_refused_for_two_patients(client, app_mod):
    with app_mod.lock:
        app_mod.db.execute("INSERT INTO devices (id, simulated) VALUES ('WB-02', 0)")
        app_mod.db.commit()
    assert client.put("/api/patient", json=patient()).status_code == 200
    r = client.put("/api/patient", params={"device": "WB-02"}, json=patient(name="Other Person"))
    assert r.status_code == 409
    assert client.put("/api/patient", json=patient(room="205")).status_code == 200   # same patient may be edited


def test_national_id_and_birth_date_not_sent_to_ai(client):
    client.put("/api/patient", json=patient())
    text = client.get("/api/ai/context?hours=6").json()["text"]
    assert "580312345" not in text and "1958-03-14" not in text


def test_notes_must_be_words(client):
    assert client.post("/api/patient/notes", json={"text": "!!!!"}).status_code == 400
    assert client.post("/api/patient/notes", json={"text": "2"}).status_code == 400
    assert client.post("/api/patient/notes", json={"text": "Ate breakfast"}).status_code == 200


def test_nurse_names_checked(client):
    base = {"username": "nurse.b", "password": "Ward2026a", "role": "nurse"}
    for name in ("<script>", "!!", "x"):
        assert client.post("/api/admin/users", json={**base, "display_name": name}).status_code == 400
    assert client.post("/api/admin/users", json={**base, "display_name": "Nurse 2 Huda"}).status_code == 200


def test_random_demo_patients_are_realistic_and_differ():
    runs = [simulator.make_patients(random.Random(i), TODAY) for i in range(200)]
    for run in runs:
        assert [d["id"] for d in run] == simulator.IDS
        assert len({d["patient"]["room"] for d in run}) == 4 and len({d["patient"]["name"] for d in run}) == 4
        for d, sc in zip(run, simulator.SCENARIOS):
            p = d["patient"]
            pr.validate(p, TODAY)
            assert sc["ages"][0] <= pr.age_from(date.fromisoformat(p["birth_date"]), TODAY) <= sc["ages"][1]
    assert len({r[0]["patient"]["name"] for r in runs}) > 10       # a new run gives new patients


def test_new_run_clears_old_demo_history(client, app_mod):
    client.post("/api/sim/start")
    client.post("/api/patient/notes", params={"device": "SIM-01"}, json={"text": "Old demo note"})
    client.post("/api/sim/stop")
    client.post("/api/sim/start")
    assert client.get("/api/patient/notes", params={"device": "SIM-01"}).json() == []
    client.post("/api/sim/stop")


def test_notification_log_covers_all_wristbands(client, app_mod):
    from test_devices import run_scenarios
    run_scenarios(app_mod, 160)                                       # SpO2 dip on SIM-02, fall on SIM-04
    app_mod.SIM.thread = type("Alive", (), {"is_alive": lambda self: True, "join": lambda self, timeout=None: None})()
    try:                                                              # pretend the simulation thread runs
        rows = client.get("/api/notifications").json()
    finally:
        app_mod.SIM.thread = None
    assert {"SIM-02", "SIM-04"} <= {r["device"] for r in rows}
    fall = next(r for r in rows if r["key"] == "fall")
    assert fall["name"] and fall["room"] and fall["simulated"] is True and fall["level"] == "critical"
    assert all(r["action"] != "info" for r in rows)
    assert all(r["device"] == "WB-01" for r in client.get("/api/notifications").json())   # demo stopped
