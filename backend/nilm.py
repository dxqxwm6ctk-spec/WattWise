"""NILM-lite on one meter: find step changes, recognise saved fingerprints, flag unknown devices.

The idea in one sentence: when a device switches on, the meter jumps up by
that device's watts, and when it switches off the meter drops by the same
amount. So every clean jump ("step") is one device.

For each meter stream we keep the last 6 readings (1 per second):
    before = readings 1..3, after = readings 4..6
If both groups are steady and their medians differ by more than a threshold,
that difference is a step (delta watts). With the power factor (pf) from the
PZEM we also get the reactive power, so each step has two numbers:
    watts and pf   -> the device's "fingerprint"
A laptop charger (about 60 W, pf about 0.55) and a fan (about 55 W, pf about
0.85) draw similar watts but have a different pf, so pf helps tell them apart.

Streams:
  "main"            the main meter (whole site). On the simulator it is noisy
                    (about +-20 W), so only big steps are visible.
  "circuit:<room>"  the PZEM clamped on ONE room's breaker (teach mode). Small
                    devices (a few watts) are visible there.
On the real lab site there is one room, so the main meter IS the room circuit.

What happens with a step:
  1. a known relay device was just switched (or its set point changed) -> known, nothing to do
  2. it matches the fridge's compressor cycling -> known
  3. it matches a fingerprint the user saved -> "recognised: laptop on"
  4. teach mode is listening on this room -> it becomes a candidate (backend/teach.py)
  5. otherwise, a step UP is an unknown device -> alert + ask the user what it is

Nothing here switches anything. Alerts are tier 0 (messages only).
"""

import math
import time
from concurrent.futures import Future, ThreadPoolExecutor
from statistics import mean

from backend import config, db, llm

WINDOW = 3                 # readings per group (before / after)
GAP_RESET_S = 5            # readings missing longer than this: start the buffer again
CHANGE_WINDOW_S = 12       # a step this soon after a known device changed is explained by it
CHANGE_WINDOW_REAL_S = 25  # same for the real ESP32: over the internet its relay and readings come later
NOISY_TOL_W, NOISY_MIN_STEP_W = 45.0, 40.0   # simulator main meter (noise about +-20 W)
UNKNOWN_OPEN_S = 3600      # "what is this device?" closes by itself after this long
UNKNOWN_DEDUP_S = 120      # do not alert twice for the same unknown device
NOISY_UNKNOWN_MIN_W = 100  # on the noisy main meter only big unknown devices are reported

# What a step of this size and power factor usually is. Typical values from
# appliance nameplates and common measurements; a guess only, the user confirms.
# (kind, Arabic label, watts min, watts max, pf min, pf max)
GUESSES = [
    ("light", "مصباح LED صغير", 2, 15, 0.45, 0.95),
    ("charger", "شاحن هاتف", 3, 25, 0.3, 0.62),
    ("router", "راوتر أو مودم", 5, 15, 0.45, 0.75),
    ("light", "مصباح LED كبير", 15, 60, 0.9, 0.97),
    ("light", "لمبة عادية (توهّج أو هالوجين)", 25, 150, 0.97, 1.0),
    ("pc", "لابتوب (الشاحن)", 30, 100, 0.45, 0.75),
    ("fan", "مروحة", 25, 90, 0.75, 0.9),
    ("tv", "تلفزيون أو شاشة", 60, 250, 0.9, 1.0),
    ("pc", "كمبيوتر مكتبي", 100, 350, 0.88, 1.0),
    ("fridge", "ثلاجة", 80, 250, 0.6, 0.85),
    ("washer", "غسالة", 300, 900, 0.6, 0.9),
    ("pump", "مضخة ماء", 370, 1100, 0.7, 0.85),
    ("other", "مكنسة كهربائية", 600, 1400, 0.85, 0.95),
    ("heater", "ميكروويف", 900, 1500, 0.88, 0.96),
    ("ac", "مكيّف", 700, 2500, 0.8, 0.96),
    ("heater", "سخّان أو غلّاية أو مكواة", 600, 3000, 0.97, 1.0),
]

IDENTIFY_TIMEOUT_S = 10   # a change that never settles into a clean step: stop saying "identifying"
RESULT_SHOW_S = 20         # how long the UI keeps showing the last recognition result

# In-memory buffers per (site, stream): list of (ts, watts, var). Lost on restart, that is fine.
_buffers: dict[tuple[str, str], list[tuple[float, float, float | None]]] = {}
# Per site: what the UI shows ("identifying..." or the last result), see identify_state().
_identify: dict[str, dict] = {}


# ---------------- pure helpers (easy to test) ----------------

def reactive(power_w: float, pf: float | None) -> float | None:
    """Reactive power (var) from watts and power factor. None without a usable pf."""
    if pf is None or not 0 < pf <= 1:
        return None
    return power_w * math.tan(math.acos(pf))


def step_pf(dp: float, dq: float | None) -> float | None:
    """Power factor of the device that caused the step."""
    if dq is None or dp == 0:
        return None
    return round(abs(dp) / math.hypot(dp, dq), 2)


def _limits(level: float, precise: bool) -> tuple[float, float]:
    """(allowed wobble inside a steady group, smallest step we report) in watts."""
    if precise:
        tol = 1.5 + 0.005 * level         # PZEM: 0.1 W resolution, about 0.5 % accuracy
        return tol, max(4.0, 2 * tol)
    return NOISY_TOL_W, NOISY_MIN_STEP_W


def _steady(win: list[tuple[float, float, float | None]], precise: bool) -> bool:
    p = [x[1] for x in win]
    return max(p) - min(p) <= _limits(max(p), precise)[0]


def _level(win: list[tuple[float, float, float | None]]) -> tuple[float, float | None]:
    q = [x[2] for x in win]
    return mean(x[1] for x in win), (mean(q) if all(v is not None for v in q) else None)


def compare(before: tuple[float, float | None], win: list[tuple[float, float, float | None]],
            precise: bool) -> dict | None:
    """A steady group of readings against the last steady level. Returns the step or None."""
    p0, q0 = before
    p1, q1 = _level(win)
    dp = p1 - p0
    if abs(dp) < _limits(max(p0, p1), precise)[1]:
        return None
    dq = q1 - q0 if q0 is not None and q1 is not None else None
    pf = step_pf(dp, dq)
    if pf is None:
        pf_note = "none"
    elif abs(dp) < 15 or not precise:
        pf_note = "weak"                  # pf has 2 decimals: on a tiny step or a big total it is not reliable
    else:
        pf_note = "ok"
    return {"dp": round(dp, 1), "pf": pf, "pf_quality": pf_note,
            "before_w": round(p0, 1), "after_w": round(p1, 1), "noisy": not precise}


def detect_step(buf: list[tuple[float, float, float | None]], precise: bool) -> dict | None:
    """Look at the last 6 readings: 3 steady before, 3 steady after. Returns the step or None."""
    if len(buf) < 2 * WINDOW:
        return None
    a, b = buf[-2 * WINDOW:-WINDOW], buf[-WINDOW:]
    if not (_steady(a, precise) and _steady(b, precise)):
        return None                       # still changing (or a ramp), not a clean step
    return compare(_level(a), b, precise)


# Last steady level per stream, so two devices switching 1-2 seconds apart still give one
# (combined) step instead of being missed.
_levels: dict[tuple[str, str], tuple[float, float | None]] = {}


def feed(site: str, stream: str, ts: float, power_w: float, var: float | None, precise: bool) -> dict | None:
    """Add one reading to a stream. Returns a step when one is complete."""
    key = (site, stream)
    buf = _buffers.setdefault(key, [])
    if buf and ts - buf[-1][0] > GAP_RESET_S:
        buf.clear()
        _levels.pop(key, None)
    buf.append((ts, power_w, var))
    del buf[:-WINDOW]
    if len(buf) < WINDOW or not _steady(buf, precise):
        return None
    before = _levels.get(key)
    _levels[key] = _level(buf)
    return compare(before, buf, precise) if before else None


def reset_buffers(site: str | None = None) -> None:
    for d in (_buffers, _levels):
        for key in list(d):
            if site is None or key[0] == site:
                del d[key]
    for d in (_identify, _ai_jobs):
        for key in list(d):
            if site is None or key == site:
                del d[key]


def guess(watts: float, pf: float | None, pf_quality: str = "ok") -> list[dict]:
    """Best two guesses for a device from its watts and pf. Confidence is rough, 0..1."""
    w = abs(watts)
    pf_weight = 0.0 if pf is None or pf_quality == "none" else (0.4 if pf_quality == "weak" else 1.0)
    scored = []
    for kind, label, wmin, wmax, pmin, pmax in GUESSES:
        # 1.0 inside the range, falling off outside (relative distance).
        sw = 1.0 if wmin <= w <= wmax else max(0.0, 1 - min(abs(w - wmin), abs(w - wmax)) / max(wmin, 1))
        if pf_weight and pf is not None:
            sp = 1.0 if pmin <= pf <= pmax else max(0.0, 1 - min(abs(pf - pmin), abs(pf - pmax)) / 0.15)
            score = sw * (1 - pf_weight + pf_weight * sp)
        else:
            score = sw * 0.6              # watts only: never very sure
        if score > 0:
            scored.append({"kind": kind, "label": label, "confidence": round(score, 2)})
    scored.sort(key=lambda g: -g["confidence"])
    return scored[:2] or [{"kind": "other", "label": "جهاز", "confidence": 0.1}]


def matches(watts: float, pf: float | None, fp_w: float, fp_pf: float | None, noisy: bool = False) -> bool:
    """Does a step look like a saved fingerprint? Watts within 15 % (or 3 W) and pf within 0.1.

    On the noisy main meter (simulator, +-20 W) we allow 25 W and ignore pf.
    """
    w = abs(watts)
    if abs(w - fp_w) > max(3.0, 0.15 * fp_w, 25.0 if noisy else 0.0):
        return False
    if pf is None or fp_pf is None or w < 15 or noisy:
        return True
    return abs(pf - fp_pf) <= 0.1


# ---------------- storage ----------------

def fingerprints(conn, site: str, room: str | None = None) -> list[dict]:
    if room:
        return db.rows(conn.execute("SELECT * FROM fingerprints WHERE site=? AND room=? ORDER BY id", (site, room)))
    return db.rows(conn.execute("SELECT * FROM fingerprints WHERE site=? ORDER BY id", (site,)))


def save_fingerprint(conn, site: str, room: str, name: str, kind: str, watts: float, pf: float | None,
                     samples: int = 1, source: str = "teach") -> int:
    cur = conn.execute(
        "INSERT INTO fingerprints (site, room, name, kind, watts, pf, samples, created_ts, source) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (site, room, name, kind, round(abs(watts), 1), pf, samples, time.time(), source))
    return cur.lastrowid


def delete_fingerprint(conn, site: str, fp_id: int) -> None:
    conn.execute("DELETE FROM fingerprints WHERE site=? AND id=?", (site, fp_id))
    on = db.get_state(conn, f"nilm_on:{site}") or {}
    on.pop(str(fp_id), None)
    db.set_state(conn, f"nilm_on:{site}", on)


def room_name(conn, site: str, room_id: str | None) -> str:
    if not room_id:
        return "غرفة غير معروفة"
    r = db.one(conn.execute("SELECT name FROM rooms WHERE site=? AND id=?", (site, room_id)))
    return r["name"] if r else room_id


# ---------------- the live part (called for every reading) ----------------

def _track_device_changes(conn, site: str, now: float) -> list[dict]:
    """Remember when a known device was switched or its set point changed (by anyone)."""
    snap = db.get_state(conn, f"nilm_snap:{site}") or {}
    old = db.get_state(conn, f"nilm_changes:{site}") or []
    simulated = config.load_sites()[site]["source"] == "simulator"
    window = CHANGE_WINDOW_S if simulated else CHANGE_WINDOW_REAL_S
    changes = [c for c in old if now - c["ts"] < window]
    new_snap, changed = {}, False
    for d in db.devices(conn, site):
        key = [d["is_on"], d["setpoint"]]
        new_snap[d["id"]] = key
        if d["id"] in snap and snap[d["id"]] != key:
            changes.append({"ts": now, "device_id": d["id"], "room": d["room"]})
            changed = True
    if new_snap != snap:
        db.set_state(conn, f"nilm_snap:{site}", new_snap)
    if changed or len(changes) != len(old):
        db.set_state(conn, f"nilm_changes:{site}", changes)
    return changes


def observe(conn, site: str, payload: dict, now: float | None = None) -> None:
    """Feed the main meter (and the room circuit, if any) into the step detector."""
    from backend import teach   # teach imports nilm

    now = now or time.time()
    cfg = config.load_sites()[site]
    room_ids = [r["id"] for r in cfg["rooms"]]
    single_room = room_ids[0] if len(room_ids) == 1 else None
    t = teach.session(conn, site)
    if t and cfg["source"] != "simulator":
        single_room = t["room"]           # real hardware: the PZEM was moved to this room's breaker
    changes = _track_device_changes(conn, site, now)
    meter = payload["meter"]

    streams = []
    p = float(meter["power_w"])
    streams.append(("main", single_room, p, reactive(p, meter.get("pf")), cfg["source"] != "simulator"))
    c = payload.get("circuit")
    if c and c.get("room_id") in room_ids:
        cp = float(c["power_w"])
        streams.append((f"circuit:{c['room_id']}", c["room_id"], cp, reactive(cp, c.get("pf")), True))

    for stream, room, pw, var, precise in streams:
        ev = feed(site, stream, now, pw, var, precise)
        if ev:
            ev.update(stream=stream, room=room, ts=now)
            _handle(conn, site, ev, changes, now)
            _clear_identifying(site, stream)   # in case _handle gave no result
        else:
            _watch_change(site, stream, room, pw, precise, now)

    teach.check(conn, site, now)
    collect_ai(conn, site, now)
    from backend import swap
    swap.collect(conn, site, now)
    _recognised_waste(conn, site, now)


def _handle(conn, site: str, ev: dict, changes: list[dict], now: float) -> None:
    from backend import teach

    if db.get_state(conn, f"learn:{site}"):
        return                            # the "add device" flow is measuring its own step (its own UI)
    room = ev["room"]
    on_circuit = ev["stream"].startswith("circuit:")

    # 1. A known device was just switched: the step is that device.
    if any(c["room"] == room for c in changes) if on_circuit else changes:
        recent = [c for c in changes if not on_circuit or c["room"] == room]
        d = db.device(conn, site, recent[-1]["device_id"])
        from backend import swap   # swap imports nilm
        if d and swap.check(conn, site, d, ev, now):
            return                        # the meter says it is NOT that device: someone changed the socket
        name = d["name"] if d else "جهاز معروف"
        _result(site, ev, "known", f"{name} ({'اشتغل' if ev['dp'] > 0 else 'انطفأ'})",
                "جهاز معروف تحكّمت به الريليه أو المستخدم للتو.", name)
        return

    # 2. The fridge compressor cycles on and off by itself. If another device switched in the
    #    same second, the step is (fridge on/off) + (that device): keep only the device's part.
    if _fridge_explains(conn, site, ev):
        _result(site, ev, "known", "الثلاجة (دورة الضاغط)", "الضاغط يشتغل ويطفئ وحده، وهذا طبيعي.", "الثلاجة")
        return

    # On the noisy main meter a 60 W laptop and a 60 W stranger look the same (and pf is not
    # reliable on a big total), so small devices are only judged on a room's breaker.
    if ev["noisy"]:
        t = teach.session(conn, site)
        if ev["dp"] >= NOISY_UNKNOWN_MIN_W and not (t and t.get("status") == "listening"):
            _unknown_on(conn, site, ev, now)
        elif ev["dp"] <= -NOISY_UNKNOWN_MIN_W:
            _unknown_off(conn, site, ev, now)
        else:
            _result(site, ev, "small", "تغيّر صغير",
                    "العدّاد الرئيسي فيه تذبذب، فالأجهزة الصغيرة تُعرف فقط على قاطع الغرفة.")
        return

    # 3. A fingerprint the user saved.
    fps = [f for f in fingerprints(conn, site) if room is None or f["room"] == room]
    on = db.get_state(conn, f"nilm_on:{site}") or {}
    best = None
    for f in fps:
        # A device that is already on cannot switch on again (and an off one cannot switch off).
        if (str(f["id"]) in on) == (ev["dp"] > 0):
            continue
        if matches(ev["dp"], ev["pf"], f["watts"], f["pf"], ev["noisy"]):
            if best is None or abs(abs(ev["dp"]) - f["watts"]) < abs(abs(ev["dp"]) - best["watts"]):
                best = f
    if best:
        if ev["dp"] > 0 and str(best["id"]) not in on:
            on[str(best["id"])] = {"since": now, "tipped": False}
            db.audit(conn, site, "T0", "agent", "recognised",
                     f"تعرّفت على البصمة: اشتغل {best['name']} ({room_name(conn, site, best['room'])}) ≈ {round(abs(ev['dp']))} واط.",
                     {"step_w": ev["dp"], "pf": ev["pf"], "fingerprint_id": best["id"]})
            teach.note_recognised(conn, site, best, ev)
            _result(site, ev, "recognised", f"{best['name']} (اشتغل)", "تطابق بصمة محفوظة.", best["name"])
        elif ev["dp"] < 0 and str(best["id"]) in on:
            on.pop(str(best["id"]))
            db.audit(conn, site, "T0", "agent", "recognised_off",
                     f"تعرّفت على البصمة: انطفأ {best['name']} ({room_name(conn, site, best['room'])}).",
                     {"step_w": ev["dp"], "fingerprint_id": best["id"]})
            _result(site, ev, "recognised", f"{best['name']} (انطفأ)", "تطابق بصمة محفوظة.", best["name"])
        db.set_state(conn, f"nilm_on:{site}", on)
        return

    # 4. Teach mode: the user is switching devices on one by one in this room.
    t = teach.session(conn, site)
    if t and t.get("status") == "listening":
        if room == t["room"]:
            if ev["dp"] > 0:
                teach.add_candidate(conn, site, ev)
                _result(site, ev, "teach", "جهاز جديد في وضع التعليم", "سأسألك عن اسمه بعد أن تنتهي.")
            return
        if ev["stream"] == "main":
            return                        # the teach room's devices also show on the main meter

    # 5. Unknown device.
    if ev["dp"] > 0:
        _unknown_on(conn, site, ev, now)
    else:
        _unknown_off(conn, site, ev, now)


# ---------------- "identifying..." for the UI ----------------
# While the meter is changing, the UI shows "جاري التعرّف على البصمة…", then the result.
# Kept in memory like the buffers (one backend process). Nothing here switches anything.


def _watch_change(site: str, stream: str, room: str | None, power_w: float, precise: bool, now: float) -> None:
    """No step yet: is the meter moving away from its last steady level?"""
    level = _levels.get((site, stream))
    if level is None:
        return
    cur = _identify.get(site)
    if cur and cur.get("ai"):
        return                            # the AI is still naming the last device
    moving = abs(power_w - level[0]) >= _limits(max(power_w, level[0]), precise)[1]
    buf = _buffers.get((site, stream), [])
    if moving and not _steady(buf, precise):
        if not cur or cur["status"] != "identifying" or cur["stream"] != stream:
            _identify[site] = {"status": "identifying", "since": now, "stream": stream, "room": room,
                               "before_w": round(level[0], 1), "now_w": round(power_w, 1),
                               "previous": cur if cur and cur["status"] == "done" else None}
        else:
            cur["now_w"] = round(power_w, 1)
    elif cur and cur["status"] == "identifying" and cur["stream"] == stream and len(buf) >= WINDOW and _steady(buf, precise):
        _clear_identifying(site, stream)   # settled back without a real step (noise)


def _clear_identifying(site: str, stream: str) -> None:
    cur = _identify.get(site)
    if cur and cur["status"] == "identifying" and cur["stream"] == stream and not cur.get("ai"):
        if cur.get("previous"):
            _identify[site] = cur["previous"]
        else:
            _identify.pop(site, None)


def _guess_detail(g: list[dict]) -> str:
    """Why we think so, in one line: confidence and the second guess."""
    txt = (f"ليست له بصمة محفوظة. الذكاء الاصطناعي غير متاح الآن، فخمّنت نوعه بالقواعد من الواط ومعامل القدرة "
           f"(ثقة {round(g[0]['confidence'] * 100)}٪)")
    if len(g) > 1:
        txt += f". احتمال آخر: {g[1]['label']}"
    return txt + ". صحّحني من وضع التعليم."


def _result(site: str, ev: dict, outcome: str, title: str, detail: str, name: str | None = None,
            guess: list[dict] | None = None, by: str = "rules") -> None:
    """Remember what the last step turned out to be, for the UI."""
    cur = _identify.get(site) or {}
    started = cur.get("since") if cur.get("status") == "identifying" else None
    _identify[site] = {"status": "done", "ts": ev["ts"], "outcome": outcome, "title": title,
                       "detail": detail, "name": name, "step_w": round(ev["dp"]),
                       "pf": ev["pf"] if ev.get("pf_quality") == "ok" else None, "room": ev["room"],
                       "guess": guess, "by": by,
                       "took_s": round(ev["ts"] - started, 1) if started else None}


def identify_state(conn, site: str, now: float | None = None) -> dict:
    """{"status": "idle" | "identifying" | "done", ...} for the dashboard and the phone app."""
    now = now or time.time()
    cur = _identify.get(site)
    if cur and cur["status"] == "identifying" and not cur.get("ai") and now - cur["since"] > IDENTIFY_TIMEOUT_S:
        _clear_identifying(site, cur["stream"])
        cur = _identify.get(site)
    if not cur or (cur["status"] == "done" and now - cur["ts"] > RESULT_SHOW_S):
        return {"status": "idle"}
    out = {k: v for k, v in cur.items() if k != "previous"}
    if out.get("room"):
        out["room_name"] = room_name(conn, site, out["room"])
    if out["status"] == "identifying":
        out["delta_w"] = round(out["now_w"] - out["before_w"])
        out["seconds"] = round(now - out["since"], 1)
    else:
        out["age_s"] = round(now - out["ts"], 1)
    return out


def _fridge_explains(conn, site: str, ev: dict) -> bool:
    """True when the step is just the fridge. May shrink ev["dp"] to the part that is not the fridge."""
    running = db.get_state(conn, f"nilm_fridge:{site}") or {}
    small = NOISY_MIN_STEP_W if ev["noisy"] else 4.0
    for d in db.devices(conn, site):
        if d["kind"] != "fridge" or not d["is_on"] or (ev["room"] is not None and d["room"] != ev["room"]):
            continue
        key = f"{ev['stream']}|{d['id']}"   # each meter stream sees the same fridge step once
        sig, state = d["signature_w"], running.get(key)
        tol = NOISY_MIN_STEP_W if ev["noisy"] else max(4.0, 0.06 * sig)
        for o in (sig, -sig):
            if abs(ev["dp"] - o) <= tol:  # just the fridge (this also corrects a stale state)
                running[key] = o > 0
                db.set_state(conn, f"nilm_fridge:{site}", running)
                return True
        # Fridge + another device: if we know the compressor is running, it can only stop
        # (and the other way round).
        options = [-sig] if state is True else [sig] if state is False else [sig, -sig]
        best = min(options, key=lambda o: abs(ev["dp"] - o))
        rest = ev["dp"] - best
        if abs(rest) < abs(ev["dp"]) and abs(rest) >= small:
            running[key] = best > 0
            db.set_state(conn, f"nilm_fridge:{site}", running)
            ev.update(dp=round(rest, 1), pf=None, pf_quality="none")
            return False
    return False


def unknowns(conn, site: str) -> list[dict]:
    return db.get_state(conn, f"nilm_unknown:{site}") or []


def expire_old_questions(conn, site: str, now: float) -> None:
    """Close "what is this device?" questions nobody answered: the device may be long gone."""
    items = unknowns(conn, site)
    old = {u["id"] for u in items if u["status"] == "open" and now - u["ts"] > UNKNOWN_OPEN_S}
    if not old:
        return
    db.set_state(conn, f"nilm_unknown:{site}", [{**u, "status": "expired"} if u["id"] in old else u for u in items])
    ctx = db.get_state(conn, f"chat_ctx:{site}") or {}
    if (ctx.get("unknown") or {}).get("id") in old:
        db.set_state(conn, f"chat_ctx:{site}", None)   # the next chat message is not an answer to it


def _unknown_on(conn, site: str, ev: dict, now: float) -> None:
    items = unknowns(conn, site)
    for u in items:
        if u["status"] == "open" and now - u["ts"] < UNKNOWN_DEDUP_S and matches(ev["dp"], ev["pf"], u["watts"], u["pf"], ev["noisy"]):
            return
    g = guess(ev["dp"], ev["pf"], ev["pf_quality"])
    pf = ev["pf"] if ev["pf_quality"] == "ok" else None
    u = {"id": int(now * 1000), "ts": now, "watts": round(ev["dp"]), "pf": pf, "room": ev["room"],
         "stream": ev["stream"], "guess": g, "status": "open"}
    items = [x for x in items if x["status"] == "open" or now - x["ts"] < 3600][-20:] + [u]
    db.set_state(conn, f"nilm_unknown:{site}", items)
    if _start_ai(conn, site, u, ev, now):
        return                            # the AI is looking at it: alert + question follow its answer
    _announce_unknown(conn, site, u, ev)


def _announce_unknown(conn, site: str, u: dict, ev: dict, ai: dict | None = None) -> None:
    """Show the result, write the audit log and ask the owner what the device is."""
    from backend import teach

    g = u["guess"]
    where = f"في {room_name(conn, site, ev['room'])}" if ev["room"] else "(العدّاد الرئيسي، والغرفة غير معروفة)"
    pf_txt = f"، معامل القدرة ≈ {u['pf']}" if u["pf"] is not None else ""
    if ai:
        detail = (f"{ai['reason_ar']} (الذكاء الاصطناعي، ثقة {round(ai['confidence'] * 100)}٪"
                  + (f"، احتمال آخر: {ai['second_label']}" if ai["second_label"] else "") + ")")
    else:
        detail = _guess_detail(g)
    _result(site, ev, "unknown", f"غالبًا {g[0]['label']}", detail, guess=g, by="ai" if ai else "rules")
    db.audit(conn, site, "T0", "llm" if ai else "agent", "unknown_device",
             f"جهاز مجهول يستهلك ≈ {round(ev['dp'])} واط {where}{pf_txt}، وليست له بصمة محفوظة. "
             + (f"تعرّف عليه الذكاء الاصطناعي: غالبًا {g[0]['label']}. {ai['reason_ar']}" if ai
                else f"غالبًا (بالقواعد): {g[0]['label']}."),
             {"step_w": ev["dp"], "pf": ev["pf"], "room": ev["room"], "guess": g, "by": "ai" if ai else "rules"})
    teach.ask_about_unknown(conn, site, u)


# ---------------- the AI names the device (LLM, in a background thread) ----------------
# The reading loop never waits: while the model thinks, the UI shows
# "جاري التعرّف على البصمة…". If there is no key, no internet, the budget is
# spent or the answer is late, the rule-based guess above is used instead.

_ai_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="nilm-ai")
_ai_jobs: dict[str, dict] = {}


def _ai_context(conn, site: str, room: str | None, now: float) -> dict:
    r = db.latest_room(conn, site, room) if room else None
    return {
        "read_room": {"room": room_name(conn, site, room) if room else "unknown (main meter)",
                      "occupied": (r or {}).get("occupied"), "temp_c": (r or {}).get("temp_c"),
                      "light": (r or {}).get("light"), "local_time": time.strftime("%H:%M", time.localtime(now))},
        "list_known_devices": {
            "relay_devices": [{"name": d["name"], "kind": d["kind"], "watts": round(d["signature_w"]),
                               "pf": d["signature_pf"], "is_on": bool(d["is_on"])} for d in db.devices(conn, site)],
            "saved_fingerprints": [{"name": f["name"], "kind": f["kind"], "watts": f["watts"], "pf": f["pf"]}
                                   for f in fingerprints(conn, site)]},
        "typical_appliances": [{"label": lab, "kind": k, "watts": [w0, w1], "pf": [p0, p1]}
                               for k, lab, w0, w1, p0, p1 in GUESSES],
    }


def _start_ai(conn, site: str, u: dict, ev: dict, now: float) -> bool:
    if site in _ai_jobs or not llm.available(conn):
        return False
    step = {"watts": round(ev["dp"], 1), "pf": ev["pf"], "pf_quality": ev["pf_quality"],
            "load_type": load_type_ar(ev["pf"] if ev["pf_quality"] == "ok" else None),
            "meter": "noisy main meter (whole site)" if ev["noisy"] else "precise meter on this circuit",
            "rules_guess": [x["label"] for x in u["guess"]]}
    future = _ai_executor.submit(llm.identify_device, llm.get_provider(), step, _ai_context(conn, site, ev["room"], now))
    _ai_jobs[site] = {"future": future, "since": now, "unknown_id": u["id"], "ev": ev}
    cur = _identify.get(site) or {}
    _identify[site] = {"status": "identifying", "ai": True, "since": cur.get("since", now), "stream": ev["stream"],
                       "room": ev["room"], "before_w": ev["before_w"], "now_w": ev["after_w"], "previous": None}
    return True


def collect_ai(conn, site: str, now: float | None = None) -> None:
    """Pick up the AI's answer (or give up after the timeout and use the rules)."""
    job = _ai_jobs.get(site)
    if not job:
        return
    now = now or time.time()
    f: Future = job["future"]
    if not f.done() and now - job["since"] < config.LLM_TIMEOUT_S:
        return
    _ai_jobs.pop(site, None)
    answer = None
    if not f.done():
        f.cancel()
        llm.mark_down()
        db.audit(conn, site, "T0", "system", "llm_fallback", "تأخّر النموذج في التعرّف على البصمة، فخمّنت بالقواعد.")
    else:
        try:
            answer, result = f.result()
            llm.add_spend(conn, result)
        except Exception as e:
            llm.mark_down()
            db.audit(conn, site, "T0", "system", "llm_fallback",
                     f"تعذّر على النموذج التعرّف على البصمة ({type(e).__name__})، فخمّنت بالقواعد.")
    items = unknowns(conn, site)
    u = next((x for x in items if x["id"] == job["unknown_id"]), None)
    if u is None:
        _identify.pop(site, None)
        return
    if answer:
        ai_guess = {"kind": answer["kind"], "label": answer["label"], "confidence": answer["confidence"], "by": "ai"}
        u["guess"] = [ai_guess] + [g for g in u["guess"] if g["label"] != answer["label"]][:1]
        u["ai_reason"] = answer["reason_ar"]
        db.set_state(conn, f"nilm_unknown:{site}", items)
    _announce_unknown(conn, site, u, job["ev"], answer)


def _unknown_off(conn, site: str, ev: dict, now: float) -> None:
    _result(site, ev, "unknown", "انطفأ جهاز بلا بصمة محفوظة", "انخفاض لا يطابق أي بصمة محفوظة.")
    items = unknowns(conn, site)
    for u in reversed(items):
        if u["status"] == "open" and matches(ev["dp"], ev["pf"], u["watts"], u["pf"], ev["noisy"]):
            _result(site, ev, "unknown", f"انطفأ الجهاز المجهول (غالبًا {u['guess'][0]['label']})",
                    "نفس الجهاز الذي اشتغل قبل قليل.")
            u["status"] = "gone"
            db.set_state(conn, f"nilm_unknown:{site}", items)
            db.audit(conn, site, "T0", "agent", "unknown_gone",
                     f"انطفأ الجهاز المجهول (≈ {u['watts']} واط).", {"step_w": ev["dp"]})
            return


def set_unknown_status(conn, site: str, unknown_id: int, status: str) -> None:
    items = unknowns(conn, site)
    for u in items:
        if u["id"] == unknown_id:
            u["status"] = status
    db.set_state(conn, f"nilm_unknown:{site}", items)


def _recognised_waste(conn, site: str, now: float) -> None:
    """A recognised device (no relay on it) runs in an empty room: tell the human once. Tier 0."""
    on = db.get_state(conn, f"nilm_on:{site}") or {}
    if not on:
        return
    from backend import actions, agent, teach

    changed = False
    for fid, info in on.items():
        if info.get("tipped"):
            continue
        f = db.one(conn.execute("SELECT * FROM fingerprints WHERE site=? AND id=?", (site, int(fid))))
        if not f or f["kind"] in config.FORBIDDEN_KINDS:
            continue
        empty_s = agent.empty_for_seconds(conn, site, f["room"], now)
        if empty_s is None or empty_s < max(actions.empty_delay_s(conn, site), 30):
            continue
        info["tipped"] = changed = True
        msg = (f"{f['name']} يعمل في {room_name(conn, site, f['room'])} والغرفة فارغة. "
               f"لا يتصل بريليه، فلا يمكنني إطفاؤه. أطفئه يدويًا إن أردت (≈ {round(f['watts'])} واط).")
        db.audit(conn, site, "T0", "agent", "recognised_waste", msg, {"fingerprint_id": f["id"]})
        teach.say_ai(conn, site, msg)
    if changed:
        db.set_state(conn, f"nilm_on:{site}", on)


def status(conn, site: str) -> dict:
    """For the UI."""
    on = db.get_state(conn, f"nilm_on:{site}") or {}
    fps = fingerprints(conn, site)
    return {
        "fingerprints": [{**f, "room_name": room_name(conn, site, f["room"]), "is_on": str(f["id"]) in on}
                         for f in fps],
        "unknown": [u for u in unknowns(conn, site) if u["status"] == "open"],
    }


def clear(conn, site: str) -> None:
    """Demo reset: forget live state (open alerts, who is on). Saved fingerprints stay."""
    for key in ("nilm_unknown", "nilm_on", "nilm_changes", "nilm_fridge"):
        db.set_state(conn, f"{key}:{site}", None)
    reset_buffers(site)


# P/Q matching against relay-device signatures (used by the agent's verify step).
# A device is called "resistive" (heater, kettle, old lamp) when its PF is at least this.
RESISTIVE_PF = 0.95
# Two PF values closer than this are "the same type of load".
PF_TOLERANCE = 0.15


def load_type_ar(pf: float | None) -> str:
    if pf is None:
        return "نوع الحمل غير معروف (يلزم قياس PF)"
    if pf >= RESISTIVE_PF:
        return "حمل مقاومي (لمبة عادية، سخّان، غلّاية)"
    return "حمل فيه محرّك أو إلكترونيات (مروحة، مكيّف، شاحن)"


def pf_matches(expected: float | None, measured: float | None) -> bool | None:
    """True/False when both are known, None when we cannot say."""
    if expected is None or measured is None:
        return None
    return abs(expected - measured) <= PF_TOLERANCE


def match(d_p: float, d_q: float | None, devices: list[dict]) -> tuple[dict | None, float]:
    """Which known device best explains a jump of (d_p W, d_q VAR)?

    Distance in the (P, Q) plane. Devices whose PF was never measured are
    compared on watts only. Returns (device, distance) or (None, inf).
    """
    best, best_dist = None, math.inf
    for d in devices:
        p = d["signature_w"]
        pf = d.get("signature_pf")
        if d_q is not None and pf is not None:
            dist = math.hypot(d_p - p, d_q - reactive(p, pf))
        else:
            dist = abs(d_p - p)
        if dist < best_dist:
            best, best_dist = d, dist
    return best, best_dist
