"""Schedules survive a server restart on a host with no permanent disk (Render free plan).

The backup database is replaced here by a dict, so no internet is used.
"""

import time

import pytest

from backend import actions, backup, config, db, schedules


class FakeStore:
    """Stands in for the Supabase table: site -> data."""

    def __init__(self):
        self.rows: dict[str, dict] = {}
        self.down = False
        self.writes = 0

    def request(self, method, path, body=None, prefer=None):
        if self.down:
            raise OSError("no internet")
        if method == "GET":
            return [{"site": s, "data": d} for s, d in self.rows.items()]
        for row in body:
            self.rows[row["site"]] = row["data"]
        self.writes += 1
        return None


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://example.invalid")
    monkeypatch.setenv("SUPABASE_KEY", "test-key")
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "first.db")
    monkeypatch.setattr(backup, "_last_sent", {})
    monkeypatch.setattr(backup, "_restored", False)
    fake = FakeStore()
    monkeypatch.setattr(backup, "_request", fake.request)
    db.init_db()
    return fake


def restart(tmp_path, monkeypatch, name):
    """Like a Render redeploy: a brand-new empty database file, and a fresh process."""
    monkeypatch.setattr(config, "DB_PATH", tmp_path / name)
    monkeypatch.setattr(backup, "_last_sent", {})
    monkeypatch.setattr(backup, "_restored", False)
    db.init_db()
    return backup.restore()


def lab_schedules():
    with db.connect() as conn:
        return schedules.listing(conn, "lab")["schedules"]


def test_schedule_comes_back_after_restart(store, tmp_path, monkeypatch):
    with db.connect() as conn:
        schedules.add_schedule(conn, "lab", "lamp", "18:00", "23:00", days=[0, 1, 2, 3, 4])
    backup.push_changes()
    assert store.rows["lab"]["schedules"][0]["on_time"] == "18:00"

    assert restart(tmp_path, monkeypatch, "second.db") == 1
    got = lab_schedules()
    assert [(s["device_id"], s["on_time"], s["off_time"], s["days"]) for s in got] == [
        ("lamp", "18:00", "23:00", "01234")]


def test_deleting_and_pausing_are_backed_up_too(store, tmp_path, monkeypatch):
    with db.connect() as conn:
        a = schedules.add_schedule(conn, "lab", "lamp", "18:00", "23:00")["id"]
        b = schedules.add_schedule(conn, "lab", "fan", "13:00", "15:00")["id"]
    backup.push_changes()
    with db.connect() as conn:
        schedules.delete_schedule(conn, "lab", a)
        schedules.set_enabled(conn, "lab", b, False)
    backup.push_changes()

    restart(tmp_path, monkeypatch, "second.db")
    got = lab_schedules()
    assert [(s["device_id"], s["enabled"]) for s in got] == [("fan", False)]


def test_nothing_is_sent_when_nothing_changed(store):
    with db.connect() as conn:
        schedules.add_schedule(conn, "lab", "lamp", "18:00", "23:00")
    backup.push_changes()
    writes = store.writes
    backup.push_changes()
    assert store.writes == writes


def test_empty_start_without_internet_never_wipes_the_backup(store, tmp_path, monkeypatch):
    with db.connect() as conn:
        schedules.add_schedule(conn, "lab", "lamp", "18:00", "23:00")
    backup.push_changes()

    store.down = True                       # the server restarts while the backup can't be reached
    assert restart(tmp_path, monkeypatch, "second.db") == 0
    backup.push_changes()                   # must NOT overwrite the backup with an empty list
    store.down = False
    assert store.rows["lab"]["schedules"]

    backup.push_changes()                   # back online: it reads the backup first, then restores
    assert [s["on_time"] for s in lab_schedules()] == ["18:00"]


def test_restored_schedule_still_fires(store, tmp_path, monkeypatch):
    with db.connect() as conn:
        schedules.add_schedule(conn, "lab", "lamp", None, "22:00")
    backup.push_changes()
    restart(tmp_path, monkeypatch, "second.db")

    t = time.localtime()
    now = [time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 21, 59, 30, 0, 0, -1))]
    monkeypatch.setattr(schedules.time, "time", lambda: now[0])
    with db.connect() as conn:
        actions.ingest(conn, {"site": "lab", "source": "device",   # the ESP32 room sensors
                              "rooms": [{"room_id": "lab", "temp_c": 22.0, "humidity": 40.0, "light": 3000,
                                         "occupied": False, "window_open": False}]})
        assert db.device(conn, "lab", "lamp")["is_on"]
        schedules.run_due(conn, "lab")      # first look at the clock
        now[0] += 31                        # 22:00:01
        schedules.run_due(conn, "lab")
        assert not db.device(conn, "lab", "lamp")["is_on"]


def test_laptop_demo_without_settings_does_nothing(monkeypatch):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_KEY", raising=False)
    def no_network(*a, **k):
        raise AssertionError("must not use the internet")
    monkeypatch.setattr(backup, "_request", no_network)
    assert not backup.enabled()
    assert backup.restore() == 0
    backup.push_changes()
