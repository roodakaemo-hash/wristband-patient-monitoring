"""Security tests: invalid input and requests that could be used for a breach.
Run: python -m pytest backend -q"""
from conftest import patient
import json

import pytest


def vitals(**kw):
    p = {"kind": "vitals", "seq": 1, "hr": 77, "spo2": 98, "temp_c": 33.1, "battery_pct": 80,
         "battery_mv": 3950, "ir": 120000, "activity_mg": 3, "contact": True, "settling": False,
         "moving": False, "charging": False}
    p.update(kw)
    return p


# ---------- who may send data ----------
def test_ingest_needs_the_token(raw_client, client):
    assert raw_client.post("/api/ingest", json=vitals()).status_code == 401
    assert raw_client.post("/api/ingest", json=vitals(), headers={"X-Wristband-Token": "guess"}).status_code == 401
    assert client.post("/api/ingest", json=vitals()).status_code == 200


def test_token_file_is_created_and_long(app_mod):
    import security
    assert len(app_mod.INGEST_TOKEN) == 64 and security.TOKEN_FILE.read_text().strip() == app_mod.INGEST_TOKEN


@pytest.mark.parametrize("host", ["evil.example", "attacker.com:8000", "192.168.1.5:8000", ""])
def test_wrong_host_refused_dns_rebinding(client, host):
    r = client.get("/api/patient", headers={"Host": host})
    assert r.status_code == 400


@pytest.mark.parametrize("host", ["127.0.0.1:8000", "localhost:8000", "[::1]:8000"])
def test_local_hosts_allowed(client, host):
    assert client.get("/api/state", headers={"Host": host}).status_code == 200


def test_cross_site_requests_refused(client):
    # a hidden page on another web site trying to silence a critical alert or change the record
    for h in ({"Origin": "https://evil.example"}, {"Origin": "null"}, {"Sec-Fetch-Site": "cross-site"},
              {"Origin": "http://localhost.evil.example:8000"}):
        assert client.post("/api/alerts/offline/ack", headers=h).status_code == 403
        assert client.put("/api/patient", json=patient(), headers=h).status_code == 403
        assert client.post("/api/ingest", json=vitals(), headers=h).status_code == 403
    # the dashboard itself (same origin) is fine
    ok = {"Origin": "http://127.0.0.1:8000", "Sec-Fetch-Site": "same-origin"}
    assert client.put("/api/patient", json=patient(), headers=ok).status_code == 200


def test_only_json_bodies(client):
    # a plain HTML form can send these types to another site without a permission check
    for ctype in ("text/plain", "application/x-www-form-urlencoded", "multipart/form-data; boundary=x"):
        r = client.post("/api/patient/notes", content=json.dumps({"text": "hi"}), headers={"Content-Type": ctype})
        assert r.status_code == 415, ctype


def test_body_size_limit(client):
    r = client.post("/api/patient/notes", content=b'{"text": "' + b"a" * 70000 + b'"}',
                    headers={"Content-Type": "application/json"})
    assert r.status_code == 413


# ---------- invalid sensor packets ----------
@pytest.mark.parametrize("bad", [
    {"hr": "abc"}, {"hr": 999}, {"hr": -5}, {"hr": 77.5}, {"spo2": 101}, {"temp_c": "hot"},
    {"temp_c": 1e9}, {"battery_pct": 150}, {"ir": -1}, {"activity_mg": 10**9}, {"contact": "yes"},
    {"contact": 1}, {"seq": "1"}, {"hr": [1, 2]}, {"hr": {"$gt": 0}},
])
def test_bad_vitals_refused(client, bad):
    r = client.post("/api/ingest", json=vitals(**bad))
    assert r.status_code == 422
    assert client.get("/api/state").json()["latest"] == {}          # nothing stored, nothing crashed


def test_nan_and_infinity_refused(client):
    for word in ("NaN", "Infinity", "-Infinity"):
        body = json.dumps(vitals()).replace('"temp_c": 33.1', f'"temp_c": {word}')
        r = client.post("/api/ingest", content=body, headers={"Content-Type": "application/json"})
        assert r.status_code == 422, word


def test_unknown_fields_are_dropped(client):
    client.post("/api/ingest", json=vitals(evil="<script>alert(1)</script>", message="x" * 5000))
    latest = client.get("/api/state").json()["latest"]
    assert "evil" not in latest and "message" not in latest and latest["hr"] == 77


@pytest.mark.parametrize("bad", [
    {"type": "fall", "peak_g": "big"}, {"type": "fall", "peak_g": 1e6}, {"type": "<b>fall</b>"},
    {"type": "fall; DROP TABLE events"}, {"type": "fall", "peak_g": -1},
])
def test_bad_events_refused(client, bad):
    r = client.post("/api/ingest", json={"kind": "event", "seq": 1, "uptime_ms": 0, **bad})
    assert r.status_code == 422


def test_unknown_kind_and_non_object(client):
    assert client.post("/api/ingest", json={"kind": "shell"}).status_code == 400
    assert client.post("/api/ingest", json=[1, 2, 3]).status_code == 422
    assert client.post("/api/ingest", content=b"{not json", headers={"Content-Type": "application/json"}).status_code == 422


# ---------- patient record and notes ----------
def test_patient_rejects_wrong_types_and_long_text(client):
    assert client.put("/api/patient", json=patient(name=["a"])).status_code == 400
    assert client.put("/api/patient", json=patient(name={"x": 1})).status_code == 400
    assert client.put("/api/patient", json=patient(birth_date=True)).status_code == 400
    assert client.put("/api/patient", json=patient(birth_date=19580314)).status_code == 400
    assert client.put("/api/patient", json=patient()).status_code == 200
    assert client.put("/api/patient", json=patient(name="x" * 81)).status_code == 400
    assert client.put("/api/patient", json=patient(sex="Robot")).status_code == 400
    assert client.put("/api/patient", json=patient(name="A\x00B")).status_code == 400
    assert client.put("/api/patient", json=patient(is_admin=True)).status_code == 400


def test_patient_text_is_stored_as_plain_text(client):
    # HTML / SQL text is just text: stored as typed, the dashboard shows it with textContent
    text = "<img src=x onerror=alert(1)>'; DROP TABLE patient; --"
    assert client.put("/api/patient", json=patient(name=text)).status_code == 400     # not a person's name
    assert client.put("/api/patient", json=patient(notes=text)).status_code == 200    # free text: stored as typed
    assert client.get("/api/patient").json()["notes"] == text
    assert client.get("/api/patient/notes").status_code == 200          # tables still there


def test_notes_validation(client):
    assert client.post("/api/patient/notes", json={"text": 123}).status_code == 400
    assert client.post("/api/patient/notes", json={"text": "x" * 4001}).status_code == 400
    assert client.post("/api/patient/notes", json={"text": "bad\x07bell"}).status_code == 400
    # a typed author is ignored: the note is signed with the logged-in user's name
    assert client.post("/api/patient/notes", json={"text": "line 1\nline 2", "author": "Someone Else"}).status_code == 200
    assert client.get("/api/patient/notes").json()[0]["author"] == "Admin One"


# ---------- other endpoints ----------
def test_ack_key_is_checked(client):
    assert client.post("/api/alerts/..%2F..%2Fetc/ack").status_code in (404, 405)   # never reaches the engine
    assert client.post("/api/alerts/" + "a" * 100 + "/ack").status_code == 404
    assert client.post("/api/alerts/Fall%21/ack").status_code == 404


def test_query_parameters_are_clamped(client):
    assert client.get("/api/history?minutes=nan").status_code == 200
    assert client.get("/api/history?minutes=-5").json()["bucket_s"] >= 1
    assert client.get("/api/history?minutes=abc").status_code == 422
    assert client.get("/api/events?limit=999999").status_code == 200
    assert client.get("/api/ai/context?hours=inf").status_code == 200


def test_ai_review_input_and_rate_limit(client, monkeypatch, app_mod):
    assert client.post("/api/ai/review", json={"hours": "6; rm -rf"}).status_code == 400
    assert client.post("/api/ai/review", json={"hours": True}).status_code == 400
    monkeypatch.setattr(app_mod.ai, "generate_review", lambda ctx: ("Overview: ok.", "test-model"))
    assert client.post("/api/ai/review", json={"hours": 6}).status_code == 200
    r = client.post("/api/ai/review", json={"hours": 6})              # straight after: refused
    assert r.status_code == 429 and "wait" in r.json()["detail"]


def test_security_headers_and_no_cache(client):
    r = client.get("/api/patient")
    assert r.headers["Cache-Control"] == "no-store"
    assert "frame-ancestors 'none'" in r.headers["Content-Security-Policy"]
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "DENY"
    page = client.get("/")
    assert page.status_code == 200 and "script-src 'self'" in page.headers["Content-Security-Policy"]
    assert page.headers["Cache-Control"] == "no-cache"


def test_api_docs_are_hidden(client):
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404
