"""Smart water pump: the motor that fills the roof tanks.

Two jobs, both rule-based and explainable:

1. Planner ("مخطّط الضخّ"). The owner says on which days the municipal water
   arrives and when (morning / noon / evening). The agent proposes one pumping
   window per water day, outside the evening peak, never longer than the
   maximum run time. It shows the expected kWh and JD per week (ESTIMATED from
   the pump's load signature, never shown as a measured saving) and saves
   nothing until the human says "yes".

2. "Forgot the pump on?" warning. People often forget the pump running after
   the tank is full. When it runs longer than its usual time, or longer than
   its maximum run time, the agent raises a warning (website, phone, and the
   device buzzer). The warning's "أطفئها؟" button only creates a normal
   approval request: the pump is NEVER switched off without a human's yes.

The usual run time is learned from the pump's own past runs (median of the
last runs), starting from the value in config/sites.json.

All times are on the site clock (the simulator runs 60x faster).
"""

import statistics

from backend import alerts, billing, config, db, policy, schedules
from backend.actions import ActionError, require_device, require_site

KIND = "pump"
DEFAULT_USUAL_MIN = 20     # used until the pump has run a few times
DEFAULT_MAX_MIN = 30       # maximum run time per session
LEARN_RUNS = 5             # the usual time is the median of the last runs ...
LEARN_MIN_RUNS = 3         # ... once there are at least this many
OVER_FACTOR = 1.25         # "longer than usual" = 25 % longer (and at least ...)
OVER_MIN_EXTRA = 5         # ... 5 minutes longer)

# When the water usually arrives -> when we propose to pump (after the water is in
# the ground tank, and outside the evening peak 17:00-23:00).
PARTS = {
    "morning": {"label": "صباحًا", "start": "07:00",
                "why": "بعد وصول الماء صباحًا بقليل، وقبل ساعات الذروة المسائية."},
    "noon": {"label": "ظهرًا", "start": "14:00",
             "why": "بعد وصول الماء ظهرًا، وقبل ساعات الذروة المسائية."},
    "evening": {"label": "مساءً", "start": "23:00",
                "why": "الماء يصل مساءً، فنضخّ بعد انتهاء ساعات الذروة (بعد ١١ ليلًا)."},
}


# ---------- settings and status ----------

def pumps(conn, site: str) -> list[dict]:
    return [d for d in db.devices(conn, site) if d["kind"] == KIND]


def _cfg(site: str, device_id: str) -> dict:
    for d in config.load_sites()[site].get("devices", []):
        if d["id"] == device_id:
            return d.get("pump") or {}
    return {}


def settings(conn, site: str, device_id: str) -> dict:
    """usual / max minutes, water days and part of day (saved after the human applies a plan)."""
    cfg = _cfg(site, device_id)
    s = db.get_state(conn, f"pump:{site}:{device_id}", None) or {}
    runs = s.get("runs", [])
    usual = cfg.get("usual_min", DEFAULT_USUAL_MIN)
    learned = len(runs) >= LEARN_MIN_RUNS
    if learned:
        usual = round(statistics.median(runs[-LEARN_RUNS:]))
    return {"usual_min": usual, "usual_learned": learned, "runs": runs,
            "max_min": s.get("max_min", cfg.get("max_min", DEFAULT_MAX_MIN)),
            "days": s.get("days"), "part": s.get("part")}


def _save(conn, site: str, device_id: str, **changes) -> None:
    s = db.get_state(conn, f"pump:{site}:{device_id}", None) or {}
    s.update(changes)
    db.set_state(conn, f"pump:{site}:{device_id}", s)


def limit_min(st: dict) -> int:
    """After how many minutes a run counts as "too long"."""
    over_usual = max(round(st["usual_min"] * OVER_FACTOR), st["usual_min"] + OVER_MIN_EXTRA)
    return min(over_usual, st["max_min"])


def running_minutes(conn, site: str, device_id: str, now: float | None = None) -> float | None:
    """Minutes the pump has been on (site clock). None when it is off."""
    d = db.device(conn, site, device_id)
    if not d or not d["is_on"]:
        return None
    since = (db.get_state(conn, f"on_since:{site}", {}) or {}).get(device_id)
    now = now if now is not None else schedules.site_now(conn, site)
    if since is None or now is None:
        return 0.0
    return max(0.0, (now - since) / 60)


def status(conn, site: str) -> list[dict]:
    """For the dashboard and the phone: each pump with its live timer."""
    out = []
    open_alerts = {a["device_id"]: a for a in db.rows(conn.execute(
        "SELECT id, device_id, user_state FROM alerts WHERE site=? AND kind='pump_long' AND active=1", (site,)))}
    for d in pumps(conn, site):
        st = settings(conn, site, d["id"])
        mins = running_minutes(conn, site, d["id"])
        a = open_alerts.get(d["id"])
        out.append({
            "id": d["id"], "name": d["name"], "room": d["room"], "is_on": bool(d["is_on"]),
            "running_min": None if mins is None else round(mins, 1),
            "usual_min": st["usual_min"], "usual_learned": st["usual_learned"], "max_min": st["max_min"],
            "limit_min": limit_min(st), "over": mins is not None and mins >= limit_min(st),
            "alert_id": a and a["id"], "alert_state": a and a["user_state"],
            "days": st["days"], "part": st["part"],
            "days_text": schedules.days_text(st["days"]) if st["days"] else None,
            "watts": round(d["signature_w"]),
        })
    return out


# ---------- the "forgot the pump?" warning (called by alerts.check every second) ----------

def check(conn, site: str, meter: dict) -> list[dict]:
    t = meter["meter_ts"]
    since = db.get_state(conn, f"on_since:{site}", {}) or {}
    was_on = db.get_state(conn, f"pump_on:{site}", {}) or {}
    now_on, out = {}, []
    for d in pumps(conn, site):
        start = since.get(d["id"]) if d["is_on"] else None
        if d["is_on"]:
            now_on[d["id"]] = start if start is not None else t
        elif d["id"] in was_on:
            _learn_run(conn, site, d["id"], (t - was_on[d["id"]]) / 60)
        if not d["is_on"]:
            continue
        st = settings(conn, site, d["id"])
        mins = (t - now_on[d["id"]]) / 60
        lim = limit_min(st)
        if mins >= lim:
            why = (f"وعادةً تأخذ {st['usual_min']} دقيقة" if mins >= st["usual_min"] else "")
            out.append({
                "key": f"pump_long:{d['id']}", "kind": "pump_long", "level": alerts.WARN,
                "title": "هل نسيتَ المضخة شغّالة؟",
                "body": f"{d['name']} تعمل منذ {round(mins)} دقيقة، {why}. قد يكون الخزان ممتلئًا.".replace("، .", "."),
                "device_id": d["id"]})
    db.set_state(conn, f"pump_on:{site}", now_on)
    return out


def _learn_run(conn, site: str, device_id: str, minutes: float) -> None:
    """Remember how long a finished run took (ignores blips and runs left on for hours)."""
    if not 3 <= minutes <= 180:
        return
    st = db.get_state(conn, f"pump:{site}:{device_id}", None) or {}
    runs = (st.get("runs") or []) + [round(minutes)]
    _save(conn, site, device_id, runs=runs[-10:])


def buzz(conn, site: str) -> bool:
    """The device buzzer sounds while a pump warning is open and nobody has answered it."""
    row = conn.execute("SELECT 1 FROM alerts WHERE site=? AND kind='pump_long' AND active=1 "
                       "AND user_state IS NULL LIMIT 1", (site,)).fetchone()
    return row is not None


# ---------- the planner ----------

def _pump(conn, site: str, device_id: str | None) -> dict:
    if device_id:
        d = require_device(conn, site, device_id)
        if d["kind"] != KIND:
            raise ActionError("هذا الجهاز ليس مضخة ماء.")
        return d
    ps = pumps(conn, site)
    if not ps:
        raise ActionError("لا توجد مضخة ماء في هذا الموقع.")
    return ps[0]


def _add_minutes(hhmm: str, minutes: int) -> str:
    m = (policy._minutes(hhmm) + minutes) % 1440
    return f"{m // 60:02d}:{m % 60:02d}"


def _price(conn, site: str) -> float:
    tariff = config.load_tariff()
    ttype = db.get_state(conn, f"tariff_type:{site}", tariff["default_type"])
    meter = db.latest_meter(conn, site) or {}
    return billing.marginal_price(meter.get("energy_kwh") or 0.0, tariff, ttype)


def suggest(conn, site: str, days, part: str, max_min: int | None = None, device_id: str | None = None) -> dict:
    """Propose a weekly pumping schedule. Saves nothing."""
    require_site(site)
    d = _pump(conn, site, device_id)
    st = settings(conn, site, d["id"])
    days_s = schedules.normalize_days(days if days is not None else [])
    if part not in PARTS:
        raise ActionError("اختر متى يصل الماء: صباحًا أو ظهرًا أو مساءً.")
    max_min = int(max_min or st["max_min"])
    # Pump for the usual time, plus a margin, but never more than the maximum run time.
    run = min(max_min, max(st["usual_min"] + 5, 10))
    on_t = PARTS[part]["start"]
    off_t = _add_minutes(on_t, run)
    decision = policy.check_schedule(d, on_t, off_t)
    if not decision.allowed:
        raise ActionError(decision.reason_ar)
    n_days = len(days_s) if days_s else 7
    kwh_week = d["signature_w"] * run / 60 / 1000 * n_days
    price = _price(conn, site)
    return {
        "device_id": d["id"], "device_name": d["name"], "days": days_s, "days_text": schedules.days_text(days_s),
        "part": part, "on_time": on_t, "off_time": off_t, "run_min": run, "max_min": max_min,
        "usual_min": st["usual_min"], "usual_learned": st["usual_learned"],
        "why": PARTS[part]["why"],
        "estimate_week": {"kwh": round(kwh_week, 2), "jod": round(kwh_week * price, 3)},   # estimated, not measured
        "guard": f"لن يشغّلها الجدول أكثر من {max_min} دقيقة في المرة الواحدة.",
        "by": "rules",
    }


def apply(conn, site: str, device_id: str, days, part: str, max_min: int) -> dict:
    """Save the plan the human confirmed (replaces the pump's old schedules)."""
    plan = suggest(conn, site, days, part, max_min, device_id)
    d = require_device(conn, site, device_id)
    conn.execute("DELETE FROM schedules WHERE site=? AND device_id=?", (site, device_id))
    conn.execute(
        "INSERT INTO schedules (site, device_id, on_time, off_time, days, enabled, source, created_ts) "
        "VALUES (?,?,?,?,?,1,'suggested',strftime('%s','now'))",
        (site, device_id, plan["on_time"], plan["off_time"], plan["days"]))
    _save(conn, site, device_id, max_min=plan["max_min"], days=plan["days"], part=part)
    db.audit(conn, site, schedules.TIER, "human", "pump_schedule",
             f"جدول المضخة الذكي: {d['name']} {plan['on_time']}–{plan['off_time']} · {plan['days_text']} "
             f"(أقصى مدة {plan['max_min']} دقيقة). أكّده المستخدم.")
    return {"ok": True, **plan}
