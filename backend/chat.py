"""The assistant chat: the app's first page, like a messaging app with WattWise.

The owner writes (or taps a ready-made question) and WattWise answers. The agent
also writes on its own: its approval requests and its warnings show up in the
same conversation, so it feels like the agent is texting the owner.

How a message is understood:
  - With a working Claude key (and internet, budget and the hourly brake allow it), Claude
    answers every message as an agent with tools (_claude below, tools in llm.chat_tools):
    it reads the real data and can prepare plans, set the goal or attach the report.
  - Otherwise (or if Claude fails), the rules below answer. They work offline:
  - "why is my bill like this?"      -> assistant.why_bill (measured numbers)
  - "what is on now?"                -> devices that are on, biggest first
  - "turn off what runs in empty rooms" -> a plan for those devices
  - "turn off / on / schedule X"     -> assistant.parse_command (Policy Guard checks each item)
  - "keep my bill under 25 JD"       -> actions.set_goal
  - "how much did I save?"           -> measured savings only
  - "weekly report"                  -> links to the report
  - an attached bill (photo or PDF)  -> bill_reader.from_photo (say_file below)
  - anything else                    -> a short help text with ready-made questions

Nothing here switches a device. A plan waits for the owner's "yes" (confirm),
and then assistant.run_command parses the same text again on the server and
runs only what the Policy Guard allows. Follow-ups such as "turn it off" use the
last device the conversation talked about ("focus").
"""

import json
import re
import time

from backend import actions, assistant, bill_reader, db, forecast, llm, schedules, state, weather
from backend.actions import ActionError, require_site
from backend.assistant import norm

MAX_TEXT = 300
HISTORY_LIMIT = 60
AGENT_LOOKBACK_S = 24 * 3600   # the agent's own messages (approvals, warnings) from the last day

# ---------- storage ----------


def _add(conn, site: str, role: str, kind: str, text: str, data: dict | None = None,
         ts: float | None = None) -> int:
    cur = conn.execute("INSERT INTO assistant_chat (site, ts, role, kind, text, data) VALUES (?,?,?,?,?,?)",
                       (site, ts or time.time(), role, kind, text, json.dumps(data or {}, ensure_ascii=False)))
    return cur.lastrowid


def _since(conn, site: str) -> float:
    """Start of the current conversation ("محادثة جديدة" moves it)."""
    return db.get_state(conn, f"chat_since:{site}", 0.0)


def _clock(ts: float) -> str:
    return time.strftime("%H:%M", time.localtime(ts))


def _stored(conn, site: str) -> list[dict]:
    rows = db.rows(conn.execute(
        "SELECT * FROM assistant_chat WHERE site=? AND ts>=? ORDER BY id DESC LIMIT ?",
        (site, _since(conn, site), HISTORY_LIMIT)))
    out = []
    for r in reversed(rows):
        data = json.loads(r["data"] or "{}")
        out.append({"id": f"m{r['id']}", "ts": r["ts"], "clock": _clock(r["ts"]), "role": r["role"],
                    "kind": r["kind"], "text": r["text"], "data": data,
                    "suggestions": data.pop("suggestions", [])})
    return out


def _agent_messages(conn, site: str) -> list[dict]:
    """What the agent said on its own: approval requests (with their outcome) and warnings."""
    since = max(_since(conn, site), time.time() - AGENT_LOOKBACK_S)
    now = time.time()
    out = []
    for a in db.rows(conn.execute(
            "SELECT a.*, d.name AS device_name FROM approvals a LEFT JOIN devices d ON d.site=a.site AND d.id=a.device_id "
            "WHERE a.site=? AND a.created_ts>=? AND a.status NOT IN ('blocked', 'skipped') ORDER BY a.id DESC LIMIT 10",
            (site, since))):
        details = json.loads(a["details"] or "{}")
        out.append({"id": f"a{a['id']}", "ts": a["created_ts"], "clock": _clock(a["created_ts"]), "role": "agent",
                    "kind": "approval", "text": a["title"],
                    "data": {"approval_id": a["id"], "status": a["status"], "reason": a["reason"],
                             "device_name": a["device_name"], "turn_on": bool(a["turn_on"]),
                             "alternative": details.get("alternative"), "saving_jod_per_hour": details.get("saving_jod_per_hour"),
                             "expires_in_s": max(0, round(a["expires_ts"] - now)) if a["status"] == "pending" else 0,
                             "power_before": a["power_before"], "power_after": a["power_after"],
                             "verified": a["verified_ts"] is not None},
                    "suggestions": ["ليش؟", "شو البديل؟"] if a["status"] == "pending" else []})
    for al in db.rows(conn.execute(
            "SELECT * FROM alerts WHERE site=? AND ts>=? ORDER BY id DESC LIMIT 10", (site, since))):
        out.append({"id": f"x{al['id']}", "ts": al["ts"], "clock": al["clock"] or _clock(al["ts"]), "role": "agent",
                    "kind": "alert", "text": al["title"],
                    "data": {"alert_id": al["id"], "body": al["body"], "level": al["level"], "alert_kind": al["kind"],
                             "active": bool(al["active"]), "user_state": al["user_state"], "device_id": al["device_id"]},
                    "suggestions": []})
    return out


def history(conn, site: str) -> dict:
    require_site(site)
    msgs = sorted(_stored(conn, site) + _agent_messages(conn, site), key=lambda m: m["ts"])
    return {"messages": msgs[-HISTORY_LIMIT:], "starters": starters(conn, site),
            "brain": llm.status(conn)["mode"]}


def new_chat(conn, site: str) -> dict:
    """Start an empty conversation. Old messages stay in the database (and the audit log)."""
    require_site(site)
    db.set_state(conn, f"chat_since:{site}", time.time())
    db.set_state(conn, f"chat_focus:{site}", None)
    return history(conn, site)


# ---------- ready-made questions for the empty chat ----------

def _arabic_digits(n: int) -> str:
    return str(n).translate(str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩"))


def starters(conn, site: str) -> list[dict]:
    devs = [d for d in db.devices(conn, site) if d["allow"] and d["tier"] == "T1"]
    sched_dev = next((d for d in devs if d["kind"] == "heater"), None) or next((d for d in devs if d["kind"] == "light"), None)
    proj = actions.projected_bill(conn, site)
    goal_text = (f"بدي فاتورتي تحت {_arabic_digits(int(proj * 0.85))} دينار" if proj and proj * 0.85 >= 5
                 else "وفّر ١٥٪ من الفاتورة هالشهر")
    out = [
        {"icon": "receipt", "title": "ليش فاتورتي هيك؟", "sub": "تحليل من أرقام العدّاد", "text": "ليش فاتورتي هيك؟"},
        {"icon": "plug", "title": "شو الشغّال هلّق؟", "sub": "الأجهزة اللي بتسحب كهربا", "text": "شو الشغّال هلّق؟"},
        {"icon": "bolt", "title": "طفّي اللي بالغرف الفاضية", "sub": "بعرض الخطة وبستنى موافقتك",
         "text": "طفّي الأجهزة اللي بالغرف الفاضية"},
        {"icon": "target", "title": goal_text, "sub": "هدف للشهر وخطة", "text": goal_text},
    ]
    if sched_dev:
        name = sched_dev["name"]
        out.append({"icon": "clock", "title": f"شغّل {name} من ٦ لـ ٧ الصبح", "sub": "جدول بوقت محدّد",
                    "text": f"شغّل {name} من ٦ لـ ٧"})
    out.append({"icon": "report", "title": "كم وفّرت لحد هلّق؟", "sub": "دينار وكغ CO₂ مُقاس", "text": "كم وفّرت لحد هلّق؟"})
    return out


# ---------- understanding a message ----------

_QUESTION = r"شو|ايش|شنو|مين|كم|وين|ليش|ليه|لماذا|ماذا|هل|\?|؟"
_RUNNING = r"شغال|بيشتغل|يشتغل|مشغل|بيصرف|يصرف|بيسحب|يسحب|اكثر جهاز"
_EMPTY = r"فاضي|فارغ|ما فيها حدا|ما حدا|مافي حدا"
_WHY = r"^(ليش|ليه|لماذا|ليش\s*؟|ليه\s*؟|لماذا\s*؟)\s*[؟?]?$"
_ALT = r"البديل|شو بديل|في بديل"
_GOAL_WORDS = r"بدي|بدنا|اريد|خلي|هدف|تحت|ما تتعدي|ما تزيد|اقل من|وفر|نزل|\bsave|\bunder"
_CANCEL_GOAL = r"(الغي|الغ|الغاء|لغي|وقف|اوقف|بطل|شيل|امسح|احذف|كنسل|cancel|stop)\s*(ال)?هدف"
_HELLO = r"^(مرحبا|هلا|اهلا|السلام عليكم|السلام|هاي|hi|hello|مساعده|ساعدني|شو بتقدر تعمل|شو بتعمل|help)\W*$"


def _focus(conn, site: str) -> dict | None:
    fid = db.get_state(conn, f"chat_focus:{site}", None)
    return db.device(conn, site, fid) if fid else None


def _set_focus(conn, site: str, device_id: str | None) -> None:
    db.set_state(conn, f"chat_focus:{site}", device_id)


def say(conn, site: str, text: str) -> dict:
    """The owner wrote a message. Stores it, answers it, returns the new messages."""
    require_site(site)
    text = (text or "").strip()[:MAX_TEXT]
    if not text:
        raise ActionError("اكتب رسالة.")
    first = _add(conn, site, "user", "text", text)
    _answer(conn, site, text)
    return {"messages": [m for m in _stored(conn, site) if int(m["id"][1:]) >= first]}


def say_file(conn, site: str, file_b64: str) -> dict:
    """The owner attached a bill (photo or PDF). Reads it and answers with the analysis; the file is never stored."""
    require_site(site)
    sent = time.time()
    # Read first, write after: reading can take a minute, and a write here would lock the
    # database for the meter readings that keep coming in.
    r = bill_reader.from_photo(conn, site, file_b64)
    first = _add(conn, site, "user", "file", "أرسلت فاتورة", ts=sent)
    if r.get("needs_manual"):
        _reply(conn, site, "text", r["message"], {"open_bill": True}, ["ليش فاتورتي هيك؟"])
    else:
        _bill_message(conn, site, r)
    return {"messages": [m for m in _stored(conn, site) if int(m["id"][1:]) >= first]}


def _bill_message(conn, site: str, r: dict) -> int:
    b = r["bill"]
    parts = [f"{b['kwh']:g} ك.و.س" if b["kwh"] is not None else None,
             f"{b['days']} يوم" if b["days"] else None,
             f"{b['amount_jod']:g} دينار" if b["amount_jod"] is not None else None]
    read = "، ".join(p for p in parts if p)
    text = f"قرأت فاتورتك: {read}." if read else "شفت الفاتورة، بس الأرقام مش واضحة فيها. صوّرها أقرب وبإضاءة أحسن."
    sugg = ["ليش فاتورتي هيك؟", "شو الشغّال هلّق؟"]
    if b["amount_jod"] and b["amount_jod"] * 0.85 >= 5:
        sugg.insert(0, f"بدي فاتورتي تحت {_arabic_digits(int(b['amount_jod'] * 0.85))} دينار")
    return _reply(conn, site, "bill", text,
                  {k: r[k] for k in ("bill", "explanation", "checks", "ideas", "note")}, sugg)


def _answer(conn, site: str, text: str) -> None:
    if llm.available(conn) and _claude(conn, site):
        return
    t = norm(text).lower().strip()
    pending = actions.pending_approval(conn, site)
    if re.search(_HELLO, t):
        return _help(conn, site, "أهلين! أنا مساعد WattWise.")
    if re.search(_WHY, t) and pending:
        return _reply(conn, site, "text", pending["reason"], suggestions=["شو البديل؟", "شو الشغّال هلّق؟"])
    if re.search(_ALT, t) and pending:
        alt = json.loads(pending["details"] or "{}").get("alternative") or "إذا رفضت، بيضل الجهاز زي ما هو وما بنعمل إشي."
        return _reply(conn, site, "text", alt, suggestions=["ليش؟"])
    if re.search(_CANCEL_GOAL, t):
        return _cancel_goal(conn, site)
    off = bool(re.search(assistant.OFF_WORDS, t))
    if off and re.search(_EMPTY, t):
        return _empty_rooms_plan(conn, site)
    has_number = bool(re.search(r"\d", t))
    asks_why = bool(re.search(r"ليش|ليه|لماذا", t))
    if has_number and not asks_why and re.search(_GOAL_WORDS, t) and (
            assistant.read_goal(text) or assistant.read_goal_percent(text) or assistant.read_saving_jd(text)):
        return _goal(conn, site, text)
    if re.search(_QUESTION, t) and re.search(_RUNNING, t) and not off:
        return _running(conn, site)
    if "فاتور" in t and not has_number:
        return _why_bill(conn, site)
    if re.search(r"وفرت|وفرنا|التوفير|توفيري|كم وفر", t) and not has_number:
        return _savings(conn, site)
    if "تقرير" in t:
        return _report(conn, site)
    if off or re.search(assistant.ON_WORDS, t) or re.search(r"\bمن\s*\d", t):
        return _command(conn, site, text)
    also = _also(conn, site, text)
    if also is not None:
        return also
    return _free(conn, site, text)


def _also(conn, site: str, text: str) -> int | None:
    """'وكمان الإنارة' after a plan: the same action on another device (same room as before if needed)."""
    verb = db.get_state(conn, f"chat_verb:{site}", None)
    if not verb:
        return None
    rest = re.sub(r"^\s*(و?كمان|و?برضه|وايضا|ايضا)\s*", "", text.strip())
    for cmd in [f"{verb} {rest}"] + ([f"{verb} {rest} {f['room_name']}"] if (f := _focus_room(conn, site)) else []):
        if assistant.parse_command(conn, site, cmd)["items"]:
            return _plan_message(conn, site, "تمام، هاي الخطة:", [cmd])
    return None


def _focus_room(conn, site: str) -> dict | None:
    f = _focus(conn, site)
    if not f:
        return None
    room = next((r for r in db.rooms(conn, site) if r["id"] == f["room"]), None)
    return room and {"room_name": room["name"]}


def _reply(conn, site: str, kind: str, text: str, data: dict | None = None, suggestions: list[str] | None = None) -> int:
    return _add(conn, site, "agent", kind, text, {**(data or {}), "suggestions": suggestions or []})


def _help(conn, site: str, head: str) -> int:
    return _reply(conn, site, "text",
                  head + " بقدر أشرح فاتورتك، أحكيلك شو الشغّال هلّق، أطفّي أو أشغّل أو أجدول جهاز بعد موافقتك، "
                         "وأحطّلك هدف للشهر. جرّب وحدة من هدول:",
                  suggestions=[s["text"] for s in starters(conn, site)[:3]])


def _why_bill(conn, site: str) -> int:
    w = assistant.why_bill(conn, site)
    s = state.build(conn, site)
    total = sum(b["jod"] for b in s["breakdown"]) or 0
    bars = [{"name": b["name"], "jod": b["jod"], "share": round(b["jod"] / total * 100) if total else 0}
            for b in s["breakdown"][:3]]
    focus = _waste_devices(s)[:1] or sorted((d for d in s["devices"] if d["is_on"] and d["tier"] == "T1" and d["allow"]),
                                            key=lambda d: -d["est_w"])[:1]
    sugg = ["شو الشغّال هلّق؟"]
    if focus:
        _set_focus(conn, site, focus[0]["id"])
        sugg.insert(0, f"طفّي {focus[0]['name']}")
    sugg.append("كم وفّرت لحد هلّق؟")
    text = f"فاتورتك لحد اليوم {s['bill']['bill_now']:g} دينار. {w['headline']}"
    return _reply(conn, site, "why", text,
                  {"bars": bars, "causes": w["causes"], "action": w["action"], "note": w["note"]}, sugg)


def _waste_devices(s: dict) -> list[dict]:
    """Devices that are on (and may be switched) in rooms whose PIR says empty."""
    empty = {r["id"] for r in s["rooms"] if r["occupied"] is False}
    return sorted((d for d in s["devices"] if d["is_on"] and d["room"] in empty and d["tier"] == "T1"
                   and d["allow"] and not d["sensitive"] and d["kind"] not in ("ev", "pump")),
                  key=lambda d: -d["est_w"])


def _running(conn, site: str) -> int:
    s = state.build(conn, site)
    on = sorted((d for d in s["devices"] if d["is_on"]), key=lambda d: -d["est_w"])
    if not on:
        return _reply(conn, site, "text", "ولا جهاز شغّال هلّق.", suggestions=["ليش فاتورتي هيك؟"])
    empty = {r["id"] for r in s["rooms"] if r["occupied"] is False}
    items = [{"name": d["name"], "room": d["room_name"], "w": d["est_w"], "empty_room": d["room"] in empty,
              "protected": d["tier"] == "T2"} for d in on[:6]]
    total = sum(d["est_w"] for d in on)
    text = f"شغّال هلّق {len(on)} أجهزة، مجموعهم تقريبًا {total} واط."
    waste = _waste_devices(s)
    sugg, warn = [], None
    if waste:
        _set_focus(conn, site, waste[0]["id"])
        warn = f"انتبه: {waste[0]['name']} شغّال والغرفة فاضية."
        sugg.append(f"طفّي {waste[0]['name']}")
    sugg += ["ليش فاتورتي هيك؟", "كم وفّرت لحد هلّق؟"]
    return _reply(conn, site, "devices", text, {"items": items, "more": max(0, len(on) - len(items)), "warning": warn}, sugg)


def _plan_message(conn, site: str, intro: str, commands: list[str]) -> int:
    """Parse each command, keep the items the Policy Guard checked, and wait for the owner's yes."""
    items, kept = [], []
    for c in commands:
        r = assistant.parse_command(conn, site, c)
        if r["items"]:
            items += r["items"]
            kept.append(c)
    if not items:
        return _reply(conn, site, "text", "ما لقيت إشي أقدر أعمله بهالأمر.", suggestions=["شو الشغّال هلّق؟"])
    ok = any(i["ok"] for i in items)
    verb = re.search(assistant.OFF_WORDS + "|" + assistant.ON_WORDS, norm(kept[0]))
    if verb:
        db.set_state(conn, f"chat_verb:{site}", "أطفئ" if re.fullmatch(assistant.OFF_WORDS, verb.group(0)) else "شغّل")
    if len(items) == 1:
        _set_focus(conn, site, items[0]["device_id"])
    head = intro if ok else "ما بقدر أنفّذ هالأمر:"
    return _reply(conn, site, "plan", head, {"items": items, "commands": kept, "state": "open" if ok else "refused"},
                  [] if ok else ["شو الشغّال هلّق؟"])


def _empty_rooms_plan(conn, site: str) -> int:
    waste = _waste_devices(state.build(conn, site))
    if not waste:
        return _reply(conn, site, "text", "ما في ولا جهاز شغّال بغرفة فاضية هلّق. كل إشي تمام.",
                      suggestions=["شو الشغّال هلّق؟", "ليش فاتورتي هيك؟"])
    return _plan_message(conn, site, "هاي الأجهزة شغّالة بغرف فاضية. فحصها حارس الأمان، أكّد قبل ما أطفّيها:",
                         [f"أطفئ {d['name']}" for d in waste[:5]])


def _command(conn, site: str, text: str) -> int:
    r = assistant.parse_command(conn, site, text)
    focus = _focus(conn, site)
    if not r["items"] and focus and not r.get("kept"):
        # "طفّيه" / "شغّله بعد نص ساعة": the device we were just talking about.
        r = assistant.parse_command(conn, site, f"{text} {focus['name']}")
        if r["items"]:
            return _plan_message(conn, site, f"قصدك {focus['name']}؟ هاي الخطة:", [f"{text} {focus['name']}"])
    if not r["items"]:
        return _reply(conn, site, "text", r["clarify"] or "ما فهمت الأمر.", suggestions=["شو الشغّال هلّق؟"])
    return _plan_message(conn, site, "تمام، هاي الخطة:", [text])


def _goal(conn, site: str, text: str) -> int:
    g = actions.set_goal(conn, site, text, None)
    plan = db.get_state(conn, f"plan:{site}", {}) or {}
    proj = actions.projected_bill(conn, site)
    head = plan.get("summary") or "تمام، حطّيت الهدف."
    if g.get("bill_target_jd") and proj:
        head += f" المتوقع لآخر الشهر {proj:.1f} دينار، والهدف {g['bill_target_jd']:g}."
    head += " رح أراقب، وإذا لقيت هدر رح أبعتلك هون تطلب موافقتك."
    return _reply(conn, site, "goal", head, {"steps": plan.get("steps", [])},
                  ["طفّي الأجهزة اللي بالغرف الفاضية", "ليش فاتورتي هيك؟"])


def _cancel_goal(conn, site: str) -> int:
    try:
        r = actions.cancel_goal(conn, site)
    except ActionError as e:
        return _reply(conn, site, "text", str(e), suggestions=["وفّر ١٥٪ من الفاتورة هالشهر"])
    text = f"تمام، ألغيت الهدف «{r['goal']}». وقفت شغلي عليه"
    text += "، وألغيت طلب الموافقة اللي كان مستنّيك." if r["pending_cancelled"] else "."
    text += " الأجهزة بتضل زي ما هي، وبتقدر تعطيني هدف جديد وقت ما بدك."
    return _reply(conn, site, "text", text, suggestions=["شو الشغّال هلّق؟"])


def _savings(conn, site: str) -> int:
    sv = state.build(conn, site)["savings"]
    if not sv["kwh"]:
        text = ("لسا ما في توفير مُقاس. بنحسب التوفير بس بعد ما توافق على إطفاء جهاز "
                "والعدّاد يأكّد إنه الاستهلاك نزل. ما بنخمّن أرقام.")
    else:
        co2 = f"، و{sv['co2_kg']:g} كغ CO₂" if sv["co2_kg"] is not None else ""
        text = (f"وفّرنا لحد هلّق {sv['jod']:g} دينار ({sv['kwh']:g} ك.و.س{co2}). "
                f"اليوم لحاله: {sv['today_jod']:g} دينار. هاي أرقام أكّدها العدّاد بعد كل إطفاء.")
    return _reply(conn, site, "savings", text, {"savings": {k: sv[k] for k in ("jod", "kwh", "co2_kg", "today_jod")}},
                  ["اعطيني تقرير الأسبوع", "طفّي الأجهزة اللي بالغرف الفاضية"])


def _report(conn, site: str) -> int:
    return _reply(conn, site, "report", "جهّزتلك التقرير: التوفير المُقاس، الموافقات، وسجلّ القرارات.",
                  {"html": f"/api/sites/{site}/report", "txt": f"/api/sites/{site}/weekly.txt"},
                  ["كم وفّرت لحد هلّق؟"])


def _free(conn, site: str, text: str) -> int:
    """Not understood by the rules (and Claude is not available): show what we can do."""
    return _help(conn, site, "ما فهمت عليك منيح.")


# ---------- Claude as the chat agent ----------

def _history_for_model(conn, site: str) -> list[dict]:
    """The conversation as the model sees it: text, plans with their state, the agent's own messages."""
    msgs = sorted(_stored(conn, site) + _agent_messages(conn, site), key=lambda m: m["ts"])[-14:]
    out = []
    for m in msgs:
        x = {"from": "owner" if m["role"] == "user" else "wattwise", "time": m["clock"], "text": m["text"]}
        d = m["data"]
        if m["kind"] == "plan":
            x["plan"] = {"state": d.get("state"), "items": [f"{i['label']} ({'مسموح' if i['ok'] else 'مرفوض: ' + i['why']})"
                                                           for i in d.get("items", [])]}
        elif m["kind"] == "bill":
            x["bill_from_file"] = {k: d.get(k) for k in ("bill", "explanation", "checks", "ideas")}
        elif m["kind"] == "approval":
            x["approval_request"] = {"status": d.get("status"), "reason": d.get("reason")}
        elif m["kind"] == "alert":
            x["warning"] = d.get("body")
        out.append(x)
    return out


def _tool_data(conn, site: str, name: str) -> dict:
    """Read-only answers for the model's read tools."""
    if name in ("read_home", "read_bill", "read_savings", "read_alerts"):
        s = state.build(conn, site)
    if name == "read_home":
        empty = {r["id"] for r in s["rooms"] if r["occupied"] is False}
        return {"data_source": s["source"], "clock": s["clock"], "meter_online": s["online"],
                "power_w": s["meter"]["power_w"], "agent": {k: s["agent"][k] for k in ("phase", "estop", "safe_mode")},
                "rooms": [{"id": r["id"], "name": r["name"], "occupied": r["occupied"], "temp_c": r["temp_c"],
                           "window_open": r["window_open"], "power_w": r["power_w"]} for r in s["rooms"]],
                "devices": [{"id": d["id"], "name": d["name"], "room": d["room_name"], "kind": d["kind"], "on": d["is_on"],
                             "watts": d["est_w"], "rated_watts": d["signature_w"], "protected": d["tier"] == "T2",
                             "agent_may_switch": d["allow"] and d["tier"] == "T1" and not d["sensitive"],
                             "in_empty_room": d["room"] in empty} for d in s["devices"]]}
    if name == "read_bill":
        b = s["bill"]
        w = assistant.why_bill(conn, site)
        return {"bill_now_jod": b["bill_now"], "bill_projected_jod": b["bill_projected"], "kwh_now": b["kwh_now"],
                "projected_kwh": b["projected_kwh"], "price_next_kwh_jod": b["price_jod_per_kwh"],
                "tier_message": b["message"], "tariff_type": b["type"], "where_money_goes": s["breakdown"],
                "goal": s["goal"], "causes": w["causes"], "note": w["note"]}
    if name == "read_savings":
        sv = s["savings"]
        return {k: sv[k] for k in ("kwh", "jod", "co2_kg", "today_kwh", "today_jod", "rate_w", "rate_jod_per_hour")} | {
            "mv": s.get("mv")}
    if name == "read_alerts":
        return {"pending_approval": s["pending"], "last_answered": s["last_approval"],
                "open_warnings": [a for a in s["alerts"]["items"] if a["active"] and not a["user_state"]]}
    if name == "read_schedules":
        lst = schedules.listing(conn, site)
        return {"schedules": [{k: x[k] for k in ("device_name", "on_time", "off_time", "enabled", "days_text")}
                              for x in lst["schedules"]],
                "timers": [{k: x[k] for k in ("device_name", "turn_on", "minutes_left")} for x in lst["timers"]]}
    if name == "get_weather":
        return weather.get_weather()
    if name == "forecast_load":
        return forecast.cached(conn, site) or {"available": False}
    return {"error": f"unknown tool {name}"}


def _claude(conn, site: str) -> bool:
    """Claude answers the newest message, using tools. False if it could not (the rules answer instead)."""
    devices = db.devices(conn, site)
    turn = {"plan": None, "report": False, "goal": None}

    def call(name: str, inp: dict) -> dict:
        if name == "propose_actions":
            items = []
            for it in inp.get("items", [])[:8]:
                d = next((x for x in devices if x["id"] == it.get("device_id")), None)
                if d:
                    items.append(assistant.plan_item(conn, site, d, it.get("action", ""), it.get("minutes"),
                                                     it.get("turn_on"), it.get("on_time"), it.get("off_time")))
            turn["plan"] = items
            return {"prepared": [{"label": i["label"], "allowed": i["ok"], "reason_if_refused": i["why"]} for i in items],
                    "note": "Nothing runs until the owner presses yes."}
        if name == "set_goal":
            g = actions.set_goal(conn, site, str(inp.get("text_ar", "")).strip() or "هدف", inp.get("bill_target_jd"))
            plan = db.get_state(conn, f"plan:{site}", {}) or {}
            turn["goal"] = plan.get("steps", [])
            return {"saved": True, "bill_target_jd": g.get("bill_target_jd"), "plan_steps": plan.get("steps", [])}
        if name == "cancel_goal":
            try:
                return actions.cancel_goal(conn, site)
            except ActionError as e:
                return {"cancelled": False, "reason": str(e)}
        if name == "show_report":
            turn["report"] = True
            return {"ok": True}
        try:
            return _tool_data(conn, site, name)
        except ActionError as e:
            return {"error": str(e)}

    context = {"now": time.strftime("%Y-%m-%d %H:%M"), "site": site, "conversation": _history_for_model(conn, site)}
    try:
        out, result = llm.chat_agent(llm.get_provider(), context, [d["id"] for d in devices], call)
        llm.add_spend(conn, result)
    except (llm.ProviderError, ActionError) as e:
        llm.mark_down()
        db.audit(conn, site, "T0", "system", "llm_fallback", f"لم يردّ النموذج في المحادثة ({type(e).__name__})، فأكملنا بالقواعد.")
        return False
    if not out:
        return False
    data = {"by": "llm"}
    kind = "text"
    if turn["plan"]:
        ok = any(i["ok"] for i in turn["plan"])
        kind = "plan"
        data.update(items=turn["plan"], actions=True, state="open" if ok else "refused")
        if len(turn["plan"]) == 1:
            _set_focus(conn, site, turn["plan"][0]["device_id"])
    elif turn["report"]:
        kind = "report"
        data.update(html=f"/api/sites/{site}/report", txt=f"/api/sites/{site}/weekly.txt")
    elif turn["goal"] is not None:
        kind = "goal"
        data["steps"] = turn["goal"]
    _reply(conn, site, kind, out["text"], data, out["suggestions"])
    return True


# ---------- the owner's answer to a plan ----------

def _plan_row(conn, site: str, msg_id: int) -> tuple[dict, dict]:
    row = db.one(conn.execute("SELECT * FROM assistant_chat WHERE id=? AND site=? AND kind='plan'", (msg_id, site)))
    if not row:
        raise ActionError("الرسالة غير موجودة.")
    data = json.loads(row["data"] or "{}")
    if data.get("state") != "open":
        raise ActionError("تمّ الردّ على هذه الخطة من قبل.")
    return row, data


def _save_data(conn, msg_id: int, data: dict) -> None:
    conn.execute("UPDATE assistant_chat SET data=? WHERE id=?", (json.dumps(data, ensure_ascii=False), msg_id))


def confirm(conn, site: str, msg_id: int) -> dict:
    """The owner pressed "نعم، نفّذ". Each command is parsed again and checked again before it runs."""
    require_site(site)
    _, data = _plan_row(conn, site, msg_id)
    done, refused = [], []
    if data.get("actions"):
        # A plan Claude prepared: every item is checked again against the devices as they are now.
        items = [assistant.recheck(conn, site, i) for i in data.get("items", []) if i.get("ok")]
        done = assistant.run_items(conn, site, items)
        refused = [f"{i['label']}: {i['why']}" for i in items if not i["ok"]]
        if done:
            db.audit(conn, site, "MANUAL", "human", "chat_plan",
                     f"خطة من المحادثة (اقترحها Claude) ← {'، '.join(done)}. أكّدها المستخدم، ووافق حارس السياسات.")
    for c in data.get("commands", []):
        r = assistant.run_command(conn, site, c)
        done += r["done"]
        refused += [f"{i['label']}: {i['why']}" for i in r["items"] if not i["ok"]]
    data.update(state="done", done=done)
    _save_data(conn, msg_id, data)
    if done:
        text = "تم: " + "، ".join(done) + ". رح أتأكّد من العدّاد إنه الاستهلاك نزل."
        if refused:
            text += " وما نفّذت: " + "؛ ".join(refused)
    else:
        text = "ما تنفّذ إشي. " + "؛ ".join(refused)
    _reply(conn, site, "text", text, suggestions=["كم وفّرت لحد هلّق؟", "شو الشغّال هلّق؟"])
    return {"messages": [m for m in _stored(conn, site) if int(m["id"][1:]) >= msg_id]}


def cancel(conn, site: str, msg_id: int) -> dict:
    """The owner pressed "لا": nothing runs."""
    require_site(site)
    _, data = _plan_row(conn, site, msg_id)
    data["state"] = "cancelled"
    _save_data(conn, msg_id, data)
    _reply(conn, site, "text", "تمام، ما عملت إشي.", suggestions=["شو الشغّال هلّق؟"])
    return {"messages": [m for m in _stored(conn, site) if int(m["id"][1:]) >= msg_id]}
