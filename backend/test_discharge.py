"""Patient data is linked to the National ID (CPR). Discharging a patient saves their log as PDF and CSV on the
laptop (exports/<CPR>/), keeps the data in the database under the CPR and frees the wristband for the next patient.
Run: python -m pytest backend -q"""
import csv
import io

from conftest import patient

OTHER = patient(name="Second Patient", national_id="700840211", birth_date="1970-08-28", room="207-B")


def vitals(**kw):
    p = {"kind": "vitals", "seq": 1, "hr": 77, "spo2": 98, "temp_c": 33.1, "battery_pct": 80, "battery_mv": 3950,
         "ir": 120000, "activity_mg": 3, "contact": True, "settling": False, "moving": False, "charging": False}
    p.update(kw)
    return p


def admit(client, rec=None, device="WB-01"):
    r = client.put("/api/patient", params={"device": device}, json=rec or patient())
    assert r.status_code == 200, r.text


def test_discharge_saves_pdf_and_csv_by_cpr(client, app_mod, tmp_path):
    admit(client)
    for hr in (70, 80, 90):
        client.post("/api/ingest", json=vitals(hr=hr))
    client.post("/api/patient/notes", json={"text": "Patient comfortable, slept well"})
    r = client.post("/api/patient/discharge")
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["national_id"] == "580312345" and out["readings"] == 3
    folder = tmp_path / "exports" / "580312345"
    assert (folder / out["pdf"]).read_bytes().startswith(b"%PDF")
    rows = list(csv.DictReader(io.StringIO((folder / out["csv"]).read_text(encoding="utf-8-sig"))))
    assert [x["hr_bpm"] for x in rows if x["type"] == "reading"] == ["70", "80", "90"]
    assert any(x["type"] == "care note" and "slept well" in x["text"] for x in rows)
    assert all(x["national_id"] == "580312345" for x in rows)
    # the wristband is free again, and the log is listed and can be downloaded
    assert client.get("/api/patient").json()["national_id"] is None
    logs = client.get("/api/discharges").json()
    assert logs[0]["national_id"] == "580312345" and logs[0]["name"] == "Test Patient"
    pdf = client.get(f"/api/discharges/{logs[0]['id']}/pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert client.get(f"/api/discharges/{logs[0]['id']}/csv").status_code == 200
    audit = [a["action"] for a in client.get("/api/admin/audit").json()]
    assert "patient discharged" in audit and "discharge log opened" in audit


def test_next_patient_starts_clean_and_old_data_stays_by_cpr(client, app_mod):
    admit(client)
    client.post("/api/ingest", json=vitals(hr=70))
    client.post("/api/patient/notes", json={"text": "First patient note"})
    client.post("/api/patient/discharge")
    admit(client, OTHER)
    assert client.get("/api/patient/notes").json() == []
    assert client.get("/api/history", params={"minutes": 60}).json()["points"] == []
    client.post("/api/ingest", json=vitals(hr=95))
    with app_mod.lock:
        by_cpr = dict(app_mod.db.execute("SELECT national_id, COUNT(*) FROM vitals GROUP BY national_id").fetchall())
    assert by_cpr == {"580312345": 1, "700840211": 1}


def test_returning_patient_sees_their_history(client):
    admit(client)
    client.post("/api/patient/notes", json={"text": "Note from the first stay"})
    client.post("/api/patient/discharge")
    client.post("/api/ingest", json=vitals(hw="BLE:FC:96:76:44:BB:C5"))          # first board = WB-01
    assert client.post("/api/ingest", json=vitals(hw="BLE:D1:22:33:44:55:66")).json()["device"] == "WB-02"
    admit(client, device="WB-02")                                               # same CPR, other wristband
    notes = client.get("/api/patient/notes", params={"device": "WB-02"}).json()
    assert [n["text"] for n in notes] == ["Note from the first stay"]


def test_discharge_needs_a_patient(client):
    r = client.post("/api/patient/discharge")
    assert r.status_code == 400


def test_discharge_closes_alerts_and_hides_them_from_notifications(client, app_mod):
    admit(client)
    client.post("/api/ingest", json={"kind": "event", "type": "fall", "seq": 2, "peak_g": 3.0})
    assert any(a["key"] == "fall" for a in client.get("/api/state").json()["alerts"])
    client.post("/api/patient/discharge")
    assert client.get("/api/state").json()["alerts"] == []
    assert not [n for n in client.get("/api/notifications").json() if n["key"] == "fall"]


def test_free_wristband_raises_no_alerts(client, app_mod):
    admit(client)
    client.post("/api/patient/discharge")
    client.post("/api/ingest", json={"kind": "event", "type": "fall", "seq": 2, "peak_g": 3.0})
    client.post("/api/ingest", json=vitals(contact=False, hr=None, spo2=None))
    with app_mod.lock:
        app_mod.rt("WB-01").engine.last_seen -= 60           # silent for a minute: no "no data" alert either
    st = client.get("/api/state").json()
    assert st["alerts"] == [] and st["ever_seen"]


def test_corrected_cpr_moves_this_stays_data(client, app_mod):
    admit(client)
    client.post("/api/ingest", json=vitals())
    admit(client, patient(national_id="580312346"))                 # typing mistake fixed
    with app_mod.lock:
        cprs = {r[0] for r in app_mod.db.execute("SELECT national_id FROM vitals")}
    assert cprs == {"580312346"}


def test_discharge_inputs_are_checked(client, raw_client):
    assert client.get("/api/discharges", params={"national_id": "12ab"}).status_code == 400
    assert client.get("/api/discharges/999/pdf").status_code == 404
    assert client.get("/api/discharges/1/exe").status_code == 422
    assert raw_client.post("/api/patient/discharge").status_code == 401
    assert raw_client.get("/api/discharges").status_code == 401
