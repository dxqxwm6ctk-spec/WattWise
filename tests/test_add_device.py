"""Adding a device from the 3D house: what the agent may do with it, and the pump's warning time."""

import pytest

from backend import actions, agent, config, db, policy, pump


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    agent._analyzing.clear()
    db.init_db()
    with db.connect() as c:
        yield c


def learned(conn, kind, watts=750):
    """Pretend the meter measured the new device's step (the real path is tested by the flow tests)."""
    s = actions.start_learning(conn, "home", kind)
    s.update(status="done", learned_w=watts, learned_pf=0.8)
    db.set_state(conn, "learn:home", s)
    return s["device_id"]


def test_approval_access_lets_the_agent_propose(conn):
    learned(conn, "pc", 180)
    d = actions.add_device(conn, "home", "kids", "كمبيوتر الألعاب", "pc", True, access="approval")
    assert d["allow"] == 1 and d["tier"] == "T1" and d["added"] == 1


def test_manual_access_means_the_agent_never_switches_it(conn):
    learned(conn, "tv", 110)
    d = actions.add_device(conn, "home", "living", "تلفزيون ثاني", "tv", True, access="manual")
    assert d["allow"] == 0


def test_protected_access_is_blocked_for_everyone(conn):
    learned(conn, "other", 60)
    d = actions.add_device(conn, "home", "bath", "جهاز تنفّس", "other", True, access="protected")
    assert d["tier"] == "T2" and policy.is_critical(d)
    with pytest.raises(actions.ActionError):
        actions.human_toggle(conn, "home", d["id"], False)


def test_a_fridge_stays_protected_whatever_is_chosen(conn):
    learned(conn, "fridge", 150)
    d = actions.add_device(conn, "home", "kitchen", "ثلاجة ثانية", "fridge", True, access="approval")
    assert d["tier"] == "T2" and d["allow"] == 0


def test_new_pump_keeps_its_warning_time(conn):
    dev_id = learned(conn, "pump", 750)
    actions.add_device(conn, "home", "roof", "مضخة الخزان الثاني", "pump", True, access="approval", max_min=15)
    assert pump.settings(conn, "home", dev_id)["max_min"] == 15
    assert any(p["id"] == dev_id for p in pump.status(conn, "home"))


def test_unknown_access_is_refused(conn):
    learned(conn, "pc", 180)
    with pytest.raises(actions.ActionError):
        actions.add_device(conn, "home", "kids", "x", "pc", True, access="anything")
