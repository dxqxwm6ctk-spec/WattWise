"""Relay socket check: is the device on this relay still the one we think it is?

The lab has 2 relays: channel 1 feeds the lamp, channel 2 the fan. If somebody
unplugs the fan and plugs a phone charger into that socket, the relay still
says "fan". The meter does not lie, though: when the relay switches, the jump
in watts (and power factor) is the charger's fingerprint, not the fan's.

So every time a relay device switches, backend/nilm.py hands the measured step
to `check()`:
  - the device was never measured        -> its watts are only a nameplate
    guess, so the first real measurement becomes its fingerprint (no question)
  - it matches the device's signature   -> all good
  - it does NOT match a MEASURED one    -> "a different device on the fan's
    socket?" The rules (and the AI, if available) name it from its fingerprint,
    and the owner is asked: add it as a new device on this socket, or "no, it
    is still the fan" (then the fan's signature is updated).
If the new fingerprint matches a device we already know that has no relay now
(the fan, put back), the question is "did you put the fan back?" instead.

Nothing here switches anything (Tier 0). It needs a meter that really reads:
on the real lab that means a working PZEM. Before that, the simulator can play
the lab with a charger in the fan's socket: python -m simulator.sim --site lab --socket fan=charger
"""

import time
from concurrent.futures import Future

from backend import config, db, llm, nilm

SWAP_MIN_W = 12          # a mismatch must be at least this many watts...
SWAP_REL = 0.4           # ...and this share of the expected watts (motors and chargers wobble)
OPEN_FOR_S = 900         # an unanswered question closes after this long

_jobs: dict[str, dict] = {}   # site -> the AI naming the new device (background thread)


def current(conn, site: str) -> dict | None:
    """The open socket question for the UI, or None."""
    s = db.get_state(conn, f"swap:{site}")
    # An old question closes by itself: an answer days later would save an old measurement.
    return s if s and s.get("status") == "open" and time.time() - s["ts"] < OPEN_FOR_S else None


def fits(d: dict, watts: float, pf: float | None) -> bool:
    exp = float(d["signature_w"] or 0)
    if abs(watts - exp) > max(SWAP_MIN_W, SWAP_REL * exp):
        return False
    return nilm.pf_matches(d.get("signature_pf"), pf) is not False


def channel_name(site: str, channel: int) -> str:
    """'مخرج المروحة' for channel 2: named after the device the socket was wired for."""
    d = next((x for x in config.load_sites()[site]["devices"] if x.get("relay_channel") == channel), None)
    return f"مخرج {d['name'].split(' (')[0]}" if d else f"مخرج الريليه {channel}"


def check(conn, site: str, d: dict, ev: dict, now: float) -> bool:
    """A relay device just switched and the meter saw `ev`. True if it was NOT that device."""
    if d.get("relay_channel") is None or ev.get("noisy"):
        return False
    watts = abs(ev["dp"])
    pf = ev["pf"] if ev.get("pf_quality") == "ok" else None
    if not d["signature_measured"]:
        # Its watts are still a nameplate guess (e.g. "lamp 40 W" when the real one is an 18 W LED),
        # so a mismatch says nothing about a swap. The first real measurement becomes its fingerprint.
        if ev["dp"] > 0:
            db.set_device(conn, site, d["id"], signature_w=round(watts, 1), signature_pf=pf, signature_measured=1)
            db.audit(conn, site, "T0", "agent", "signature_measured",
                     f"قِست بصمة {d['name']} الحقيقية: ≈ {round(watts)} واط"
                     + (f"، PF {pf:.2f}" if pf is not None else "")
                     + f" (بدل رقم الملصق ≈ {round(d['signature_w'] or 0)} واط).")
        return False
    if fits(d, watts, pf):
        return False

    ch = d["relay_channel"]
    old = current(conn, site)
    if old and old["channel"] == ch and now - old["ts"] < OPEN_FOR_S:
        return True                       # already asked about this socket
    # A known device without a relay that fits this fingerprint: probably put back on this socket.
    homeless = [x for x in db.devices(conn, site) if x["relay_channel"] is None and x["tier"] != "T2"]
    back = next((x for x in homeless if fits(x, watts, pf)), None)
    g = nilm.guess(watts, pf, ev.get("pf_quality", "ok"))
    s = {"id": int(now * 1000), "ts": now, "status": "open", "channel": ch, "socket": channel_name(site, ch),
         "device_id": d["id"], "device_name": d["name"], "expected_w": round(d["signature_w"]),
         "watts": round(watts, 1), "pf": pf, "was_on": ev["dp"] > 0, "guess": g, "by": "rules", "ai_reason": None,
         "back_id": back["id"] if back else None, "back_name": back["name"] if back else None}
    db.set_state(conn, f"swap:{site}", s)
    db.audit(conn, site, "T0", "agent", "socket_changed",
             f"على {s['socket']}: الريليه تحرّك والعدّاد قاس ≈ {round(watts)} واط"
             + (f" (PF {pf:.2f})" if pf is not None else "")
             + f"، وبصمة {d['name']} ≈ {round(d['signature_w'])} واط. هذا جهاز آخر: "
             + (f"بصمته تطابق {back['name']} المعروف." if back else f"غالبًا {g[0]['label']}. أسأل المستخدم إن كان جهازًا جديدًا."),
             {"step_w": ev["dp"], "pf": pf, "channel": ch, "guess": g})
    nilm._result(site, ev, "swap", f"جهاز آخر على {s['socket']}؟",
                 f"قِست ≈ {round(watts)} واط، و{d['name']} ≈ {round(d['signature_w'])} واط.", guess=g)
    if not back and llm.available(conn) and site not in _jobs:
        step = {"watts": round(watts, 1), "pf": pf, "pf_quality": ev.get("pf_quality"),
                "load_type": nilm.load_type_ar(pf), "meter": "precise meter on this circuit",
                "rules_guess": [x["label"] for x in g],
                "note": f"This socket used to feed: {d['name']} (~{round(d['signature_w'])} W). The new step does not match it."}
        ctx = nilm._ai_context(conn, site, ev.get("room"), now)
        _jobs[site] = {"future": nilm._ai_executor.submit(llm.identify_device, llm.get_provider(), step, ctx),
                       "since": now, "swap_id": s["id"]}
    return True


def collect(conn, site: str, now: float | None = None) -> None:
    """Pick up the AI's name for the new device (or keep the rules' guess after the timeout)."""
    job = _jobs.get(site)
    if not job:
        return
    now = now or time.time()
    f: Future = job["future"]
    if not f.done() and now - job["since"] < config.LLM_TIMEOUT_S:
        return
    _jobs.pop(site, None)
    answer = None
    if f.done():
        try:
            answer, result = f.result()
            llm.add_spend(conn, result)
        except Exception:
            llm.mark_down()
    else:
        f.cancel()
        llm.mark_down()
    s = current(conn, site)
    if not answer or not s or s["id"] != job["swap_id"]:
        return
    s["guess"] = [{"kind": answer["kind"], "label": answer["label"], "confidence": answer["confidence"], "by": "ai"}] \
        + [g for g in s["guess"] if g["label"] != answer["label"]][:1]
    s["by"], s["ai_reason"] = "ai", answer["reason_ar"]
    db.set_state(conn, f"swap:{site}", s)
    db.audit(conn, site, "T0", "llm", "socket_identified",
             f"الذكاء الاصطناعي: الجهاز على {s['socket']} غالبًا {answer['label']}. {answer['reason_ar']}")


def _open(conn, site: str, swap_id: int) -> dict:
    from backend.actions import ActionError
    s = current(conn, site)
    if not s or s["id"] != swap_id:
        raise ActionError("هذا السؤال لم يعد مفتوحًا.")
    return s


def accept(conn, site: str, swap_id: int, name: str = "", kind: str | None = None) -> dict:
    """Yes, a different device is on this socket now: move the relay channel to it.

    The old device keeps its history but loses the relay (shown "بدون ريلاي", off).
    The new one gets the measured fingerprint, so the agent can suggest switching it
    (always with approval). A critical kind (fridge, medical...) stays Tier 2.
    """
    from backend import actions
    s = _open(conn, site, swap_id)
    old = db.device(conn, site, s["device_id"])
    if s["back_id"]:
        new_id = s["back_id"]
        db.set_device(conn, site, new_id, relay_channel=s["channel"], is_on=int(old["is_on"]), normal_on=1,
                      agent_off=actions.AGENT_OFF_NONE)
        text = f"صار {s['back_name']} على {s['socket']}، والريليه صار له."
    else:
        kind = kind or s["guess"][0]["kind"]
        tier = "T2" if kind in config.FORBIDDEN_KINDS else "T1"
        name = (name or "").strip()[:60] or s["guess"][0]["label"]
        new_id = f"d{int(time.time() * 1000)}"
        conn.execute(
            "INSERT INTO devices (site, id, name, room, kind, rated_w, tier, sensitive, allow, is_on, normal_on, "
            "setpoint, signature_w, signature_measured, signature_pf, added, relay_channel) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (site, new_id, name, old["room"], kind, s["watts"], tier, int(kind == "router"),
             int(tier == "T1" and kind != "router"), int(old["is_on"]), 1, None, s["watts"], 1, s["pf"], 1, s["channel"]),
        )
        text = f"أضفت «{name}» على {s['socket']} ببصمة مقاسة ≈ {round(s['watts'])} واط."
    db.set_device(conn, site, old["id"], relay_channel=None, is_on=0, normal_on=0, agent_off=actions.AGENT_OFF_NONE)
    s["status"], s["new_id"] = "accepted", new_id
    db.set_state(conn, f"swap:{site}", s)
    db.audit(conn, site, "T0", "human", "socket_assigned", text + f" {old['name']} صار بدون ريلاي.")
    return db.device(conn, site, new_id)


def dismiss(conn, site: str, swap_id: int) -> dict:
    """No, it is still the same device: keep it, and learn its new measured fingerprint."""
    s = _open(conn, site, swap_id)
    d = db.device(conn, site, s["device_id"])
    db.set_device(conn, site, d["id"], signature_w=s["watts"], signature_pf=s["pf"], signature_measured=1)
    s["status"] = "dismissed"
    db.set_state(conn, f"swap:{site}", s)
    db.audit(conn, site, "T0", "human", "socket_same",
             f"المستخدم: ما زال {d['name']} على {s['socket']}. حدّثت بصمته إلى ≈ {round(s['watts'])} واط.")
    return db.device(conn, site, d["id"])
