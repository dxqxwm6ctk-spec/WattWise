"""Custom devices from the list, and the smart water pump ("forgot the pump on?")."""

import pytest

from backend import actions, agent, alerts, config, db, policy, pump, state
from tests.test_flow import reading

T0 = 1_700_000_000


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    agent._analyzing.clear()
    db.init_db()
    with db.connect() as c:
        yield c


def feed(conn, ts, power_w=1500):
    r = reading(power_w)
    r["meter_ts"] = ts
    r["rooms"].append({"room_id": "garage", "temp_c": 25.0, "light": 900, "occupied": False, "window_open": False})
    actions.ingest(conn, r)
    alerts.check(conn, "home")


def add_pump(conn):
    return actions.add_custom_device(conn, "home", "garage", "موتور المي", "pump")


# ---------------- adding a device from the list ----------------

def test_add_custom_device_is_estimated_off_and_on_the_allowlist(conn):
    d = add_pump(conn)
    assert d["kind"] == "pump" and d["room"] == "garage" and d["added"] == 1
    assert d["signature_w"] == 750 and d["signature_measured"] == 0   # a guess, never shown as measured
    assert d["is_on"] == 0 and d["normal_on"] == 0 and d["allow"] == 1 and d["tier"] == "T1"
    dev = next(x for x in state.build(conn, "home")["devices"] if x["id"] == d["id"])
    assert dev["custom"] and dev["signature_measured"] is False


def test_add_custom_device_uses_typed_watts_and_default_name(conn):
    d = actions.add_custom_device(conn, "home", "kitchen", "  ", "microwave", 900)
    assert d["name"] == "ميكروويف" and d["signature_w"] == 900


def test_critical_kind_is_always_protected(conn):
    d = actions.add_custom_device(conn, "home", "kitchen", "فريزر", "fridge")
    assert d["tier"] == "T2" and d["allow"] == 0 and d["is_on"] == 1
    assert not policy.check_switch(d, False, policy.HUMAN, None).allowed


def test_add_custom_device_refuses_bad_input(conn):
    with pytest.raises(actions.ActionError):
        actions.add_custom_device(conn, "home", "nowhere", "x", "pump")
    with pytest.raises(actions.ActionError):
        actions.add_custom_device(conn, "home", "kitchen", "x", "rocket")
    with pytest.raises(actions.ActionError):
        actions.add_custom_device(conn, "home", "kitchen", "x", "pump", 50_000)
    with pytest.raises(actions.ActionError):   # the real lab: only measured devices or smart plugs
        actions.add_custom_device(conn, "lab", "lab", "x", "pump")


def test_simulator_gets_the_added_load(conn):
    d = add_pump(conn)
    cmd = actions.commands_for(conn, "home")
    assert cmd["added_loads"][d["id"]] == {"kind": "pump", "w": 750}
    assert "charger" not in cmd["added_loads"]          # config devices are not "added"


def test_remove_only_added_devices(conn):
    d = add_pump(conn)
    actions.remove_device(conn, "home", d["id"])
    assert db.device(conn, "home", d["id"]) is None
    with pytest.raises(actions.ActionError):
        actions.remove_device(conn, "home", "heater")


# ---------------- smart water pump ----------------

def test_forgotten_pump_warns_and_asks_but_never_switches(conn):
    d = add_pump(conn)
    db.set_device(conn, "home", d["id"], is_on=1)
    feed(conn, T0)
    feed(conn, T0 + 30 * 60)                            # 30 min: the usual fill, no warning
    assert not [a for a in alerts.listing(conn, "home")["items"] if a["kind"] == "pump_left_on"]
    feed(conn, T0 + 46 * 60)                            # > 1.5 x 30 min
    a = [a for a in alerts.listing(conn, "home")["items"] if a["kind"] == "pump_left_on"]
    assert len(a) == 1 and a[0]["active"] and a[0]["device_id"] == d["id"]
    p = actions.pending_approval(conn, "home")          # the agent asked "turn it off?"
    assert p and p["device_id"] == d["id"] and not p["turn_on"]
    assert db.device(conn, "home", d["id"])["is_on"] == 1   # still on: only the human decides
    feed(conn, T0 + 47 * 60)                            # raised once, not every second
    assert len([a for a in alerts.listing(conn, "home")["items"] if a["kind"] == "pump_left_on"]) == 1


def test_reject_keeps_the_pump_on(conn):
    d = add_pump(conn)
    db.set_device(conn, "home", d["id"], is_on=1)
    feed(conn, T0)
    feed(conn, T0 + 50 * 60)
    p = actions.pending_approval(conn, "home")
    actions.reject(conn, "home", p["id"])
    assert db.device(conn, "home", d["id"])["is_on"] == 1


def test_pump_learns_its_usual_run(conn):
    d = add_pump(conn)
    for start in (T0, T0 + 86400):                      # two 60-minute fills, then off
        db.set_device(conn, "home", d["id"], is_on=1)
        feed(conn, start)
        db.set_device(conn, "home", d["id"], is_on=0)
        feed(conn, start + 60 * 60)
    assert pump.runs(conn, "home", d["id"]) == [60.0, 60.0]
    assert pump.usual_min(conn, "home", d["id"]) == (60.0, True)
    assert pump.limit_min(60) == 90
    db.set_device(conn, "home", d["id"], is_on=1)
    feed(conn, T0 + 2 * 86400)
    feed(conn, T0 + 2 * 86400 + 70 * 60)                # 70 min: fine for THIS pump
    assert not [a for a in alerts.listing(conn, "home", 50)["items"] if a["kind"] == "pump_left_on"]
    st = state.build(conn, "home")["pumps"][0]
    assert st["usual_min"] == 60 and st["usual_measured"] and st["on_min"] == 70 and not st["too_long"]


def test_short_runs_are_not_remembered(conn):
    d = add_pump(conn)
    pump.record_run(conn, "home", d["id"], 1.5)
    assert pump.runs(conn, "home", d["id"]) == []


def test_empty_room_does_not_make_the_pump_waste(conn):
    d = add_pump(conn)
    db.set_device(conn, "home", d["id"], is_on=1)
    assert all(w["device"]["id"] != d["id"] for w in agent.detect_waste(conn, "home", T0 + 10**6))


def test_pump_schedule_from_water_day(conn):
    d = add_pump(conn)
    s = pump.suggest_schedule(conn, "home", "المي بتيجي يوم الثلاثاء والسبت الصبح")
    assert s["device_id"] == d["id"] and s["days"] == [2, 6]
    assert s["items"][0]["on_time"] == "07:00" and s["items"][0]["off_time"] == "07:40"   # 30 x 1.2 = 36 -> 40
    s2 = pump.suggest_schedule(conn, "home", "الاحد الساعة ٦ ونص")
    assert s2["days"] == [0] and s2["items"][0]["on_time"] == "06:30"
    pump.apply_schedule(conn, "home", d["id"], "07:00", "07:40", [2, 6])
    rows = db.rows(conn.execute("SELECT * FROM schedules WHERE site='home' AND device_id=?", (d["id"],)))
    assert len(rows) == 1 and rows[0]["days"] == "26"


def test_pump_window_longer_than_two_hours_is_refused(conn):
    d = add_pump(conn)
    assert policy.check_schedule(d, "07:00", "09:00").allowed
    dec = policy.check_schedule(d, "07:00", "09:30")
    assert not dec.allowed and dec.code == "pump_too_long"
    with pytest.raises(actions.ActionError):
        pump.apply_schedule(conn, "home", d["id"], "07:00", "10:00")


def test_pump_scenario_needs_a_pump(conn):
    with pytest.raises(actions.ActionError):
        actions.set_scenario(conn, "home", "pump_forgotten")
    d = add_pump(conn)
    actions.set_scenario(conn, "home", "pump_forgotten")
    assert db.device(conn, "home", d["id"])["is_on"] == 1


def test_emergency_stop_switches_the_pump_off(conn):
    d = add_pump(conn)
    db.set_device(conn, "home", d["id"], is_on=1)
    actions.emergency_stop(conn, "home")
    assert db.device(conn, "home", d["id"])["is_on"] == 0   # its normal state is off
