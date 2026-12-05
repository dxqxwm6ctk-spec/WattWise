"""Unexpected goal inputs (the judge types something new): never crash, never invent a target."""

import pytest

from backend import actions, assistant, db, goal
from tests.test_flow import conn, reading  # noqa: F401  (pytest fixture)


@pytest.mark.parametrize("text", [
    "asdkjh qwe 123",          # random number is not dinars
    "خلي المكيف على 16",        # a set point is not dinars
    "نزّل الاستهلاك 150%",      # impossible percentage
    "نزل الاستهلاك -5%",        # negative percentage
    "🙂🙂",
])
def test_odd_inputs_give_no_bill_target(text):
    assert assistant.read_goal(text) is None


def test_bill_limit_and_saving_amount_are_different():
    assert assistant.read_goal("بدي الفاتورة ما تتعدى ٢٥ دينار") == 25
    assert assistant.read_goal("keep the bill under 30 JD") == 30
    assert assistant.read_saving_jd("بدي أوفّر ١٠ دنانير") == 10
    assert assistant.read_goal("بدي أوفّر ١٠ دنانير") is None


def test_percent_range():
    assert assistant.read_goal_percent("وفّر ٢٠٪") == 20
    assert assistant.read_goal_percent("نزّل 150%") is None
    assert assistant.read_goal_percent("نزّل -5%") is None


def test_saving_amount_becomes_bill_target(conn):
    actions.ingest(conn, reading(800))
    projected = actions.projected_bill(conn, "home")
    g = actions.set_goal(conn, "home", "بدي أوفّر ١٠ دنانير هالشهر", None)
    if projected:
        assert g["bill_target_jd"] == pytest.approx(max(1.0, round(projected - 10, 1)))
    else:
        assert g["bill_target_jd"] is None   # no meter yet: no invented target


@pytest.mark.parametrize("text, note", [
    ("شو الطقس؟", "سؤال"),
    ("طفّي الثلاجة", "ممنوعة"),
    ("نزّل الاستهلاك 150%", "غير منطقية"),
    ("طفي كل اشي", "أمر"),
])
def test_odd_inputs_are_accepted_with_an_honest_note(conn, text, note):
    actions.set_goal(conn, "home", text, None)
    plan = db.get_state(conn, "plan:home", None)
    assert note in plan["summary"]
    assert plan["steps"]   # still a plan: watch, ask before any switch, verify


def test_english_goal_is_understood(conn):
    intent = goal.understand(conn, "home", "reduce the AC and lights tonight", None)
    assert set(intent["kinds"]) >= {"ac", "light"}
    assert intent["period"] == "ليلًا"
