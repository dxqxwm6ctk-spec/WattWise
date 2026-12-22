"""Exceptions in the goal: "save 15% but don't switch off the bedroom AC" must protect that AC."""

import time

import pytest

from backend import actions, agent, assistant, db, goal, keep_on
from tests.test_flow import conn  # noqa: F401  (pytest fixture)
from tests.test_nilm_goal import _reading

ALL_LIGHTS = {"livingLight", "bedLight", "kidsLight"}


def protected_ids(conn, text, site="home"):
    rules = goal.understand(conn, site, text, None)["protect"]
    return {d["id"] for d in db.devices(conn, site) if keep_on.protected(rules, d)}


@pytest.mark.parametrize("text, expected", [
    ("وفّر 15% بس لا تطفي مكيف غرفة النوم", {"bedAc"}),
    ("وفّر 15% بس لا تطفّي مكيّف غرفة النوم.", {"bedAc"}),
    ("لا تطفي مكيف غرفة النوم ووفّر 15%", {"bedAc"}),
    ("ستي نايمة بغرفة النوم ولا تطفي عليها المكيف", {"bedAc"}),
    ("وفر 10% بدون ما تطفي مكيف غرفة النوم", {"bedAc"}),
    ("وفر 10%، مكيف غرفة النوم لا تطفيه", {"bedAc"}),
    ("وفر 10% وما بدي مكيف غرفة النوم ينطفي", {"bedAc"}),
    ("وفر 10% وخلي مكيف غرفة النوم شغال", {"bedAc"}),
    ("وفر 10% وممنوع إطفاء مكيف غرفة النوم", {"bedAc"}),
    ("وفر 10% ما تطفيش مكيف غرفة النوم", {"bedAc"}),
    ("save 15% but never touch the bedroom AC", {"bedAc"}),
    ("save 15% but don't turn off the bedroom AC", {"bedAc"}),
    ("keep the bedroom AC on and save 15%", {"bedAc"}),
    ("طفّي كل إشي إلا غرفة النوم", {"bedAc", "bedLight"}),
    ("وفر 20% ما عدا غرفة النوم", {"bedAc", "bedLight"}),
    ("وفر 20% من كل البيت باستثناء التلفزيون", {"tv"}),
    ("لا تطفي المكيف", {"livingAc", "bedAc"}),
    ("لا تطفي مكيف غرفة النوم والصالون", {"bedAc", "livingAc"}),
    ("لا تطفي مكيف غرفة النوم ولا التلفزيون", {"bedAc", "tv"}),
    ("لا تطفي مكيف غرفة النوم، التلفزيون، ووفّر 10%", {"bedAc", "tv"}),
    ("وفر بس لا توقف شحن السيارة", {"evCharger"}),
])
def test_exception_protects_the_right_devices(conn, text, expected):
    assert protected_ids(conn, text) == expected


def test_only_the_lights_may_be_switched_off(conn):
    ids = protected_ids(conn, "وفر 10% ولا تطفي إلا الإنارة")
    assert ids and not ids & ALL_LIGHTS and {"bedAc", "livingAc", "tv"} <= ids


@pytest.mark.parametrize("text", [
    "نزّل استهلاك غرفة النوم 15% هالأسبوع بدون ما نحس بالحر",
    "بدي الفاتورة ما تتعدى 25 دينار",
    "لا تنسى تطفي مكيف غرفة النوم",
    "ليش ما تطفي مكيف غرفة النوم؟",
    "وفر 10% ولا تطفي إشي بدون موافقتي",
    "لا تطفي المكيف إلا إذا الغرفة فاضية",
    "ما تخلي المكيف شغال",
    "don't leave the AC on",
    "خلي المكيف على 16",
    "طفّي الإنارة الزايدة",
])
def test_ordinary_goals_protect_nothing(conn, text):
    intent = goal.understand(conn, "home", text, None)
    assert intent["protect"] == [] and "استثن" not in " ".join(intent["notes"])


def test_the_exception_is_not_the_focus(conn):
    intent = goal.understand(conn, "home", "وفّر 15% بس لا تطفي مكيف غرفة النوم", None)
    assert intent["rooms"] == [] and intent["kinds"] == [] and intent["percent"] == 15
    intent = goal.understand(conn, "home", "وفّر من الإنارة 15% بس لا تطفي مكيف غرفة النوم، وركز على الصالون", None)
    assert intent["kinds"] == ["light"] and [r["id"] for r in intent["rooms"]] == ["living"]


def test_office_and_real_lab(conn):
    assert protected_ids(conn, "وفر 10% إلا مكتب 2", "building") == {"off2Ac", "off2Light", "off2Pc"}
    assert protected_ids(conn, "وفر 15% بس لا تطفي المروحة", "lab") == {"fan"}


def test_unknown_exception_is_said_honestly(conn):
    actions.set_goal(conn, "home", "وفر 10% بس لا تطفي النافورة", None)
    assert "لم أعرف أي جهاز" in db.get_state(conn, "plan:home")["summary"]


def test_agent_never_proposes_the_protected_device(conn):
    """The original bug: the agent asked to switch off exactly the AC the owner wanted to keep."""
    actions.set_goal(conn, "home", "وفّر 15% بس لا تطفي مكيف غرفة النوم", None)
    actions.ingest(conn, _reading(2500, 600))
    now = time.time()
    assert "bedAc" not in [w["device"]["id"] for w in agent.detect_waste(conn, "home", now)]
    plan = db.get_state(conn, "plan:home")
    assert "استثنيت" in plan["summary"] and any("استثنيته" in s for s in plan["steps"])
    # Same room, same reading, no exception: it is a candidate again.
    actions.set_goal(conn, "home", "وفّر 15%", None)
    assert "bedAc" in [w["device"]["id"] for w in agent.detect_waste(conn, "home", now)]


def test_new_exception_withdraws_the_open_question(conn):
    actions.set_goal(conn, "home", "وفّر 15%", None)
    actions.request_approval(conn, "home", db.device(conn, "home", "bedAc"), False, "t", "r", {})
    actions.set_goal(conn, "home", "وفّر 15% بس لا تطفي التلفزيون", None)
    assert actions.pending_approval(conn, "home")          # not about this device: it stays
    actions.set_goal(conn, "home", "وفّر 15% بس لا تطفي مكيف غرفة النوم", None)
    assert not actions.pending_approval(conn, "home")


def test_orders_box_respects_the_exception(conn):
    r = assistant.parse_command(conn, "home", "لا تطفي مكيف غرفة النوم")
    assert r["items"] == [] and "لن أطفئ" in r["clarify"]
    r = assistant.parse_command(conn, "home", "طفي كل الإنارة إلا الصالون")
    ids = {i["device_id"] for i in r["items"]}
    assert "livingLight" not in ids and "kidsLight" in ids
    r = assistant.parse_command(conn, "home", "طفي كل الإنارة إلا غرفة ستي")   # unknown room: ask, do not guess
    assert r["items"] == [] and "لم أعرف" in r["clarify"]
    r = assistant.parse_command(conn, "home", "طفي مكيف غرفة النوم")
    assert [i["device_id"] for i in r["items"]] == ["bedAc"]
