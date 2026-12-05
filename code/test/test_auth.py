"""Authentication: bootstrap admin, closed registration, sessions, roles, reviewer identity."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app import main
from backend.app.auth import AuthService, hash_password, verify_password
from backend.app.config import AppSettings
from backend.app.db import Database
from backend.app.replay import ReplayEngine


@pytest.fixture()
def secured(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    settings = AppSettings(
        state_dir=tmp_path,
        audit_log_path=tmp_path / "audit.jsonl",
        seeded_records_path=tmp_path / "records.jsonl",
        ground_truth_path=tmp_path / "gt.json",
        entities_path=tmp_path / "entities.json",
        dataset_meta_path=tmp_path / "meta.json",
        auth_enabled=True,
        allow_registration=False,
        password_iterations=2000,
    )
    db = Database(f"sqlite:///{(tmp_path / 'auth.db').as_posix()}")
    monkeypatch.setattr(main, "settings", settings)
    monkeypatch.setattr(main, "db", db)
    monkeypatch.setattr(main, "auth", AuthService(db, settings))
    monkeypatch.setattr(main.assistant, "db", db)
    monkeypatch.setattr(main, "engine", ReplayEngine(settings=settings, auto_load_store=False))
    return TestClient(main.app)


def test_password_hashing_roundtrip() -> None:
    encoded = hash_password("correct horse battery", 2000)
    assert encoded.startswith("pbkdf2_sha256$2000$")
    assert verify_password("correct horse battery", encoded)
    assert not verify_password("wrong password!!", encoded)
    assert not verify_password("anything", "garbage")
    # Salted: hashing the same password twice gives different encodings
    assert encoded != hash_password("correct horse battery", 2000)


def test_api_requires_session_and_first_user_becomes_admin(secured: TestClient) -> None:
    client = secured
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/state").status_code == 401
    assert client.get("/api/datasets").status_code == 401

    st = client.get("/api/auth/status").json()
    assert st["auth_enabled"] and st["bootstrap_required"] and st["registration_open"] and not st["authenticated"]

    # Weak password and bad username are rejected
    assert client.post("/api/auth/register", json={"username": "ad", "password": "longenough123"}).status_code == 400
    assert client.post("/api/auth/register", json={"username": "admin", "password": "short"}).status_code == 400

    r = client.post("/api/auth/register", json={"username": "admin", "password": "admin-password-1"})
    assert r.status_code == 200, r.text
    assert r.json()["user"] == {"username": "admin", "role": "admin"}
    assert "trace_session" in r.cookies or client.cookies.get("trace_session")
    assert client.get("/api/state").status_code == 200

    # Registration is now closed for anonymous visitors...
    anon = TestClient(main.app)
    assert anon.post("/api/auth/register", json={"username": "mallory", "password": "mallory-pass-1"}).status_code == 403
    # ...but the admin can create an analyst account
    r = client.post("/api/auth/register", json={"username": "analyst1", "password": "analyst-pass-1"})
    assert r.status_code == 200 and r.json()["user"]["role"] == "analyst"
    assert client.post("/api/auth/register", json={"username": "ANALYST1", "password": "analyst-pass-1"}).status_code == 409


def test_login_bearer_roles_reviewer_identity_and_logout(secured: TestClient) -> None:
    client = secured
    client.post("/api/auth/register", json={"username": "admin", "password": "admin-password-1"})
    client.post("/api/auth/register", json={"username": "analyst1", "password": "analyst-pass-1"})

    api = TestClient(main.app)
    assert api.post("/api/auth/login", json={"username": "analyst1", "password": "nope-nope-nope"}).status_code == 401
    assert api.post("/api/auth/login", json={"username": "ghost", "password": "nope-nope-nope"}).status_code == 401
    tok = api.post("/api/auth/login", json={"username": "analyst1", "password": "analyst-pass-1"}).json()["token"]
    api.cookies.clear()
    headers = {"Authorization": f"Bearer {tok}"}
    assert api.get("/api/auth/me", headers=headers).json()["user"] == {"username": "analyst1", "role": "analyst"}

    # Analysts cannot change the assistant configuration
    assert api.put("/api/assistant/config", json={"temperature": 0.5}, headers=headers).status_code == 403
    assert api.get("/api/assistant/config", headers=headers).status_code == 200

    # Reviewer identity comes from the session, not from the request body
    seed = {
        "records": [
            {"id": f"INC-{i}", "type": t, "day": i, "text": "settlement batch reconciliation failure", "severity": 4, "app": "APP-X", "control": "CTL-X"}
            for i, t in enumerate(["incident", "kri", "control_failure", "issue"], start=1)
        ]
    }
    assert api.post("/api/seed", json=seed, headers=headers).status_code == 200
    state = api.post("/api/replay/run-all", headers=headers).json()
    target = next((i for i in state["insights"] if i["status"] != "none"), state["insights"][0] if state["insights"] else None)
    if target:
        r = api.post(f"/api/insights/{target['id']}/review", json={"decision": "monitoring", "reviewer": "someone_else"}, headers=headers)
        assert r.status_code == 200
        journal = api.get("/api/reviews", headers=headers).json()["reviews"]
        assert journal[-1]["reviewer"] == "analyst1"

    audit = api.get("/api/audit", headers=headers, params={"limit": 500}).json()
    assert audit["verification"]["valid"]

    assert api.post("/api/auth/logout", headers=headers).status_code == 200
    assert api.get("/api/state", headers=headers).status_code == 401


def test_bootstrap_admin_from_environment(tmp_path: Path) -> None:
    settings = AppSettings(state_dir=tmp_path, auth_enabled=True, password_iterations=2000, admin_username="ops", admin_password="ops-password-1")
    db = Database(f"sqlite:///{(tmp_path / 'boot.db').as_posix()}")
    svc = AuthService(db, settings)
    svc.ensure_bootstrap_admin()
    svc.ensure_bootstrap_admin()  # idempotent
    assert svc.user_count() == 1
    token, principal, _ = svc.login("ops", "ops-password-1")
    assert principal.is_admin and svc.resolve(token) == principal
    svc.logout(token)
    assert svc.resolve(token) is None
