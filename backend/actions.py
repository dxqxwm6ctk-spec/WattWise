"""Everything that changes the system's state.

Both the web API (human actions) and the agent loop call these functions, so
every change goes through the same Policy Guard checks and the same audit log.
"""

import calendar
import json
import time

from backend import anomaly, billing, config, db, impact, keep_on, nilm, policy

# Approval statuses
PENDING, APPROVED, REJECTED, EXPIRED, BLOCKED, CANCELLED = (
    "pending", "approved", "rejected", "expired", "blocked", "cancelled")
SKIPPED = "skipped"   # the LLM planner decided not to ask about this device

# devices.agent_off values
AGENT_OFF_NONE, AGENT_OFF_UNVERIFIED, AGENT_OFF_VERIFIED = 0, 1, 2

GOAL_STEPS = [
    "قراءة العدّاد والحسّاسات والطقس",
    "تعلّم بصمة كل جهاز",
    "كشف الهدر بكل غرفة",
    "التخطيط واقتراح إجراء",
    "انتظار موافقة صاحب البيت",
    "التنفيذ عبر المقبس الذكي",
    "التحقق بالعدّاد وتحديث الفاتورة",
]


class ActionError(Exception):
    """A request that cannot be done. The message is Arabic, safe to show."""


# ---------- small state helpers ----------

def flag(conn, name: str, site: str) -> bool:
    return bool(db.get_state(conn, f"{name}:{site}", False))


# ---------- "room empty for how long before you tell me?" (set by the user) ----------

EMPTY_DELAY_MAX_MIN = 120


def empty_delay_s(conn, site: str) -> float:
    """How long a room must stay empty (PIR: no motion) before the agent tells the human.

    The user picks it (for example 5 or 10 minutes). Not set = config.WASTE_EMPTY_S
    (a few seconds, so the live demo reacts quickly).
    """
    v = db.get_state(conn, f"empty_delay_s:{site}", None)
    return float(v) if v else float(config.WASTE_EMPTY_S)


def set_empty_delay(conn, site: str, minutes: float) -> dict:
    require_site(site)
    try:
        minutes = float(minutes)
    except (TypeError, ValueError):
        raise ActionError("المدة غير مفهومة.")
    if minutes < 0 or minutes > EMPTY_DELAY_MAX_MIN:
        raise ActionError(f"اختر مدة من 0 إلى {EMPTY_DELAY_MAX_MIN} دقيقة.")
    db.set_state(conn, f"empty_delay_s:{site}", round(minutes * 60) or None)
    text = "فورًا (للعرض)" if not minutes else f"بعد {minutes:g} دقيقة من فراغ الغرفة"
    db.audit(conn, site, "T0", "human", "empty_delay", f"إعداد التنبيه: نخبرك {text}.")
    return {"ok": True, "minutes": minutes}


def set_phase(conn, site: str, phase: str) -> None:
    db.set_state(conn, f"phase:{site}", phase)


def get_phase(conn, site: str) -> str:
    return db.get_state(conn, f"phase:{site}", "normal")


def active_goal(conn, site: str) -> dict | None:
    return db.one(conn.execute(
        "SELECT * FROM goals WHERE site=? AND active=1 ORDER BY id DESC LIMIT 1", (site,)))


def pending_approval(conn, site: str) -> dict | None:
    return db.one(conn.execute(
        "SELECT * FROM approvals WHERE site=? AND status=? ORDER BY id DESC LIMIT 1", (site, PENDING)))


def require_site(site: str) -> None:
    if site not in config.load_sites():
        raise ActionError("هذا الموقع غير معروف.")


def require_device(conn, site: str, device_id: str) -> dict:
    d = db.device(conn, site, device_id)
    if not d:
        raise ActionError("هذا الجهاز غير موجود.")
    return d


# ---------- readings from the ESP32 or the simulator ----------

def ingest(conn, payload: dict) -> None:
    """Store one reading: the main meter plus each room's sensors."""
    site = payload["site"]
    require_site(site)
    now = time.time()
    meter = payload.get("meter")
    if meter is None:
        # Sensors only, no meter (e.g. the PZEM is out for repair). Store the room sensors and obey
        # the e-stop. With no meter reading the agent stays idle: no automatic action.
        _store_rooms(conn, site, payload.get("rooms", []), now)
        if payload.get("estop_pressed") and not flag(conn, "estop", site):
            emergency_stop(conn, site, by="device")
        return
    meter_ts = float(payload.get("meter_ts") or now)

    prev = db.latest_meter(conn, site)
    # Time step on the site's clock (the simulator runs faster than real time).
    dt_h = 0.0
    if prev and meter_ts > prev["meter_ts"]:
        dt_h = min(meter_ts - prev["meter_ts"], 600) / 3600

    devs = db.devices(conn, site)
    held_off_w = 0.0
    for d in devs:
        # NILM-lite attribution: a device that is on draws its learned signature.
        if d["is_on"] and dt_h:
            conn.execute("UPDATE devices SET energy_wh = energy_wh + ? WHERE site=? AND id=?",
                         (d["signature_w"] * dt_h, site, d["id"]))
        # A paused EV charge is only moved to later, not saved, so it is not counted.
        if d["agent_off"] == AGENT_OFF_VERIFIED and d["kind"] != "ev":
            held_off_w += d["signature_w"]

    # Measured savings: only for actions the meter has already confirmed.
    if held_off_w and dt_h:
        saved = db.get_state(conn, f"saved_wh:{site}", 0.0) + held_off_w * dt_h
        db.set_state(conn, f"saved_wh:{site}", saved)
        db.set_state(conn, f"saved_day:{site}",
                     impact.add_today(db.get_state(conn, f"saved_day:{site}", None), meter_ts, held_off_w * dt_h))

    power = float(meter["power_w"])
    conn.execute(
        "INSERT INTO meter_readings (site, ts, meter_ts, source, power_w, baseline_w, energy_kwh, "
        "voltage_v, current_a, freq_hz, pf) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (site, now, meter_ts, payload.get("source", "device"), power, power + held_off_w,
         meter.get("energy_kwh"), meter.get("voltage_v"), meter.get("current_a"), meter.get("freq_hz"),
         meter.get("pf")),
    )
    _store_rooms(conn, site, payload.get("rooms", []), now)

    from backend import ev   # local import: ev.py uses this module too
    ev.store_reading(conn, site, payload.get("ev"), meter_ts)

    # AI layer 1: is the meter reading what the known devices explain?
    rooms = payload.get("rooms", [])
    anomaly.observe(conn, site, power, meter_ts, occupied=any(r.get("occupied") for r in rooms),
                    learning=db.get_state(conn, f"learn:{site}", None) is not None)
    # Steps on the meter: recognise saved device fingerprints, flag unknown devices, teach mode.
    nilm.observe(conn, site, payload, now)

    # The physical emergency-stop button on the ESP32.
    if payload.get("estop_pressed") and not flag(conn, "estop", site):
        emergency_stop(conn, site, by="device")


def _store_rooms(conn, site: str, rooms: list, now: float) -> None:
    for r in rooms:
        conn.execute(
            "INSERT INTO room_readings (site, room_id, ts, temp_c, humidity, light, occupied, window_open) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (site, r["room_id"], now, r.get("temp_c"), r.get("humidity"), r.get("light"),
             None if r.get("occupied") is None else int(r["occupied"]),
             None if r.get("window_open") is None else int(r["window_open"])),
        )


def commands_for(conn, site: str) -> dict:
    """What the ESP32 / simulator should do now. Polled every second."""
    require_site(site)
    from backend import pump, smartplugs   # late import: they import this module
    devs = db.devices(conn, site)
    return {
        "relays": _relays(site, devs),
        "setpoints": {d["id"]: d["setpoint"] for d in devs if d["setpoint"] is not None},
        "approval_pending": pending_approval(conn, site) is not None,  # buzzer + yellow LED
        "alert_buzz": pump.buzz(conn, site),   # "forgot the pump?" warning nobody answered yet
        "estop": flag(conn, "estop", site),
        "safe_mode": flag(conn, "safe_mode", site),
        "scenario": db.get_state(conn, f"scenario:{site}", "normal"),
        # While the user adds a device in the app (simulator plugs in a matching load).
        "learning": _learning(conn, site),
        # Simulated WiFi smart plugs: their real watts, for the simulator's main meter.
        "plug_loads": smartplugs.sim_loads(conn, site),
        # Teach mode: the PZEM is on this room's breaker (simulator sends that circuit too).
        "room_meter": _room_meter(conn, site),
    }


def _relays(site: str, devs: list[dict]) -> dict:
    """Relay states by the id the firmware knows ("lamp", "fan").

    A relay channel follows the device that is plugged into it now: if the charger
    took the fan's socket (backend/swap.py), "fan" carries the charger's state, so
    the ESP32 needs no new firmware. A wired-in device moved off its relay is left out.
    """
    by_channel = {d["relay_channel"]: d["id"] for d in config.load_sites()[site]["devices"] if d.get("relay_channel")}
    out = {}
    for d in devs:
        if d["relay_channel"] is not None:
            out[by_channel.get(d["relay_channel"], d["id"])] = bool(d["is_on"])
        elif d["id"] not in by_channel.values():
            out[d["id"]] = bool(d["is_on"])
    return out


def _room_meter(conn, site: str) -> dict | None:
    from backend import teach   # teach imports actions
    return teach.room_meter(conn, site)


def _learning(conn, site: str) -> dict | None:
    s = db.get_state(conn, f"learn:{site}")
    if not s:
        return None
    return {"device_id": s["device_id"], "kind": s["kind"]}


# ---------- goal ----------

def projected_bill(conn, site: str) -> float | None:
    """This month's bill if consumption continues at the same pace (JD, energy charge only)."""
    meter = db.latest_meter(conn, site)
    if not meter or not meter.get("energy_kwh"):
        return None
    tariff = config.load_tariff()
    ttype = db.get_state(conn, f"tariff_type:{site}", tariff["default_type"])
    t = time.localtime(meter["meter_ts"])
    days = calendar.monthrange(t.tm_year, t.tm_mon)[1]
    elapsed = max(0.5, t.tm_mday - 1 + (t.tm_hour + t.tm_min / 60) / 24)
    return billing.bill_for(meter["energy_kwh"] / elapsed * days, tariff, ttype)


def set_goal(conn, site: str, text: str, bill_target_jd: float | None) -> dict:
    require_site(site)
    text = text.strip()
    if not text:
        raise ActionError("اكتب الهدف.")
    percent = saving_jd = None
    if bill_target_jd is None:
        # "تحت ٢٥ دينار" -> 25, "وفّر ٢٠٪" -> 20, "وفّر ١٠ دنانير" -> save 10
        from backend.assistant import read_goal, read_goal_percent, read_saving_jd
        bill_target_jd = read_goal(text)
        percent = read_goal_percent(text)
        saving_jd = read_saving_jd(text)
        projected = projected_bill(conn, site)
        if bill_target_jd is None and percent and projected:
            # "save 20%" becomes a bill target: this month's projected bill minus 20%.
            bill_target_jd = max(1.0, round(projected * (1 - percent / 100), 1))
        elif bill_target_jd is None and saving_jd and projected:
            # "save 10 JD" becomes a bill target: this month's projected bill minus 10 JD.
            bill_target_jd = max(1.0, round(projected - saving_jd, 1))
    conn.execute("UPDATE goals SET active=0 WHERE site=?", (site,))
    conn.execute("INSERT INTO goals (site, created_ts, text, bill_target_jd, active) VALUES (?,?,?,?,1)",
                 (site, time.time(), text, bill_target_jd))
    goal = active_goal(conn, site)
    from backend import goal as goal_reader   # rule-based reading of the goal (no LLM needed)
    intent = goal_reader.understand(conn, site, text, bill_target_jd)
    steps = goal_reader.plan_steps(intent)
    summary = goal_reader.summary(intent)
    if (percent or saving_jd) and bill_target_jd:
        asked = f"{percent:g}٪" if percent else f"{saving_jd:g} دينار"
        summary = (f"فهمت أنك تريد توفير {asked}: هدف فاتورة هذا الشهر "
                   f"{bill_target_jd:g} دينار بدل {projected_bill(conn, site):.1f}. "
                   "هذا هدف، أما التوفير الفعلي فنحسبه من العدّاد فقط.")
        summary = " ".join([summary, *intent["notes"]])
    db.set_state(conn, f"plan:{site}", {
        "goal_id": goal["id"], "by": "rules", "steps": steps, "summary": summary,
        "intent": intent,
        "focus": {"rooms": [r["id"] for r in intent["rooms"]], "kinds": intent["kinds"],
                  "protect": intent["protect"]},
    })
    # A question that is already on the phone about a device the new goal protects is withdrawn.
    waiting = pending_approval(conn, site)
    if waiting and not waiting["turn_on"]:
        asked_about = db.device(conn, site, waiting["device_id"])
        if asked_about and keep_on.by_goal(conn, site, asked_about):
            _close_pending(conn, site, CANCELLED)
    db.audit(conn, site, "T0", "agent", "goal_received",
             f"استلمت الهدف وقسّمته إلى {len(steps)} خطوات: " + " · ".join(steps),
             {"goal": text, "steps": steps, "intent": intent})
    if get_phase(conn, site) not in ("stopped",):
        set_phase(conn, site, "normal")
    return active_goal(conn, site)


def cancel_goal(conn, site: str) -> dict:
    """The owner cancels the goal, even while the agent is working on it.

    The agent stops: no new proposals, the plan is dropped, and a request still waiting
    on the phone is cancelled (it can no longer be approved). Devices the owner already
    approved stay as they are; the owner switches them back from the devices page.
    Old goals stay in the database for the report and the audit log.
    """
    require_site(site)
    goal = active_goal(conn, site)
    if not goal:
        raise ActionError("ما في هدف شغّال لإلغائه.")
    pending = pending_approval(conn, site)
    conn.execute("UPDATE goals SET active=0 WHERE site=?", (site,))
    db.set_state(conn, f"plan:{site}", None)
    _close_pending(conn, site, CANCELLED)
    if get_phase(conn, site) in ("analyzing", "pending", "executing", "rejected"):
        set_phase(conn, site, "normal")
    from backend import agent   # its in-memory jobs (analysis, LLM calls) for this site
    agent.forget(site)
    note = "، وأُلغي طلب الموافقة اللي كان مستنّي" if pending else ""
    db.audit(conn, site, "MANUAL", "human", "goal_cancelled",
             f"ألغى المستخدم الهدف «{goal['text']}»، فتوقّف الوكيل عن العمل عليه{note}.", {"goal": goal["text"]})
    return {"cancelled": True, "goal": goal["text"], "pending_cancelled": bool(pending)}


# ---------- human controls ----------

def human_toggle(conn, site: str, device_id: str, turn_on: bool, confirmed: bool = False) -> dict:
    d = require_device(conn, site, device_id)
    decision = policy.check_switch(d, turn_on, policy.HUMAN, None, plug=db.plug(conn, site, device_id))
    if not decision.allowed:
        db.audit(conn, site, "T2", "policy", "blocked",
                 f"محاولة تحكم بـ{d['name']} : مرفوضة برمجيًا. {decision.reason_ar}")
        raise ActionError(decision.reason_ar)

    if d["sensitive"] and not turn_on and not confirmed:
        raise ActionError("confirm_required")

    db.set_device(conn, site, device_id, is_on=int(turn_on), agent_off=AGENT_OFF_NONE)
    if d["sensitive"]:
        if not turn_on:
            db.set_state(conn, f"safe_mode:{site}", True)
            _close_pending(conn, site, EXPIRED)
            db.audit(conn, site, "MANUAL", "human", "manual_switch",
                     f"أطفأ المستخدم {d['name']}. دخل الوكيل الوضع الآمن: لا إجراء دون موافقة، وتبقى الأجهزة كما هي.")
            set_phase(conn, site, "offline")
        else:
            db.set_state(conn, f"safe_mode:{site}", False)
            db.audit(conn, site, "MANUAL", "human", "manual_switch",
                     f"شغّل المستخدم {d['name']}. عاد الاتصال وتطبيق الموافقة.")
            if get_phase(conn, site) == "offline":
                set_phase(conn, site, "normal")
    else:
        # A device added to the real lab has no relay: the button only records what the human did by hand.
        by_hand = (config.load_sites()[site]["source"] == "device" and d.get("relay_channel") is None
                   and db.plug(conn, site, device_id) is None)
        db.audit(conn, site, "MANUAL", "human", "manual_switch",
                 f"{'تشغيل' if turn_on else 'إطفاء'} {d['name']} يدويًا"
                 + (" (بدون ريلاي: سُجّل ما فعله المستخدم بيده)." if by_hand else "."))
    return db.device(conn, site, device_id)


def set_setpoint(conn, site: str, device_id: str, value: float) -> dict:
    d = require_device(conn, site, device_id)
    decision = policy.check_setpoint(d, value)
    if not decision.allowed:
        db.audit(conn, site, "T0", "policy", "blocked", f"حارس السياسات: {decision.reason_ar}")
        raise ActionError(decision.reason_ar)
    db.set_device(conn, site, device_id, setpoint=value)
    return db.device(conn, site, device_id)


# ---------- approvals ----------

def request_approval(conn, site: str, device: dict, turn_on: bool, title: str, reason: str,
                     details: dict) -> int:
    now = time.time()
    cur = conn.execute(
        "INSERT INTO approvals (site, device_id, turn_on, created_ts, expires_ts, title, reason, details, status) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (site, device["id"], int(turn_on), now, now + config.APPROVAL_TIMEOUT_S, title, reason,
         json.dumps(details, ensure_ascii=False), PENDING),
    )
    set_phase(conn, site, "pending")
    return cur.lastrowid


def _get_pending(conn, site: str, approval_id: int) -> dict:
    a = db.one(conn.execute("SELECT * FROM approvals WHERE id=? AND site=?", (approval_id, site)))
    if not a:
        raise ActionError("طلب الموافقة غير موجود.")
    if a["status"] != PENDING:
        raise ActionError("هذا الطلب انتهى.")
    if policy.approval_expired(a["created_ts"], time.time()):
        expire_approval(conn, a)
        raise ActionError("انتهت المهلة، فلم نفعل شيئًا.")
    return a


def approve(conn, site: str, approval_id: int) -> dict:
    a = _get_pending(conn, site, approval_id)
    d = require_device(conn, site, a["device_id"])
    room = db.latest_room(conn, site, d["room"])
    # The Policy Guard checks again at execution time: things may have changed.
    decision = policy.check_switch(d, bool(a["turn_on"]), policy.AGENT, room,
                                   estop=flag(conn, "estop", site), safe_mode=flag(conn, "safe_mode", site),
                                   plug=db.plug(conn, site, d["id"]))
    now = time.time()
    if not decision.allowed:
        conn.execute("UPDATE approvals SET status=?, decided_ts=? WHERE id=?", (BLOCKED, now, a["id"]))
        db.audit(conn, site, "T2", "policy", "blocked",
                 f"تمت الموافقة، لكن حارس السياسات رفض التنفيذ: {decision.reason_ar}")
        set_phase(conn, site, "rejected")
        raise ActionError(decision.reason_ar)

    before = power_now(conn, site, d["id"], 3)
    if before is None:   # slow connection: nothing arrived in the last 3 s, so use the last reading if it is still fresh
        last = db.latest_meter(conn, site)
        if last and now - last["ts"] <= config.STALE_READING_S:
            before = last["power_w"]
    conn.execute("UPDATE approvals SET status=?, decided_ts=?, power_before=? WHERE id=?",
                 (APPROVED, now, before, a["id"]))
    db.audit(conn, site, "OK", "human", "approved",
             "موافقة من تطبيق الهاتف. حارس السياسات: الجهاز ضمن القائمة المسموحة ✓")
    db.set_device(conn, site, d["id"], is_on=int(a["turn_on"]),
                  agent_off=AGENT_OFF_NONE if a["turn_on"] else AGENT_OFF_UNVERIFIED)
    db.audit(conn, site, "T1", "agent", "command",
             f"أمر للمقبس الذكي: {'تشغيل' if a['turn_on'] else 'إطفاء'} {d['name']}.")
    set_phase(conn, site, "executing")
    from backend import ev
    ev.after_approval(conn, site, a, json.loads(a["details"] or "{}"))   # smart charging: resume timer
    return db.one(conn.execute("SELECT * FROM approvals WHERE id=?", (a["id"],)))


def power_now(conn, site: str, device_id: str, seconds: float) -> float | None:
    """Power to compare before/after an action: the device's own smart plug if it measures,
    otherwise the main meter (NILM-lite step). None when the meter has no fresh reading."""
    p = db.plug(conn, site, device_id)
    if p and p["meters"] and p["online"] and p["power_w"] is not None:
        return p["power_w"]
    return db.avg_power(conn, site, seconds)


def reject(conn, site: str, approval_id: int) -> dict:
    a = _get_pending(conn, site, approval_id)
    d = db.device(conn, site, a["device_id"])
    conn.execute("UPDATE approvals SET status=?, decided_ts=? WHERE id=?", (REJECTED, time.time(), a["id"]))
    db.audit(conn, site, "T1", "human", "rejected",
             f"رُفض الطلب، فلا إجراء. بقي {d['name'] if d else 'الجهاز'} كما هو.")
    set_phase(conn, site, "rejected")
    return db.one(conn.execute("SELECT * FROM approvals WHERE id=?", (a["id"],)))


def expire_approval(conn, a: dict) -> None:
    conn.execute("UPDATE approvals SET status=?, decided_ts=? WHERE id=?", (EXPIRED, time.time(), a["id"]))
    db.audit(conn, a["site"], "T1", "policy", "expired", "انتهت المهلة دون رد، فلا إجراء. عدم الرد لا يعني الموافقة.")
    set_phase(conn, a["site"], "expired")


def _close_pending(conn, site: str, status: str) -> None:
    conn.execute("UPDATE approvals SET status=?, decided_ts=? WHERE site=? AND status=?",
                 (status, time.time(), site, PENDING))


# ---------- emergency stop, fail-safe, reset ----------

def restore_normal(conn, site: str) -> None:
    """Return every device to its normal state and drop the agent's holds."""
    conn.execute("UPDATE devices SET is_on=normal_on, agent_off=? WHERE site=?", (AGENT_OFF_NONE, site))


def emergency_stop(conn, site: str, by: str = "ui") -> None:
    db.set_state(conn, f"estop:{site}", True)
    _close_pending(conn, site, CANCELLED)
    restore_normal(conn, site)
    db.set_state(conn, f"safe_mode:{site}", False)
    where = "من الزر على الجهاز" if by == "device" else "من الشاشة"
    db.audit(conn, site, "STOP", "human", "estop",
             f"إيقاف طوارئ ({where}): الوكيل معطّل والأجهزة رجعت لوضعها الطبيعي.")
    set_phase(conn, site, "stopped")


def release_estop(conn, site: str) -> None:
    """Turn the agent back on after an emergency stop. Devices stay as they are;
    nothing is switched until the agent asks again and a human approves."""
    if not db.get_state(conn, f"estop:{site}", False):
        return
    db.set_state(conn, f"estop:{site}", False)
    db.audit(conn, site, "OK", "human", "estop_release",
             "أُعيد تشغيل الوكيل بعد الإيقاف الطارئ. لن يتغيّر أي جهاز قبل موافقتك.")
    set_phase(conn, site, "normal")


def reset_demo(conn, site: str) -> None:
    """Clear the emergency stop and the demo scenario, back to a normal house."""
    db.set_state(conn, f"estop:{site}", False)
    db.set_state(conn, f"safe_mode:{site}", False)
    db.set_state(conn, f"scenario:{site}", "normal")
    db.set_state(conn, f"saved_wh:{site}", 0.0)
    db.set_state(conn, f"saved_day:{site}", None)
    db.set_state(conn, f"learn:{site}", None)
    conn.execute("DELETE FROM schedules WHERE site=?", (site,))
    conn.execute("DELETE FROM timers WHERE site=?", (site,))
    anomaly.clear(conn, site)
    conn.execute("DELETE FROM alerts WHERE site=?", (site,))
    db.set_state(conn, f"on_since:{site}", {})
    nilm.clear(conn, site)
    db.set_state(conn, f"teach:{site}", None)
    db.set_state(conn, f"chat_ctx:{site}", None)
    db.set_state(conn, f"meter_room:{site}", None)
    db.set_state(conn, f"swap:{site}", None)
    # Sockets back as wired in config/sites.json (a device that took a relay over gives it back).
    conn.execute("UPDATE devices SET relay_channel=NULL WHERE site=? AND added=1", (site,))
    for d in config.load_sites()[site]["devices"]:
        if d.get("relay_channel"):
            db.set_device(conn, site, d["id"], relay_channel=d["relay_channel"], normal_on=int(d.get("on", True)))
    _close_pending(conn, site, CANCELLED)
    restore_normal(conn, site)
    for d in config.load_sites()[site]["devices"]:
        if d.get("setpoint") is not None:
            db.set_device(conn, site, d["id"], setpoint=d["setpoint"])
    db.audit(conn, site, "T0", "human", "reset", "إعادة ضبط العرض.")
    set_phase(conn, site, "normal")


# ---------- simulator demo controls ----------

def set_scenario(conn, site: str, name: str) -> None:
    """Simulator only: create a waste situation to demo the agent."""
    if config.load_sites()[site]["source"] != "simulator":
        raise ActionError("السيناريوهات متاحة للمحاكي فقط.")
    if flag(conn, "estop", site):
        raise ActionError("الوكيل متوقف (طوارئ). أعد الضبط أولًا.")
    if name not in SCENARIOS:
        raise ActionError("سيناريو غير معروف.")
    db.set_state(conn, f"scenario:{site}", name)
    demo = config.load_sites()[site].get("demo_waste")
    if name == "ev_arrives":
        evd = next((d for d in db.devices(conn, site) if d["kind"] == "ev"), None)
        if not evd:
            raise ActionError("لا يوجد شاحن سيارة في هذا الموقع.")
        db.set_device(conn, site, evd["id"], is_on=1, agent_off=AGENT_OFF_NONE)
        db.audit(conn, site, "MANUAL", "human", "manual_switch", f"وُصلت السيارة بـ{evd['name']} (محاكاة).")
    if name == "bedroom_empty_window" and demo:
        db.set_device(conn, site, demo["device"], is_on=1, agent_off=AGENT_OFF_NONE)
    if name == "pump_forgotten":
        pd = next((d for d in db.devices(conn, site) if d["kind"] == "pump"), None)
        if not pd:
            raise ActionError("لا توجد مضخة ماء في هذا الموقع.")
        db.set_device(conn, site, pd["id"], is_on=1, agent_off=AGENT_OFF_NONE)
        db.audit(conn, site, "MANUAL", "human", "manual_switch", f"شُغّلت {pd['name']} يدويًا (محاكاة).")
    if name == "overload":   # the big loads come on together (current near the limit)
        for dev_id in config.load_sites()[site].get("overload_devices", []):
            db.set_device(conn, site, dev_id, is_on=1, agent_off=AGENT_OFF_NONE)
    if get_phase(conn, site) not in ("pending", "executing"):
        set_phase(conn, site, "normal")
    text = SCENARIOS[name]
    if name == "bedroom_empty_window" and demo:
        room = db.one(conn.execute("SELECT name FROM rooms WHERE site=? AND id=?", (site, demo["room"])))
        text = f"{room['name']}: الغرفة فارغة، وحسّاس الشباك (محاكى) مفتوح، والمكيّف يعمل."
    db.audit(conn, site, "T0", "system", "scenario", "محاكاة: " + text)


SCENARIOS = {
    "normal": "عاد البيت إلى وضعه الطبيعي.",
    "bedroom_empty_window": "غرفة النوم فارغة، وحسّاس الشباك (محاكى) مفتوح، والمكيّف يعمل.",
    "heat_wave": "موجة حر: حرارة الغرف أعلى بـ5 درجات.",
    "holiday": "عطلة: البيت كله فارغ والأجهزة ما زالت تعمل.",
    "sensor_fault": "عطل في الحسّاسات: يتوقف المحاكي عن إرسال القراءات لفترة قصيرة.",
    "unknown_load": "حمل غريب: جهاز غير مسجّل (≈ 700 واط) بدأ العمل في البيت.",
    "ev_arrives": "وصلت السيارة الكهربائية ببطارية ٣٠٪، ووصلها صاحب البيت بالشاحن.",
    "overload": "حمل زائد: السخّان والغسالة يعملان مع المكيّفات، والتيار يقترب من حد القاطع (محاكى).",
    "stranger_device": "جهاز غريب ≈ 60 واط وُصل في المطبخ، وليست له بصمة محفوظة.",
    "pump_forgotten": "شغّل أحدهم مضخة خزان السطح يدويًا ونسيها.",
}


# ---------- adding a new device (load signature learning) ----------

KIND_TIERS = {"fridge": "T2", "medical": "T2", "fire_alarm": "T2", "emergency_light": "T2"}


def start_learning(conn, site: str, kind: str) -> dict:
    require_site(site)
    session = {
        "device_id": f"d{int(time.time() * 1000)}",
        "kind": kind,
        "status": "measuring",
        "started_ts": time.time(),
        "before_w": db.avg_power(conn, site, 3) or 0.0,
        "before_q": db.avg_pq(conn, site, time.time() - 3, time.time())[1],
        "learned_w": None,
        "learned_pf": None,
    }
    db.set_state(conn, f"learn:{site}", session)
    return session


def finish_learning_if_ready(conn, site: str) -> None:
    """Called by the agent loop: measure the step in watts after the user switched the device on."""
    s = db.get_state(conn, f"learn:{site}")
    if not s or s["status"] != "measuring" or time.time() - s["started_ts"] < 3:
        return
    now = time.time()
    after = db.avg_power(conn, site, 1.5) or 0.0
    s["learned_w"] = round(max(0.0, after - s["before_w"]))
    # Power factor of the step: tells a resistive load from a motor (backend/nilm.py).
    after_q = db.avg_pq(conn, site, now - 1.5, now)[1]
    if s.get("before_q") is not None and after_q is not None:
        s["learned_pf"] = nilm.step_pf(s["learned_w"], after_q - s["before_q"])
    s["status"] = "done"
    db.set_state(conn, f"learn:{site}", s)


def add_device(conn, site: str, room: str, name: str, kind: str, allow: bool,
               access: str | None = None, max_min: int | None = None,
               label_w: float | None = None) -> dict:
    """Save a new device. Normally its watts come from the step measured on the meter.

    label_w: the watts written on the device's label, typed by the human. Used only when
    the meter cannot measure (the lab before its PZEM works). The signature is then marked
    NOT measured, shown as "تقديري" in the UI, and replaced once the meter really sees it.
    """
    s = db.get_state(conn, f"learn:{site}")
    measured = bool(s and s["status"] == "done" and s["kind"] == kind)
    if not measured:
        if label_w is None:
            raise ActionError("يجب قياس بصمة الجهاز أولًا، أو كتابة الواط من الملصق.")
        s = {"device_id": f"d{int(time.time() * 1000)}", "kind": kind,
             "learned_w": round(float(label_w)), "learned_pf": None}
    # A real site (the lab) only has relays for its own config devices. A new device there
    # has no relay, so the agent can watch it and warn, never switch it.
    no_relay = config.load_sites()[site]["source"] == "device"
    if no_relay and access in (None, "approval"):
        access = "manual"
    if not db.one(conn.execute("SELECT 1 AS x FROM rooms WHERE site=? AND id=?", (site, room))):
        raise ActionError("الغرفة غير معروفة.")
    if access not in (None, "approval", "manual", "protected"):
        raise ActionError("اختر ما المسموح للوكيل: بموافقتك، أو يدوي فقط، أو محمي.")
    tier = KIND_TIERS.get(kind, "T1")
    if access == "protected":
        tier = "T2"   # the human asked for it: never switched by anyone, like a fridge
    sensitive = kind == "router"
    if access is not None:
        allow = access == "approval"
    allow = bool(allow) and tier == "T1" and not sensitive
    conn.execute(
        "INSERT INTO devices (site, id, name, room, kind, rated_w, tier, sensitive, allow, is_on, normal_on, "
        "setpoint, signature_w, signature_measured, signature_pf, added) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (site, s["device_id"], name.strip() or kind, room, kind, s["learned_w"], tier, int(sensitive),
         int(allow), 1, 1, 24 if kind == "ac" else None, s["learned_w"], int(measured), s.get("learned_pf"), 1),
    )
    if measured:
        db.set_state(conn, f"learn:{site}", None)
    if kind == "pump" and max_min:
        db.set_state(conn, f"pump:{site}:{s['device_id']}", {"max_min": int(max_min)})
    access = "T2 محمي" if tier == "T2" else ("T1 بالقائمة المسموحة" if allow else "تحكم يدوي فقط")
    if no_relay and tier != "T2":
        access += " (بدون ريلاي: مراقبة وتنبيه فقط)"
    room_name = db.one(conn.execute("SELECT name FROM rooms WHERE site=? AND id=?", (site, room)))["name"]
    how = "بصمة ≈" if measured else "من الملصق (تقديري، غير مقاس) ≈"
    db.audit(conn, site, "T0", "human", "device_added",
             f"جهاز جديد: {name} ({room_name}) · {how} {s['learned_w']} واط"
             + (f" · PF {s['learned_pf']:.2f}" if s.get("learned_pf") is not None else "") + f" · {access}")
    return db.device(conn, site, s["device_id"])


def cancel_learning(conn, site: str) -> None:
    db.set_state(conn, f"learn:{site}", None)
