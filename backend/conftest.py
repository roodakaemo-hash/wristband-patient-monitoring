"""Shared test setup: the backend app on a temporary database, temporary ingest token and no AI key.
Passwords use 1,000 PBKDF2 iterations in tests (310,000 in real use) so the tests stay fast."""
import importlib
import sys

import pytest

import ai

ADMIN = {"username": "admin1", "display_name": "Admin One", "password": "Secret123"}
# A complete, realistic patient record (name, birth date, sex, room and status are required).
PATIENT = {"name": "Test Patient", "national_id": "580312345", "birth_date": "1958-03-14", "sex": "Male", "room": "204-A",
           "condition": "COPD", "status": "Stable"}


def patient(**kw):
    return {**PATIENT, **kw}
MODULES = ("app", "security", "auth", "discharge")


def _fresh_app(tmp_path, monkeypatch):
    monkeypatch.setenv("WRISTBAND_DB", str(tmp_path / "test.db"))
    monkeypatch.setenv("WRISTBAND_EXPORTS", str(tmp_path / "exports"))      # discharge logs never go to backend/
    monkeypatch.setenv("WRISTBAND_TOKEN_FILE", str(tmp_path / "token.txt"))
    monkeypatch.setenv("WRISTBAND_PBKDF2_ITERS", "1000")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(ai, "SECRETS", tmp_path / "none.env")
    for m in MODULES:
        sys.modules.pop(m, None)
    return importlib.import_module("app")


@pytest.fixture
def app_mod(tmp_path, monkeypatch):
    mod = _fresh_app(tmp_path, monkeypatch)
    yield mod
    mod.db.close()
    for m in MODULES:
        sys.modules.pop(m, None)


def _client(app_mod, token=True):
    from fastapi.testclient import TestClient
    headers = {"X-Wristband-Token": app_mod.INGEST_TOKEN} if token else {}
    return TestClient(app_mod.app, base_url="http://127.0.0.1:8000", headers=headers)


@pytest.fixture
def client(app_mod):
    """Signed in as the first admin (made like tools/manage_users.py does), with the ingest token."""
    app_mod.AUTH.create_user(ADMIN["username"], ADMIN["display_name"], ADMIN["password"], "admin", by="laptop")
    with _client(app_mod) as c:
        r = c.post("/api/auth/login", json={"username": ADMIN["username"], "password": ADMIN["password"]})
        assert r.status_code == 200
        yield c


@pytest.fixture
def raw_client(app_mod):
    """Not signed in and no ingest token: an outsider."""
    with _client(app_mod, token=False) as c:
        yield c


@pytest.fixture
def make_client(app_mod):
    """Factory for extra browsers: make_client() -> a fresh, signed-out client."""
    made = []

    def make():
        c = _client(app_mod, token=False)
        c.__enter__()
        made.append(c)
        return c
    yield make
    for c in made:
        c.__exit__(None, None, None)
