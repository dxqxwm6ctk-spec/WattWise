"""Keys for the online copy: strangers must not post fake lab readings or switch the real lab relays."""

import pytest
from fastapi.testclient import TestClient

from backend import config, db


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(config, "DEVICE_KEY", "dev-123")
    monkeypatch.setattr(config, "CONTROL_KEY", "ctl-456")
    db.init_db()
    from backend.main import app
    return TestClient(app)


READING = {"site": "lab", "source": "device",
           "rooms": [{"room_id": "lab", "temp_c": 24.0, "light": 900, "occupied": True, "window_open": False}]}


def test_device_reading_needs_the_device_key(client):
    assert client.post("/api/readings", json=READING).status_code == 401
    assert client.post("/api/readings", json={**READING, "source": "simulator"}).status_code == 401
    assert client.post("/api/readings", json=READING, headers={"X-Device-Key": "wrong"}).status_code == 401
    assert client.post("/api/readings", json=READING, headers={"X-Device-Key": "dev-123"}).status_code == 200


def test_switching_the_real_lab_needs_the_control_key(client):
    url = "/api/sites/lab/devices/lamp/toggle"
    assert client.post(url, json={"on": False}).status_code == 401
    assert client.post("/api/sites/lab/estop", json={}).status_code == 401
    assert client.post(url, json={"on": False}, headers={"X-Control-Key": "ctl-456"}).status_code == 200


def test_reading_the_lab_and_the_simulated_sites_stay_open(client):
    assert client.get("/api/sites/lab/state").status_code == 200
    assert client.post("/api/sites/home/scenario", json={"name": "reset"}).status_code != 401


def test_no_keys_set_means_no_check(client, monkeypatch):
    monkeypatch.setattr(config, "DEVICE_KEY", "")
    monkeypatch.setattr(config, "CONTROL_KEY", "")
    assert client.post("/api/readings", json=READING).status_code == 200
    assert client.post("/api/sites/lab/devices/lamp/toggle", json={"on": False}).status_code != 401
