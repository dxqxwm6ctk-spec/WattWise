"""Relay socket check: a different device plugged into the fan's socket is noticed from its fingerprint."""

import pytest

from backend import actions, config, db, nilm, swap


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    nilm.reset_buffers()
    swap._jobs.clear()
    db.init_db()
    with db.connect() as c:
        yield c
    nilm.reset_buffers()


def meter(conn, watts, n=3):
    """The lab PZEM (precise) reads `watts` n times."""
    for _ in range(n):
        actions.ingest(conn, {"site": "lab", "source": "device",
                              "meter": {"power_w": watts, "energy_kwh": 1.0},
                              "rooms": [{"room_id": "lab", "temp_c": 25, "occupied": True}]})


def fan_off_then_on(conn, on_w):
    """Lamp (40 W) + fan on; the fan relay goes off, then on again with `on_w` behind it."""
    meter(conn, 85)
    actions.human_toggle(conn, "lab", "fan", False)
    meter(conn, 40)
    actions.human_toggle(conn, "lab", "fan", True)
    meter(conn, 40 + on_w)


def charger_in_fan_socket(conn):
    """The real fan is measured first (41 W), then a 9 W charger takes its socket."""
    fan_off_then_on(conn, 41)            # the meter now reads 40 + 41 = 81 W
    actions.human_toggle(conn, "lab", "fan", False)
    meter(conn, 40)
    actions.human_toggle(conn, "lab", "fan", True)
    meter(conn, 49)


def test_a_nameplate_guess_is_replaced_not_questioned(conn):
    """The lab case: the lamp's 40 W was a guess, the real LED lamp is 18 W. No 'new device?' question."""
    meter(conn, 85)
    actions.human_toggle(conn, "lab", "lamp", False)
    meter(conn, 45)
    actions.human_toggle(conn, "lab", "lamp", True)
    meter(conn, 63)
    assert swap.current(conn, "lab") is None
    lamp = db.device(conn, "lab", "lamp")
    assert lamp["signature_measured"] == 1 and round(lamp["signature_w"]) == 18 and lamp["relay_channel"] == 1


def test_the_real_fan_only_gets_its_measured_signature(conn):
    fan_off_then_on(conn, 41)
    assert swap.current(conn, "lab") is None
    fan = db.device(conn, "lab", "fan")
    assert fan["signature_measured"] == 1 and round(fan["signature_w"]) in (41, 45)


def test_a_charger_on_the_fan_socket_is_noticed_and_named(conn):
    charger_in_fan_socket(conn)
    s = swap.current(conn, "lab")
    assert s and s["channel"] == 2 and s["device_id"] == "fan" and round(s["watts"]) == 9
    assert s["guess"][0]["kind"] in ("charger", "light")


def test_accept_moves_the_relay_to_the_new_device(conn):
    charger_in_fan_socket(conn)
    s = swap.current(conn, "lab")
    new = swap.accept(conn, "lab", s["id"], "شاحن الموبايل", "charger")
    assert new["relay_channel"] == 2 and new["signature_measured"] == 1 and new["allow"] == 1
    assert db.device(conn, "lab", "fan")["relay_channel"] is None
    # The ESP32 still reads "fan" for channel 2: it now carries the charger's state.
    relays = actions.commands_for(conn, "lab")["relays"]
    assert set(relays) >= {"lamp", "fan"} and relays["fan"] == bool(new["is_on"])
    assert swap.current(conn, "lab") is None


def test_putting_the_fan_back_is_recognised(conn):
    charger_in_fan_socket(conn)
    swap.accept(conn, "lab", swap.current(conn, "lab")["id"], "شاحن", "charger")
    charger = next(d for d in db.devices(conn, "lab") if d["kind"] == "charger")
    actions.human_toggle(conn, "lab", charger["id"], False)
    meter(conn, 40)
    actions.human_toggle(conn, "lab", charger["id"], True)
    meter(conn, 85)
    s = swap.current(conn, "lab")
    assert s and s["back_id"] == "fan"
    swap.accept(conn, "lab", s["id"])
    assert db.device(conn, "lab", "fan")["relay_channel"] == 2


def test_no_means_same_device_and_its_signature_is_updated(conn):
    charger_in_fan_socket(conn)
    s = swap.current(conn, "lab")
    swap.dismiss(conn, "lab", s["id"])
    assert round(db.device(conn, "lab", "fan")["signature_w"]) == 9 and swap.current(conn, "lab") is None


def test_reset_puts_the_sockets_back(conn):
    charger_in_fan_socket(conn)
    swap.accept(conn, "lab", swap.current(conn, "lab")["id"], "شاحن", "charger")
    actions.reset_demo(conn, "lab")
    assert db.device(conn, "lab", "fan")["relay_channel"] == 2
    assert all(d["relay_channel"] is None for d in db.devices(conn, "lab") if d["added"])


def test_an_old_question_closes_by_itself(conn):
    """On the real lab a week-old question was answered and saved an old 70 W as the lamp's signature."""
    charger_in_fan_socket(conn)
    s = swap.current(conn, "lab")
    db.set_state(conn, "swap:lab", {**s, "ts": s["ts"] - swap.OPEN_FOR_S - 1})
    before = db.device(conn, "lab", "fan")["signature_w"]
    assert swap.current(conn, "lab") is None
    with pytest.raises(actions.ActionError):
        swap.dismiss(conn, "lab", s["id"])
    assert db.device(conn, "lab", "fan")["signature_w"] == before
