"""Tests for several real wristbands: each board is recognised by its hardware identity (Bluetooth address or
USB serial number) and a new board registers itself, so a nurse only opens it and adds the patient.
Also tests the gateway's claim files, which stop two gateway workers from taking the same board.
Run: python -m pytest backend -q"""
import sys
import time
from pathlib import Path

import pytest

from conftest import patient

BOARD_1 = "BLE:FC:96:76:44:BB:C5"
BOARD_2 = "BLE:D1:22:33:44:55:66"


def vitals(**kw):
    p = {"kind": "vitals", "seq": 1, "hr": 77, "spo2": 98, "temp_c": 33.1, "battery_pct": 80,
         "battery_mv": 3950, "ir": 120000, "activity_mg": 3, "contact": True, "settling": False,
         "moving": False, "charging": False}
    p.update(kw)
    return p


def ids(client):
    return [d["id"] for d in client.get("/api/devices").json()["devices"]]


def test_first_board_keeps_wb01_and_its_history(client):
    client.post("/api/ingest", json=vitals())                        # old gateway: no identity -> WB-01
    r = client.post("/api/ingest", json=vitals(hw=BOARD_1)).json()
    assert r["device"] == "WB-01" and ids(client) == ["WB-01"]
    assert client.post("/api/ingest", json=vitals(hw=BOARD_1)).json()["device"] == "WB-01"


def test_second_board_registers_itself(client):
    client.post("/api/ingest", json=vitals(hw=BOARD_1))
    r = client.post("/api/ingest", json=vitals(hw=BOARD_2, hr=90)).json()
    assert r["device"] == "WB-02"
    devs = {d["id"]: d for d in client.get("/api/devices").json()["devices"]}
    assert set(devs) == {"WB-01", "WB-02"} and devs["WB-02"]["simulated"] is False
    assert devs["WB-02"]["name"] is None and devs["WB-02"]["hr"] == 90 and devs["WB-02"]["online"]
    # the same board is recognised again, its data stays separate
    assert client.post("/api/ingest", json=vitals(hw=BOARD_2)).json()["device"] == "WB-02"
    assert client.get("/api/state", params={"device": "WB-01"}).json()["latest"]["hr"] == 77
    # the nurse sees it in the notification log and adds the patient right away (no administrator needed)
    log = client.get("/api/notifications").json()
    assert any(n["key"] == "registered" and n["device"] == "WB-02" for n in log)
    assert client.put("/api/patient", params={"device": "WB-02"}, json=patient(national_id="580312346")).status_code == 200
    audit = [(a["username"], a["action"]) for a in client.get("/api/admin/audit").json()]
    assert ("gateway", "wristband registered") in audit


def test_numbering_continues(client):
    for i in range(4):
        client.post("/api/ingest", json=vitals(hw=f"BLE:AA:BB:CC:DD:EE:0{i}"))
    assert ids(client) == ["WB-01", "WB-02", "WB-03", "WB-04"]


def test_usb_identity_and_events(client):
    client.post("/api/ingest", json=vitals(hw=BOARD_1))
    ev = {"kind": "event", "type": "fall", "seq": 3, "peak_g": 3.0, "uptime_ms": 5000, "hw": "USB:A1B2C3D4E5F60718"}
    assert client.post("/api/ingest", json=ev).json()["device"] == "WB-02"


@pytest.mark.parametrize("hw", ["", "BLE:", "WIFI:FC:96", "BLE:<script>", "BLE:" + "A" * 60, 12345, "ble:fc:96:76"])
def test_bad_identities_refused(client, hw):
    r = client.post("/api/ingest", json=vitals(hw=hw))
    assert r.status_code == 400 and ids(client) == ["WB-01"]


def test_invalid_packet_registers_nothing(client):
    client.post("/api/ingest", json=vitals(hw=BOARD_1))
    assert client.post("/api/ingest", json=vitals(hw=BOARD_2, hr=999)).status_code == 422
    assert ids(client) == ["WB-01"]


def test_registration_needs_the_ingest_token(raw_client, client):
    assert raw_client.post("/api/ingest", json=vitals(hw=BOARD_2)).status_code in (401, 403)
    assert ids(client) == ["WB-01"]


def test_registration_limit(client, app_mod, monkeypatch):
    monkeypatch.setattr(app_mod, "MAX_REAL_DEVICES", 2)
    client.post("/api/ingest", json=vitals(hw=BOARD_1))
    client.post("/api/ingest", json=vitals(hw=BOARD_2))
    assert client.post("/api/ingest", json=vitals(hw="BLE:00:11:22:33:44:55")).status_code == 429
    assert client.post("/api/ingest", json=vitals(hw=BOARD_2)).status_code == 200     # known boards still work


def test_gateway_claims(tmp_path, monkeypatch):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gateway"))
    import gateway
    monkeypatch.setattr(gateway, "CLAIMS", tmp_path / "claims")
    addr = "FC:96:76:44:BB:C5"
    assert gateway.try_claim(addr) and gateway.claimed(addr)
    assert not gateway.try_claim(addr)                     # a second worker cannot take the same board
    old = time.time() - gateway.CLAIM_STALE_S - 1
    import os
    os.utime(gateway._claim_path(addr), (old, old))        # the first worker died without releasing
    assert not gateway.claimed(addr) and gateway.try_claim(addr)
    gateway.release_claim(addr)
    assert not gateway.claimed(addr)
    msg = {"kind": "event", "type": "fall", "peak_g": 3.0}
    gateway.handle(msg, gateway.Forwarder(None), "BLE:" + addr)
    assert msg["hw"] == "BLE:" + addr
