"""The assistant chat: rules first, nothing switches without the owner's yes, Policy Guard still decides."""

import pytest

from backend import actions, chat, db, llm
from backend.actions import ActionError
from tests.test_bill_reader import PNG, FakeVision, bill
from tests.test_flow import conn, make_waste, reading  # noqa: F401  (pytest fixture)
from tests.test_llm import FakeProvider


def last(conn, site="home"):
    return chat.history(conn, site)["messages"][-1]


def device(conn, did):
    return db.device(conn, "home", did)


def test_why_bill_answers_with_measured_numbers(conn):
    actions.ingest(conn, reading(1500))
    out = chat.say(conn, "home", "ليش فاتورتي هيك؟")
    assert [m["role"] for m in out["messages"]] == ["user", "agent"]
    m = out["messages"][-1]
    assert m["kind"] == "why" and "دينار" in m["text"]
    assert m["suggestions"]


def test_running_lists_devices_and_flags_empty_room(conn):
    actions.ingest(conn, reading(2500, bedroom_occupied=False))
    m = chat.say(conn, "home", "شو الشغّال هلّق؟")["messages"][-1]
    assert m["kind"] == "devices" and m["data"]["items"]
    assert any(i["empty_room"] for i in m["data"]["items"])


def test_empty_rooms_plan_waits_for_yes_then_runs(conn):
    actions.ingest(conn, reading(2500, bedroom_occupied=False))
    assert device(conn, "bedAc")["is_on"]
    m = chat.say(conn, "home", "طفّي الأجهزة اللي بالغرف الفاضية")["messages"][-1]
    assert m["kind"] == "plan" and m["data"]["state"] == "open"
    assert any(i["device_id"] == "bedAc" and i["ok"] for i in m["data"]["items"])
    assert device(conn, "bedAc")["is_on"], "nothing switches before the yes"

    chat.confirm(conn, "home", int(m["id"][1:]))
    assert not device(conn, "bedAc")["is_on"]
    msgs = chat.history(conn, "home")["messages"]
    assert next(x for x in msgs if x["id"] == m["id"])["data"]["state"] == "done"
    assert msgs[-1]["text"].startswith("تم")
    with pytest.raises(ActionError):
        chat.confirm(conn, "home", int(m["id"][1:]))   # a plan runs once


def test_no_means_no_action(conn):
    actions.ingest(conn, reading(2500))
    m = chat.say(conn, "home", "أطفئ مكيّف غرفة النوم")["messages"][-1]
    chat.cancel(conn, "home", int(m["id"][1:]))
    assert device(conn, "bedAc")["is_on"]
    assert last(conn)["text"] == "تمام، ما عملت إشي."


def test_follow_up_uses_the_device_we_talked_about(conn):
    actions.ingest(conn, reading(2500, bedroom_occupied=False))
    chat.say(conn, "home", "شو الشغّال هلّق؟")           # focus: the AC in the empty bedroom
    m = chat.say(conn, "home", "طيب طفّيه")["messages"][-1]
    assert m["kind"] == "plan"
    assert [i["device_id"] for i in m["data"]["items"]] == ["bedAc"]


def test_critical_load_is_refused_in_chat(conn):
    actions.ingest(conn, reading(2500))
    m = chat.say(conn, "home", "أطفئ الثلاجة")["messages"][-1]
    assert m["kind"] == "plan" and m["data"]["state"] == "refused"
    assert not any(i["ok"] for i in m["data"]["items"])
    with pytest.raises(ActionError):
        chat.confirm(conn, "home", int(m["id"][1:]))
    assert device(conn, "fridge")["is_on"]


def test_goal_from_chat(conn):
    actions.ingest(conn, reading(2500))
    m = chat.say(conn, "home", "بدي فاتورتي تحت ٢٥ دينار")["messages"][-1]
    assert m["kind"] == "goal"
    assert actions.active_goal(conn, "home")["bill_target_jd"] == 25


def test_agent_approval_shows_in_chat_and_why_explains_it(conn):
    p = make_waste(conn)
    assert p
    msgs = chat.history(conn, "home")["messages"]
    a = next(x for x in msgs if x["kind"] == "approval")
    assert a["role"] == "agent" and a["data"]["status"] == "pending" and a["data"]["approval_id"] == p["id"]
    m = chat.say(conn, "home", "ليش؟")["messages"][-1]
    assert m["text"] == p["reason"]


def test_savings_are_never_invented(conn):
    actions.ingest(conn, reading(2500))
    m = chat.say(conn, "home", "كم وفّرت لحد هلّق؟")["messages"][-1]
    assert m["kind"] == "savings" and "لسا ما في توفير" in m["text"]


def test_unknown_text_without_llm_gets_help(conn):
    actions.ingest(conn, reading(2500))
    m = chat.say(conn, "home", "احكيلي نكتة")["messages"][-1]
    assert m["kind"] == "text" and m["suggestions"]


def test_unknown_text_with_llm_gets_model_reply(conn):
    actions.ingest(conn, reading(2500))
    llm.set_provider(FakeProvider(final=("reply", {"text_ar": "أنا بساعدك بالكهربا بس.", "suggestions_ar": ["ليش فاتورتي هيك؟"]})))
    m = chat.say(conn, "home", "احكيلي نكتة")["messages"][-1]
    assert m["text"] == "أنا بساعدك بالكهربا بس." and m["data"]["by"] == "llm"


def test_new_chat_starts_empty(conn):
    actions.ingest(conn, reading(2500))
    chat.say(conn, "home", "مرحبا")
    assert chat.history(conn, "home")["messages"]
    assert chat.new_chat(conn, "home")["messages"] == []
    assert len(chat.history(conn, "home")["starters"]) >= 5


def test_also_repeats_the_last_action_on_another_device(conn):
    actions.ingest(conn, reading(2500))
    chat.say(conn, "home", "أطفئ مكيّف الصالون")
    m = chat.say(conn, "home", "وكمان إنارة الصالون")["messages"][-1]
    assert m["kind"] == "plan"
    assert [(i["device_id"], i["action"]) for i in m["data"]["items"]] == [("livingLight", "off")]


# ---------- Claude as the chat agent (fake model, no network) ----------

class ScriptedClaude(llm.Provider):
    """Calls the given tools in order, then reply."""
    name, model = "fake", "fake-model"

    def __init__(self, calls, text="جهّزتلك الخطة، أكّد بالزر."):
        self.calls, self.text, self.seen = calls, text, {}

    def run(self, system, user, tools, call_tool, final_tools):
        assert "reply" in final_tools
        for name, inp in self.calls:
            self.seen[name] = call_tool(name, inp)
        return llm.RunResult(final_tool="reply", final_input={"text_ar": self.text, "suggestions_ar": ["كم وفّرت؟"]},
                             input_tokens=100, output_tokens=20)


def off(device_id):
    return {"device_id": device_id, "action": "off", "minutes": None, "turn_on": None, "on_time": None, "off_time": None}


def test_claude_reads_real_data_and_plans_but_runs_nothing(conn):
    actions.ingest(conn, reading(2500, bedroom_occupied=False))
    fake = ScriptedClaude([("read_home", {}), ("propose_actions", {"items": [off("bedAc")]})])
    llm.set_provider(fake)
    m = chat.say(conn, "home", "شو بتقترح؟")["messages"][-1]
    assert any(d["id"] == "bedAc" and d["in_empty_room"] for d in fake.seen["read_home"]["devices"])
    assert m["kind"] == "plan" and m["data"]["by"] == "llm" and m["data"]["state"] == "open"
    assert device(conn, "bedAc")["is_on"], "the model never switches anything"
    chat.confirm(conn, "home", int(m["id"][1:]))
    assert not device(conn, "bedAc")["is_on"]


def test_claude_plan_is_rechecked_before_running(conn):
    actions.ingest(conn, reading(2500, bedroom_occupied=False))
    llm.set_provider(ScriptedClaude([("propose_actions", {"items": [off("bedAc")]})]))
    m = chat.say(conn, "home", "طفّي مكيّف النوم")["messages"][-1]
    actions.human_toggle(conn, "home", "bedAc", False)   # switched off by hand after the plan, before the yes
    chat.confirm(conn, "home", int(m["id"][1:]))
    assert last(conn)["text"].startswith("ما تنفّذ")


def test_claude_cannot_plan_a_critical_load(conn):
    actions.ingest(conn, reading(2500))
    fake = ScriptedClaude([("propose_actions", {"items": [off("fridge")]})])
    llm.set_provider(fake)
    m = chat.say(conn, "home", "طفّي الثلاجة")["messages"][-1]
    assert fake.seen["propose_actions"]["prepared"][0]["allowed"] is False
    assert m["data"]["state"] == "refused"
    with pytest.raises(ActionError):
        chat.confirm(conn, "home", int(m["id"][1:]))
    assert device(conn, "fridge")["is_on"]


def test_claude_failure_falls_back_to_rules(conn):
    actions.ingest(conn, reading(2500))
    from tests.test_llm import FakeProvider
    llm.set_provider(FakeProvider(error=llm.ProviderError("down")))
    m = chat.say(conn, "home", "شو الشغّال هلّق؟")["messages"][-1]
    assert m["kind"] == "devices"          # the rules answered


# ---------- a bill attached in the chat ----------

def test_attached_bill_is_analysed_and_not_stored(conn):
    actions.ingest(conn, reading(800))
    llm.set_provider(FakeVision(bill()))
    msgs = chat.say_file(conn, "home", PNG)["messages"]
    assert [(m["role"], m["kind"]) for m in msgs] == [("user", "file"), ("agent", "bill")]
    assert "450" in msgs[1]["text"] and msgs[1]["data"]["checks"]
    assert PNG[:40] not in str(db.rows(conn.execute("SELECT * FROM assistant_chat")))
    # A later question ("why is it expensive?") reaches Claude together with the numbers of that bill.
    seen = [m for m in chat._history_for_model(conn, "home") if "bill_from_file" in m]
    assert seen[0]["bill_from_file"]["bill"]["kwh"] == 450


def test_attached_file_without_claude_offers_the_manual_form(conn):
    actions.ingest(conn, reading(800))
    m = chat.say_file(conn, "home", PNG)["messages"][-1]
    assert m["kind"] == "text" and m["data"]["open_bill"]


def test_bad_attachment_leaves_no_message(conn):
    with pytest.raises(ActionError):
        chat.say_file(conn, "home", "not base64!!")
    assert chat.history(conn, "home")["messages"] == []


def test_reading_a_bill_does_not_lock_the_database(conn):
    """The meter keeps sending readings while Claude reads the photo."""
    actions.ingest(conn, reading(800))
    conn.commit()

    class Slow(FakeVision):
        def read_image(self, *a):
            with db.connect() as other:
                other.execute("PRAGMA busy_timeout=0")
                actions.ingest(other, reading(900))
            return super().read_image(*a)

    llm.set_provider(Slow(bill()))
    assert chat.say_file(conn, "home", PNG)["messages"][-1]["kind"] == "bill"
