"""Tests for login, logout, roles, admin user management and the audit log.
Run: python -m pytest backend -q"""
from conftest import patient
import time

import pytest

import conftest

NURSE = {"username": "nurse.a", "display_name": "Nurse A", "password": "Ward2026a", "role": "nurse"}


def login(c, username, password):
    return c.post("/api/auth/login", json={"username": username, "password": password})


# ---------- passwords ----------
def test_password_hash_is_salted_and_verifies():
    import auth
    h1, h2 = auth.hash_password("Secret123"), auth.hash_password("Secret123")
    assert h1 != h2 and h1.startswith("pbkdf2_sha256$")              # random salt
    assert auth.verify_password("Secret123", h1) and not auth.verify_password("secret123", h1)
    assert not auth.verify_password("x", "garbage")


def test_password_not_stored_in_plain_text(client, app_mod):
    rows = app_mod.db.execute("SELECT pw_hash FROM users").fetchall()
    assert all("Secret123" not in r[0] for r in rows)
    tokens = app_mod.db.execute("SELECT token_hash FROM sessions").fetchall()
    cookie = client.cookies.get("wb_session")
    assert cookie and all(cookie not in r[0] for r in tokens)        # only the SHA-256 is stored


# ---------- closed system: no sign-up ----------
def test_no_way_to_create_an_account_without_admin(raw_client, app_mod):
    # even on a brand-new system with no accounts, the website offers no sign-up or setup
    assert app_mod.AUTH.needs_setup()
    new = {"username": "hacker", "display_name": "H", "password": "Hack1234", "role": "admin"}
    for path in ("/api/auth/setup", "/api/auth/register", "/api/auth/signup", "/api/admin/users"):
        assert raw_client.post(path, json=new).status_code in (401, 404, 405)
    assert app_mod.AUTH.needs_setup()                                  # still no accounts


def test_nurse_cannot_create_accounts(client, make_client):
    client.post("/api/admin/users", json=NURSE)
    nurse = make_client()
    login(nurse, "nurse.a", "Ward2026a")
    r = nurse.post("/api/admin/users", json={**NURSE, "username": "friend", "role": "nurse"})
    assert r.status_code == 403


# ---------- everything needs a login ----------
@pytest.mark.parametrize("path", ["/api/state", "/api/history", "/api/events", "/api/patient",
                                  "/api/patient/notes", "/api/ai/status", "/api/ai/reviews",
                                  "/api/ai/context", "/api/auth/me", "/api/admin/users", "/api/admin/audit"])
def test_api_needs_login(raw_client, path):
    assert raw_client.get(path).status_code == 401


def test_writes_need_login(raw_client):
    assert raw_client.put("/api/patient", json={"name": "X"}).status_code == 401
    assert raw_client.post("/api/patient/notes", json={"text": "X"}).status_code == 401
    assert raw_client.post("/api/alerts/fall/ack").status_code == 401
    assert raw_client.post("/api/ai/review", json={"hours": 6}).status_code == 401


def test_dashboard_files_still_load(raw_client):
    # the pages hold no patient data; the data comes from the protected API
    for page in ("/", "/login.html", "/login.js", "/style.css"):
        assert raw_client.get(page).status_code == 200


# ---------- login / logout ----------
def test_login_logout_flow(client, make_client):
    assert client.get("/api/auth/me").json()["role"] == "admin"
    assert client.post("/api/admin/users", json=NURSE).status_code == 200
    nurse = make_client()
    assert login(nurse, "nurse.a", "wrong-pass1").status_code == 401
    r = login(nurse, "NURSE.A", "Ward2026a")                          # username is not case sensitive
    assert r.status_code == 200 and r.json()["role"] == "nurse"
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert nurse.get("/api/state").status_code == 200
    assert nurse.post("/api/auth/logout").status_code == 200
    assert nurse.get("/api/state").status_code == 401                 # session gone


def test_wrong_username_and_wrong_password_look_the_same(client, make_client):
    c = make_client()
    a, b = login(c, "nobody", "Secret123"), login(c, "admin1", "Wrong1234")
    assert a.status_code == b.status_code == 401 and a.json() == b.json()


def test_lockout_after_five_wrong_passwords(client, make_client):
    c = make_client()
    for _ in range(5):
        assert login(c, "admin1", "Wrong1234").status_code == 401
    r = login(c, "admin1", "Secret123")                                # even the right password
    assert r.status_code == 429 and "Try again" in r.json()["detail"]


def test_session_expires_when_idle(client, app_mod):
    app_mod.db.execute("UPDATE sessions SET last_seen = ?", (time.time() - 3 * 3600,))
    app_mod.db.commit()
    assert client.get("/api/state").status_code == 401


def test_forged_or_huge_cookie_refused(raw_client):
    raw_client.cookies.set("wb_session", "made-up-token")
    assert raw_client.get("/api/state").status_code == 401
    raw_client.cookies.set("wb_session", "x" * 5000)
    assert raw_client.get("/api/state").status_code == 401


# ---------- roles ----------
def test_nurse_cannot_use_admin_endpoints(client, make_client):
    client.post("/api/admin/users", json=NURSE)
    nurse = make_client()
    login(nurse, "nurse.a", "Ward2026a")
    assert nurse.get("/api/admin/users").status_code == 403
    assert nurse.get("/api/admin/audit").status_code == 403
    assert nurse.post("/api/admin/users", json={**NURSE, "username": "x.y", "role": "admin"}).status_code == 403
    assert nurse.put("/api/admin/users/1", json={"role": "nurse"}).status_code == 403
    # but can do the ward work
    assert nurse.post("/api/patient/notes", json={"text": "Comfortable"}).status_code == 200
    assert nurse.get("/api/patient/notes").json()[0]["author"] == "Nurse A"


def test_admin_manages_users(client, make_client):
    uid = client.post("/api/admin/users", json=NURSE).json()["id"]
    assert client.post("/api/admin/users", json=NURSE).status_code == 409             # duplicate
    assert client.post("/api/admin/users", json={**NURSE, "username": "a b"}).status_code == 400
    assert client.post("/api/admin/users", json={**NURSE, "username": "n2", "role": "root"}).status_code == 403
    assert client.post("/api/admin/users", json={**NURSE, "username": "n3", "password": "12345678"}).status_code == 400
    nurse = make_client()
    login(nurse, "nurse.a", "Ward2026a")
    # disabling logs the user out at once and blocks new logins
    assert client.put(f"/api/admin/users/{uid}", json={"active": False}).status_code == 200
    assert nurse.get("/api/state").status_code == 401
    assert login(nurse, "nurse.a", "Ward2026a").status_code == 401
    # re-enable + password reset
    client.put(f"/api/admin/users/{uid}", json={"active": True, "password": "NewPass99"})
    assert login(nurse, "nurse.a", "NewPass99").status_code == 200
    assert client.put(f"/api/admin/users/{uid}", json={"is_admin": True}).status_code == 400
    assert client.put("/api/admin/users/999", json={"role": "nurse"}).status_code == 404


def test_last_admin_cannot_be_removed_even_on_the_host(app_mod):
    import auth
    app_mod.AUTH.create_user("boss", "Boss", "Secret123", "admin", by="laptop")
    uid = app_mod.AUTH.list_users()[0]["id"]
    host = {"id": -1, "username": "host computer"}
    with pytest.raises(auth.AuthError) as e:
        app_mod.AUTH.update_user(uid, {"active": False}, host, host=True)
    assert "At least one active admin" in e.value.detail


# ---------- passwords: nobody changes their own on the website ----------
def test_no_self_service_password_change(client, make_client):
    client.post("/api/admin/users", json=NURSE)
    nurse = make_client()
    login(nurse, "nurse.a", "Ward2026a")
    for c, old in ((client, "Secret123"), (nurse, "Ward2026a")):
        r = c.post("/api/auth/password", json={"current": old, "new": "Changed99"})
        assert r.status_code in (404, 405)                           # the endpoint does not exist
    assert login(make_client(), "nurse.a", "Ward2026a").status_code == 200   # unchanged


def test_admin_accounts_are_host_only_on_the_website(client, app_mod):
    me = client.get("/api/auth/me").json()
    app_mod.AUTH.create_user("admin2", "Second Admin", "Secret123", "admin", by="laptop")
    other = next(u for u in client.get("/api/admin/users").json() if u["username"] == "admin2")
    for target in (me, other):                                        # own account and another admin
        for change in ({"password": "Hacked123"}, {"active": False}, {"role": "nurse"}, {"display_name": "Xavier Admin"}):
            r = client.put(f"/api/admin/users/{target['id']}", json=change)
            assert r.status_code == 403 and "host computer" in r.json()["detail"], change
    # no new admins and no promotions from the website
    assert client.post("/api/admin/users", json={**NURSE, "role": "admin"}).status_code == 403
    nid = client.post("/api/admin/users", json=NURSE).json()["id"]
    assert client.put(f"/api/admin/users/{nid}", json={"role": "admin"}).status_code == 403
    assert login(client, "admin1", "Secret123").status_code == 200   # admin password untouched


def test_host_tool_can_change_an_admin_password(app_mod):
    app_mod.AUTH.create_user("boss", "Boss", "Secret123", "admin", by="laptop")
    uid = next(u["id"] for u in app_mod.AUTH.list_users() if u["username"] == "boss")
    app_mod.AUTH.update_user(uid, {"password": "NewHost77"}, {"id": -1, "username": "host computer"}, host=True)
    token, user = app_mod.AUTH.login("boss", "NewHost77")
    assert user["role"] == "admin"


# ---------- accountability ----------
def test_audit_log_records_who_did_what(client, make_client):
    client.post("/api/admin/users", json=NURSE)
    login(make_client(), "nurse.a", "bad-pass99")
    client.put("/api/patient", json=patient())
    actions = [(r["username"], r["action"]) for r in client.get("/api/admin/audit").json()]
    assert ("admin1", "login") in actions and ("admin1", "user created") in actions
    assert ("nurse.a", "login failed") in actions and ("admin1", "patient admitted") in actions


def test_ack_records_who(client, app_mod):
    client.put("/api/patient", json=patient())                  # alerts need a patient on the wristband
    client.post("/api/ingest", json={"kind": "event", "type": "fall", "seq": 1, "peak_g": 3.0, "uptime_ms": 0})
    assert client.post("/api/alerts/fall/ack").status_code == 200
    notes = [e["note"] for e in client.get("/api/events").json()]
    assert "acknowledged by Admin One" in notes
