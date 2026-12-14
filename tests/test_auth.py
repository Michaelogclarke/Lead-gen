import base64

import pytest
from fastapi.testclient import TestClient

from leadgen.web import app as web
from leadgen.web import auth


def basic(password: str) -> dict:
    return {"Authorization": "Basic " + base64.b64encode(f"me:{password}".encode()).decode()}


@pytest.fixture
def client():
    return TestClient(web.app)


def test_open_when_nothing_configured(client, monkeypatch):
    monkeypatch.delenv("DASHBOARD_PASSWORD", raising=False)
    monkeypatch.delenv("CAPTURE_KEY", raising=False)
    assert client.get("/").status_code == 200
    assert client.get("/api/ping").json() == {"ok": True, "key_ok": None}


def test_dashboard_password(client, monkeypatch):
    monkeypatch.setenv("DASHBOARD_PASSWORD", "s3cret")
    r = client.get("/")
    assert r.status_code == 401 and "Basic" in r.headers["www-authenticate"]
    assert client.get("/", headers=basic("wrong")).status_code == 401
    assert client.get("/", headers=basic("s3cret")).status_code == 200
    assert client.get("/api/ping").status_code == 200  # health check stays open


def test_capture_key(client, monkeypatch):
    monkeypatch.setenv("CAPTURE_KEY", "k-123")
    body = {"author": "", "post_text": ""}
    assert client.post("/api/capture", json=body).status_code == 401
    assert client.post("/api/capture", json=body, headers={"X-Capture-Key": "nope"}).status_code == 401
    ok = client.post("/api/capture", json=body, headers={"X-Capture-Key": "k-123"})
    assert ok.status_code == 200 and ok.json()["error"] == "nothing captured"
    assert client.get("/api/ping", headers={"X-Capture-Key": "k-123"}).json()["key_ok"] is True
    assert client.get("/api/ping", headers={"X-Capture-Key": "x"}).json()["key_ok"] is False
    assert client.post("/api/nightly").status_code == 401


def test_cors_preflight_not_blocked(client, monkeypatch):
    monkeypatch.setenv("CAPTURE_KEY", "k-123")
    r = client.options("/api/capture", headers={
        "Origin": "chrome-extension://abc", "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type,x-capture-key"})
    assert r.status_code == 200


def test_render_refuses_to_start_unprotected(monkeypatch):
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.delenv("DASHBOARD_PASSWORD", raising=False)
    monkeypatch.setenv("CAPTURE_KEY", "k")
    with pytest.raises(RuntimeError, match="DASHBOARD_PASSWORD"):
        auth.check_config()
    monkeypatch.setenv("DASHBOARD_PASSWORD", "p")
    auth.check_config()


def test_nightly_trigger_runs_once(client, monkeypatch):
    import threading
    started = threading.Event()
    release = threading.Event()

    def slow_nightly():
        started.set()
        release.wait(5)

    monkeypatch.setattr(web.discovery, "nightly", slow_nightly)
    monkeypatch.delenv("CAPTURE_KEY", raising=False)
    assert client.post("/api/nightly").json()["started"] is True
    started.wait(5)
    assert client.post("/api/nightly").json()["started"] is False
    release.set()
