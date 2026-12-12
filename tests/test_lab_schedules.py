"""Timers and schedules on the REAL lab device, which has no meter (PZEM) right now.

They must run on the server's real clock (in Jordan time), even with no meter
readings, so they fire while the web page and the app are closed. And the user
chooses how long a room must be empty before we notify them.
"""

import os
import time

import pytest

from backend import actions, agent, alerts, config, db, policy, schedules


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    agent._analyzing.clear()
    db.init_db()
    with db.connect() as c:
        yield c


def sensors(conn, occupied=False, light=3000, ts=None):
    """Sensors-only reading from the lab ESP32 (no meter), optionally back-dated."""
    actions.ingest(conn, {"site": "lab", "source": "device",
                          "rooms": [{"room_id": "lab", "temp_c": 22.0, "humidity": 40.0, "light": light,
                                     "occupied": occupied, "window_open": False}]})
    if ts is not None:
        conn.execute("UPDATE room_readings SET ts=? WHERE id=(SELECT MAX(id) FROM room_readings)", (ts,))


def is_on(conn, device_id):
    return bool(db.device(conn, "lab", device_id)["is_on"])


class Clock:
    """Moves the server's real clock forward in the schedules module."""
    def __init__(self, monkeypatch, start):
        self.t = start
        monkeypatch.setattr(schedules.time, "time", lambda: self.t)


def test_site_clock_is_jordan_time():
    assert os.environ["TZ"] == config.SITE_TZ == "Asia/Amman"


def test_lab_timer_fires_without_a_meter(conn, monkeypatch):
    clock = Clock(monkeypatch, time.time())
    sensors(conn)
    schedules.add_timer(conn, "lab", "fan", 5, turn_on=False)
    clock.t += 4 * 60
    agent.tick(conn, "lab", now=clock.t)
    assert is_on(conn, "fan")
    clock.t += 61
    agent.tick(conn, "lab", now=clock.t)
    assert not is_on(conn, "fan")
    assert actions.commands_for(conn, "lab")["relays"]["fan"] is False   # what the ESP32 obeys


def test_lab_run_for_and_keep_off_for(conn, monkeypatch):
    clock = Clock(monkeypatch, time.time())
    sensors(conn)
    actions.human_toggle(conn, "lab", "lamp", False)
    schedules.add_timer(conn, "lab", "lamp", 10, turn_on=False, run_now=True)   # run it FOR 10 min
    assert is_on(conn, "lamp")
    clock.t += 10 * 60 + 1
    agent.tick(conn, "lab", now=clock.t)
    assert not is_on(conn, "lamp")

    actions.human_toggle(conn, "lab", "fan", True)
    schedules.add_timer(conn, "lab", "fan", 10, turn_on=True, run_now=True)     # keep it OFF for 10 min
    assert not is_on(conn, "fan")
    clock.t += 10 * 60 + 1
    agent.tick(conn, "lab", now=clock.t)
    assert is_on(conn, "fan")


def test_a_new_timer_replaces_the_old_one(conn):
    schedules.add_timer(conn, "lab", "fan", 30, turn_on=False)
    schedules.add_timer(conn, "lab", "fan", 5, turn_on=True)
    timers = schedules.listing(conn, "lab")["timers"]
    assert len(timers) == 1 and timers[0]["turn_on"] and timers[0]["minutes_left"] == 5


def test_lab_daily_schedule_fires_on_the_real_clock(conn, monkeypatch):
    t = time.localtime()
    base = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 21, 59, 0, 0, 0, -1))
    clock = Clock(monkeypatch, base)
    sensors(conn)
    agent.tick(conn, "lab", now=clock.t)                 # first look at the clock
    schedules.add_schedule(conn, "lab", "lamp", None, "22:00")
    clock.t += 30
    agent.tick(conn, "lab", now=clock.t)
    assert is_on(conn, "lamp")
    clock.t += 31                                        # 22:00:01
    agent.tick(conn, "lab", now=clock.t)
    assert not is_on(conn, "lamp")


def test_scheduled_lamp_off_works_with_someone_in_the_dark_room(conn, monkeypatch):
    """The human chose the time, so the agent-only 'dark room' comfort rule does not block it."""
    clock = Clock(monkeypatch, time.time())
    sensors(conn, occupied=True, light=100)
    schedules.add_timer(conn, "lab", "lamp", 1, turn_on=False)
    clock.t += 61
    agent.tick(conn, "lab", now=clock.t)
    assert not is_on(conn, "lamp")
    # The agent itself is still not allowed to do that.
    lamp = db.device(conn, "lab", "lamp")
    room = db.latest_room(conn, "lab", "lab")
    assert policy.check_switch({**lamp, "is_on": 1}, False, policy.AGENT, room).code == "comfort_dark"


def test_schedule_still_respects_the_emergency_stop(conn, monkeypatch):
    clock = Clock(monkeypatch, time.time())
    actions.emergency_stop(conn, "lab", by="test")
    on_before = is_on(conn, "fan")
    schedules.add_timer(conn, "lab", "fan", 1, turn_on=not on_before)
    clock.t += 61
    agent.tick(conn, "lab", now=clock.t)
    assert is_on(conn, "fan") == on_before


# ---------- "tell me after the room is empty for N minutes" ----------

def empty_alerts(conn):
    return [a for a in alerts.listing(conn, "lab")["items"] if a["kind"] == "empty_room" and a["active"]]


def test_user_chooses_how_long_the_room_is_empty_before_we_notify(conn):
    actions.set_empty_delay(conn, "lab", 5)
    now = time.time()
    sensors(conn, occupied=True, ts=now - 4 * 60)        # last motion 4 minutes ago
    sensors(conn, occupied=False, ts=now - 1)
    agent.tick(conn, "lab", now=now)
    assert empty_alerts(conn) == []                       # not yet: only 4 minutes

    conn.execute("UPDATE room_readings SET ts=ts-90 WHERE occupied=1")   # now 5.5 minutes
    agent.tick(conn, "lab", now=now)
    found = empty_alerts(conn)
    assert {a["device_id"] for a in found} == {"lamp", "fan"}
    assert found[0]["can_act"]                            # the "أطفئه؟" button (approval) is there


def test_empty_delay_is_checked(conn):
    with pytest.raises(actions.ActionError):
        actions.set_empty_delay(conn, "lab", -1)
    with pytest.raises(actions.ActionError):
        actions.set_empty_delay(conn, "lab", 500)
    actions.set_empty_delay(conn, "lab", 10)
    assert actions.empty_delay_s(conn, "lab") == 600
    actions.set_empty_delay(conn, "lab", 0)               # back to the quick demo default
    assert actions.empty_delay_s(conn, "lab") == config.WASTE_EMPTY_S
