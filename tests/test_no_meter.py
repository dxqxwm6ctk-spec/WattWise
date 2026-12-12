"""Sensors-only readings (no working meter, e.g. the PZEM is out for repair).

The room sensors must still be stored, the human can still switch a load by hand,
and the agent must take no automatic action at all without meter data.
"""

import pytest

from backend import actions, agent, config, db, state


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(config, "WASTE_EMPTY_S", 0)
    monkeypatch.setattr(config, "ANALYZE_S", 0)
    agent._analyzing.clear()
    db.init_db()
    with db.connect() as c:
        yield c


def sensors_only(occupied=False, estop=False):
    return {"site": "lab", "source": "device", "estop_pressed": estop,
            "rooms": [{"room_id": "lab", "temp_c": 24.0, "humidity": 40.0, "light": 900,
                       "occupied": occupied, "window_open": False}]}


def test_sensors_are_stored_without_meter(conn):
    actions.ingest(conn, sensors_only(occupied=True))
    r = db.latest_room(conn, "lab", "lab")
    assert r["temp_c"] == 24.0 and r["occupied"] == 1
    assert db.latest_meter(conn, "lab") is None


def test_agent_takes_no_action_without_meter(conn):
    actions.set_goal(conn, "lab", "reduce consumption by 15% this week", None)
    for _ in range(3):
        actions.ingest(conn, sensors_only(occupied=False))
        agent.tick(conn, "lab")
    assert actions.pending_approval(conn, "lab") is None
    assert all(d["is_on"] == d["normal_on"] for d in db.devices(conn, "lab"))


def test_human_can_still_switch_by_hand(conn):
    actions.ingest(conn, sensors_only())
    actions.human_toggle(conn, "lab", "lamp", False)
    assert actions.commands_for(conn, "lab")["relays"]["lamp"] is False


def test_estop_button_works_without_meter(conn):
    actions.ingest(conn, sensors_only(estop=True))
    assert actions.flag(conn, "estop", "lab")


def test_state_says_sensors_online_but_no_meter(conn):
    actions.ingest(conn, sensors_only(occupied=True))
    st = state.build(conn, "lab")
    assert st["online"] is False          # no meter -> no automatic actions
    assert st["sensors_online"] is True   # but the room sensors are live
