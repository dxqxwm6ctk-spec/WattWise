"""Cancelling the goal: the agent stops, a waiting request is cancelled, devices stay as they are.
And the LLM is told the owner's empty-room wait, so a short absence is not a reason to skip."""

import pytest

from backend import actions, agent, chat, db, llm
from backend.actions import ActionError
from tests.test_flow import conn, make_waste, reading  # noqa: F401  (pytest fixture)
from tests.test_llm import FakeProvider


def test_cancel_goal_stops_the_agent_and_cancels_the_waiting_request(conn):
    a = make_waste(conn)
    assert a is not None
    r = actions.cancel_goal(conn, "home")
    assert r["cancelled"] and r["pending_cancelled"]
    assert actions.active_goal(conn, "home") is None
    assert actions.pending_approval(conn, "home") is None
    assert db.one(conn.execute("SELECT status FROM approvals WHERE id=?", (a["id"],)))["status"] == actions.CANCELLED
    assert db.get_state(conn, "plan:home", None) is None
    # the request can no longer be approved, and nothing switched
    with pytest.raises(ActionError):
        actions.approve(conn, "home", a["id"])
    assert db.device(conn, "home", "bedAc")["is_on"] == 1
    # the agent keeps watching but proposes nothing without a goal
    agent.tick(conn, "home")
    agent.tick(conn, "home")
    assert actions.pending_approval(conn, "home") is None
    assert any(e["event"] == "goal_cancelled" for e in db.rows(conn.execute("SELECT event FROM audit_log")))


def test_cancel_without_a_goal_says_so(conn):
    with pytest.raises(ActionError):
        actions.cancel_goal(conn, "home")


def test_a_new_goal_after_cancel_works_again(conn):
    make_waste(conn)
    actions.cancel_goal(conn, "home")
    a = make_waste(conn)
    assert a is not None and a["device_id"] == "bedAc"


def test_cancel_drops_the_agents_unfinished_work(conn):
    actions.set_goal(conn, "home", "keep the bill under 30 JD", 30)
    actions.ingest(conn, reading(2500, bedroom_occupied=False))
    agent.tick(conn, "home")                       # waste found, analysing
    assert "home" in agent._analyzing
    actions.cancel_goal(conn, "home")
    assert "home" not in agent._analyzing and "home" not in agent._jobs


def test_chat_cancels_the_goal_with_words_offline(conn):
    llm.set_provider(None)
    make_waste(conn)
    m = chat.say(conn, "home", "الغي الهدف")["messages"][-1]
    assert m["role"] == "agent" and "ألغيت الهدف" in m["text"]
    assert actions.active_goal(conn, "home") is None
    m = chat.say(conn, "home", "وقف الهدف")["messages"][-1]
    assert "ما في هدف" in m["text"]


def test_claude_can_cancel_the_goal_from_the_chat(conn):
    actions.set_goal(conn, "home", "keep the bill under 30 JD", 30)

    class Cancels(llm.Provider):
        name, model = "fake", "fake-model"

        def run(self, system, user, tools, call_tool, final_tools):
            assert "cancel_goal" in {t["name"] for t in tools}
            self.out = call_tool("cancel_goal", {})
            return llm.RunResult(final_tool="reply", final_input={"text_ar": "ألغيته.", "suggestions_ar": []})

    fake = Cancels()
    llm.set_provider(fake)
    chat.say(conn, "home", "بطّل تشتغل على الهدف")
    assert fake.out["cancelled"] and actions.active_goal(conn, "home") is None


def test_llm_sees_the_owners_empty_delay(conn):
    """The decision snapshot carries the wait the owner chose, and the prompt forbids 'short absence' skips."""
    actions.set_goal(conn, "home", "keep the bill under 30 JD", 30)
    actions.ingest(conn, reading(2500, bedroom_occupied=False))
    fake = FakeProvider(final=lambda names: ("propose_action", {
        "device_id": "bedAc", "title_ar": "إطفاء؟", "reason_ar": "فارغة.", "alternative_ar": "يبقى."})
        if "propose_action" in names else ("submit_plan", {"steps": ["أراقب"], "tags": ["T0"], "summary": "خطة"}))
    llm.set_provider(fake)
    for _ in range(6):
        agent.tick(conn, "home")
        for jobs in (agent._jobs, agent._plan_jobs):
            for job in jobs.values():
                job["future"].result(timeout=5)
    waste = fake.seen["detect_waste"]
    assert waste and all("owner_empty_delay_minutes" in w for w in waste)
    assert "NEVER a reason for no_action" in llm.DECIDE_SYSTEM


def test_skip_decisions_are_not_shown_as_empty_chat_bubbles(conn):
    actions.set_goal(conn, "home", "keep the bill under 30 JD", 30)
    actions.ingest(conn, reading(2500, bedroom_occupied=False))
    agent._record_skip(conn, "home", db.device(conn, "home", "bedAc"), actions.SKIPPED, "سبب", __import__("time").time())
    kinds = [m["kind"] for m in chat.history(conn, "home")["messages"]]
    assert "approval" not in kinds
