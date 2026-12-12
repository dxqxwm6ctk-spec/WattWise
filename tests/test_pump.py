"""Smart water pump: planner, "forgot the pump?" warning, buzzer, learning, Policy Guard."""

import pytest

from backend import actions, agent, alerts, config, db, policy, pump, schedules
from tests.test_alerts import feed, items

T0 = 1_700_000_000


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    agent._analyzing.clear()
    db.init_db()
    with db.connect() as c:
        yield c


def pump_alerts(conn, active_only=True):
    return [a for a in items(conn) if a["kind"] == "pump_long" and (a["active"] or not active_only)]


def run_pump(conn, minutes):
    """Pump on at T0, then meter readings every 5 minutes (site clock) up to `minutes`."""
    db.set_device(conn, "home", "roofPump", is_on=1)
    for m in range(0, minutes + 1, 5):
        feed(conn, 1500, ts=T0 + m * 60)


def test_home_has_the_roof_pump():
    devs = {d["id"]: d for d in config.load_sites()["home"]["devices"]}
    assert devs["roofPump"]["kind"] == "pump" and devs["roofPump"]["tier"] == "T1"


def test_no_warning_during_a_normal_run(conn):
    run_pump(conn, 20)                       # usual time is 20 min, limit = 25
    assert pump_alerts(conn) == []
    assert not pump.buzz(conn, "home")


def test_warning_when_the_pump_runs_too_long(conn):
    run_pump(conn, 45)
    a = pump_alerts(conn)
    assert len(a) == 1                       # raised once, not every reading
    assert a[0]["title"] == "هل نسيتَ المضخة شغّالة؟"
    assert "20" in a[0]["body"] and a[0]["can_act"]
    assert pump.buzz(conn, "home")           # the device buzzer sounds ...
    assert actions.commands_for(conn, "home")["alert_buzz"] is True
    s = next(p for p in pump.status(conn, "home") if p["id"] == "roofPump")
    assert s["over"] and s["running_min"] == pytest.approx(45, abs=0.1)


def test_turn_it_off_only_asks_and_never_switches(conn):
    run_pump(conn, 45)
    a = pump_alerts(conn)[0]
    out = alerts.act(conn, "home", a["id"])
    p = actions.pending_approval(conn, "home")
    assert p["id"] == out["approval_id"] and p["device_id"] == "roofPump" and not p["turn_on"]
    assert db.device(conn, "home", "roofPump")["is_on"] == 1    # still running: waits for the human
    assert not pump.buzz(conn, "home")                           # answered, so the buzzer stops


def test_no_reply_means_the_pump_keeps_running(conn):
    run_pump(conn, 45)
    alerts.act(conn, "home", pump_alerts(conn)[0]["id"])
    p = actions.pending_approval(conn, "home")
    conn.execute("UPDATE approvals SET created_ts=0 WHERE id=?", (p["id"],))
    agent.tick(conn, "home")
    assert actions.pending_approval(conn, "home") is None
    assert db.device(conn, "home", "roofPump")["is_on"] == 1


def test_warning_closes_when_the_pump_stops_and_the_run_is_learned(conn):
    run_pump(conn, 40)
    assert pump_alerts(conn)
    db.set_device(conn, "home", "roofPump", is_on=0)
    feed(conn, 500, ts=T0 + 41 * 60)
    assert pump_alerts(conn) == []
    assert pump.settings(conn, "home", "roofPump")["runs"] == [41]


def test_usual_time_is_learned_from_past_runs(conn):
    db.set_state(conn, "pump:home:roofPump", {"runs": [12, 14, 13]})
    st = pump.settings(conn, "home", "roofPump")
    assert st["usual_min"] == 13 and st["usual_learned"]
    assert pump.limit_min(st) == 18                         # 13 + 5 minutes


def test_the_pump_is_not_empty_room_waste(conn):
    run_pump(conn, 10)
    assert all(w["device"]["kind"] != "pump" for w in agent.detect_waste(conn, "home", T0 + 3600))


def test_planner_proposes_and_saves_nothing(conn):
    feed(conn, 500, ts=T0)
    plan = pump.suggest(conn, "home", [2, 5], "morning", 25)
    assert plan["days"] == "25" and plan["on_time"] == "07:00"
    assert plan["run_min"] == 25 and plan["off_time"] == "07:25"       # usual 20 + 5, capped by max 25
    assert plan["estimate_week"]["kwh"] == pytest.approx(0.75 * 25 / 60 * 2, abs=0.01)
    assert conn.execute("SELECT COUNT(*) FROM schedules").fetchone()[0] == 0


def test_evening_water_is_pumped_after_the_peak(conn):
    feed(conn, 500, ts=T0)
    assert pump.suggest(conn, "home", [0], "evening", 30)["on_time"] == "23:00"


def test_apply_saves_one_schedule_and_the_max_time(conn):
    feed(conn, 500, ts=T0)
    pump.apply(conn, "home", "roofPump", [2, 5], "morning", 25)
    rows = db.rows(conn.execute("SELECT * FROM schedules WHERE device_id='roofPump'"))
    assert len(rows) == 1 and rows[0]["days"] == "25" and rows[0]["on_time"] == "07:00"
    assert pump.settings(conn, "home", "roofPump")["max_min"] == 25
    pump.apply(conn, "home", "roofPump", [1], "noon", 20)                 # replaces, not adds
    assert conn.execute("SELECT COUNT(*) FROM schedules WHERE device_id='roofPump'").fetchone()[0] == 1


def test_policy_guard_caps_a_pump_window_at_one_hour():
    d = {"kind": "pump", "tier": "T1", "allow": 1, "sensitive": 0}
    assert policy.check_schedule(d, "07:00", "07:50").allowed
    no = policy.check_schedule(d, "07:00", "08:30")
    assert not no.allowed and no.code == "pump_too_long"


def test_planner_needs_days_and_a_known_part(conn):
    feed(conn, 500, ts=T0)
    with pytest.raises(actions.ActionError):
        pump.suggest(conn, "home", [], "morning", 25)
    with pytest.raises(actions.ActionError):
        pump.suggest(conn, "home", [1], "midnight", 25)


def test_forgotten_pump_scenario_switches_it_on_as_a_manual_action(conn):
    actions.set_scenario(conn, "home", "pump_forgotten")
    assert db.device(conn, "home", "roofPump")["is_on"] == 1
    assert schedules.days_text("25") == "الثلاثاء، الجمعة"
