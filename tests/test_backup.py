"""The Supabase backup: a schedule saved before a restart must be there after it.

Supabase itself is replaced by a small fake (a dict), so the test needs no internet.
"""

import urllib.error

import pytest

from backend import backup, config, db, schedules


@pytest.fixture
def cloud(tmp_path, monkeypatch):
    """Backup turned on, with a fake Supabase that keeps rows in memory."""
    store: dict[str, list] = {}
    calls = {"upload": 0, "fail": False, "download_fail": False}

    def fake_download():
        if calls["download_fail"]:
            raise urllib.error.URLError("no internet")
        return [{"table_name": t, "rows": rows} for t, rows in store.items()]

    def fake_upload(items):
        if calls["fail"]:
            raise urllib.error.URLError("no internet")
        calls["upload"] += 1
        for item in items:
            store[item["table_name"]] = item["rows"]

    monkeypatch.setattr(config, "SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setattr(config, "SUPABASE_SECRET_KEY", "test-key")
    monkeypatch.setattr(backup, "_download", fake_download)
    monkeypatch.setattr(backup, "_upload", fake_upload)
    backup.reset_for_tests()
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "first.db")
    db.init_db()
    yield store, calls
    backup.reset_for_tests()


def restart(tmp_path, monkeypatch, name="second.db"):
    """Like Render waking up: a brand-new, empty database file."""
    monkeypatch.setattr(config, "DB_PATH", tmp_path / name)
    backup.reset_for_tests()
    db.init_db()


def test_schedule_survives_a_restart(cloud, tmp_path, monkeypatch):
    with db.connect() as conn:
        schedules.add_schedule(conn, "home", "tv", "18:00", "22:00", days=[0, 1, 2])
        assert backup.push(conn) > 0

    restart(tmp_path, monkeypatch)
    with db.connect() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM schedules")]
    assert len(rows) == 1
    assert (rows[0]["device_id"], rows[0]["on_time"], rows[0]["off_time"]) == ("tv", "18:00", "22:00")
    assert backup.status["restored_tables"] > 0


def test_a_deleted_schedule_stays_deleted(cloud, tmp_path, monkeypatch):
    with db.connect() as conn:
        sid = schedules.add_schedule(conn, "home", "tv", "18:00", "22:00")["id"]
        backup.push(conn)
        schedules.delete_schedule(conn, "home", sid)
        backup.push(conn)

    restart(tmp_path, monkeypatch)
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM schedules").fetchone()[0] == 0


def test_only_changed_tables_are_sent(cloud):
    _, calls = cloud
    with db.connect() as conn:
        backup.push(conn)
        before = calls["upload"]
        assert backup.push(conn) == 0          # nothing changed: nothing sent
        assert calls["upload"] == before


def test_failed_push_is_retried(cloud):
    _, calls = cloud
    with db.connect() as conn:
        schedules.add_schedule(conn, "home", "tv", "07:00", None)
        calls["fail"] = True
        assert backup.push(conn) == 0
        assert backup.status["last_error"]
        calls["fail"] = False
        assert backup.push(conn) > 0           # sent again once Supabase answers


def test_failed_restore_never_overwrites_the_remote_backup(cloud, tmp_path, monkeypatch):
    store, calls = cloud
    with db.connect() as conn:
        schedules.add_schedule(conn, "home", "tv", "18:00", "22:00")
        backup.push(conn)
    saved = store["schedules"]

    calls["download_fail"] = True
    restart(tmp_path, monkeypatch)
    db.init_db()
    with db.connect() as conn:
        assert backup.push(conn) == 0
    assert store["schedules"] == saved
    assert calls["upload"] == 1


def test_restore_never_overwrites_a_database_that_has_data(cloud, tmp_path, monkeypatch):
    store, _ = cloud
    store["schedules"] = [{"id": 99, "site": "home", "device_id": "tv", "on_time": "01:00",
                           "off_time": None, "days": None, "enabled": 1, "source": "user",
                           "created_ts": 0}]
    db.init_db()      # same file again: it already has devices, so no restore
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM schedules").fetchone()[0] == 0


def test_off_without_keys(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SUPABASE_URL", "")
    monkeypatch.setattr(config, "SUPABASE_SECRET_KEY", "")
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "laptop.db")
    db.init_db()
    with db.connect() as conn:
        assert backup.push(conn) == 0
