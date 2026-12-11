"""Smart water pump: the motor that fills the roof tanks (موتور المي).

In many Jordanian homes the city water comes only on some days, and someone switches
the pump on to fill the tanks. People often forget it running. When the tank is full
the pump keeps running for nothing: it wastes electricity and, if it runs dry, it
overheats and can burn out.

Two ideas, like the smart water heater (backend/schedules.py):

1. "Did you forget the pump on?"
   We remember how long each pump run lasted (on the site clock). The usual run is
   the median of the last runs. If the pump has been on clearly longer than usual
   (ALERT_FACTOR x usual, at least MIN_ALERT_MIN), we raise a phone warning AND the
   agent asks: "Turn it off?". It is only a question: nothing is switched until the
   human presses Approve. No answer = no action (the same approval flow as always).
   Before we have measured runs, the usual run is DEFAULT_USUAL_MIN, an assumption
   (shown as "تقدير" in the UI), never a measurement.

2. Water-day schedule
   The user writes in plain Arabic when the water comes ("المي بتيجي يوم الثلاثاء الصبح").
   We suggest: pump on at that time on those days, and OFF after the usual run, so a
   forgotten pump is switched off by the schedule. The human confirms before saving,
   and the Policy Guard limits a pump window to PUMP_MAX_WINDOW_MIN (backend/policy.py).

Honest note: the Jordanian tariff is by monthly tiers, not by hour, so moving the
pump to another hour does not save dinars. What saves is not leaving it running.
"""

import re
import statistics
import time

from backend import db, policy

DEFAULT_USUAL_MIN = 30   # assumed tank-filling time until we have measured runs
MIN_RUN_MIN = 3          # shorter runs are not a tank fill (a test, a mistake); not remembered
KEEP_RUNS = 10           # how many past runs we remember per pump
MIN_RUNS = 2             # measured runs needed before we trust them over the default
ALERT_FACTOR = 1.5       # "longer than usual" = 1.5 x the usual run ...
MIN_ALERT_MIN = 20       # ... and never less than 20 minutes


# ---------------- remembering runs ----------------

def _runs_all(conn, site: str) -> dict:
    return db.get_state(conn, f"pump_runs:{site}", {}) or {}


def runs(conn, site: str, device_id: str) -> list[float]:
    return list(_runs_all(conn, site).get(device_id, []))


def record_run(conn, site: str, device_id: str, minutes: float) -> None:
    """A pump run ended. Remember how long it was (site-clock minutes)."""
    if minutes < MIN_RUN_MIN:
        return
    allr = _runs_all(conn, site)
    allr[device_id] = (allr.get(device_id, []) + [round(minutes, 1)])[-KEEP_RUNS:]
    db.set_state(conn, f"pump_runs:{site}", allr)


def usual_min(conn, site: str, device_id: str) -> tuple[float, bool]:
    """(usual run in minutes, measured?). Median of the remembered runs, or the default."""
    r = runs(conn, site, device_id)
    if len(r) >= MIN_RUNS:
        return round(statistics.median(r), 1), True
    return float(DEFAULT_USUAL_MIN), False


def limit_min(usual: float) -> int:
    return max(MIN_ALERT_MIN, round(usual * ALERT_FACTOR))


# ---------------- the "forgot it on?" check (called from backend/alerts.py) ----------------

def left_on_alert(conn, site: str, d: dict, minutes_on: float) -> dict | None:
    """The warning for a pump that has been on for `minutes_on`, or None if that is still normal."""
    usual, measured = usual_min(conn, site, d["id"])
    limit = limit_min(usual)
    if minutes_on < limit:
        return None
    basis = "حسب آخر مرات" if measured else "تقديريًا"
    return {"key": f"left_on:{d['id']}", "kind": "pump_left_on", "level": "warn",
            "title": f"هل نسيت {d['name']} شغّالًا؟",
            "body": (f"يعمل منذ {minutes_on:.0f} دقيقة، والمعتاد لتعبئة الخزان ≈ {usual:.0f} دقيقة ({basis}). "
                     "إن امتلأ الخزان فالموتور يعمل بلا فائدة، وقد يسخن ويحترق إن اشتغل ناشفًا."),
            "device_id": d["id"]}


def status(conn, site: str) -> list[dict]:
    """For the dashboard and the house: each pump, how long it has been on, and what is usual."""
    out = []
    pumps = [d for d in db.devices(conn, site) if d["kind"] == "pump"]
    if not pumps:
        return out
    since = db.get_state(conn, f"on_since:{site}", {}) or {}
    meter = db.latest_meter(conn, site)
    now = meter["meter_ts"] if meter else time.time()
    for d in pumps:
        usual, measured = usual_min(conn, site, d["id"])
        on_min = round((now - since[d["id"]]) / 60) if d["is_on"] and d["id"] in since else (0 if d["is_on"] else None)
        out.append({"id": d["id"], "name": d["name"], "room": d["room"], "is_on": bool(d["is_on"]),
                    "on_min": on_min, "usual_min": round(usual), "usual_measured": measured,
                    "limit_min": limit_min(usual), "runs": len(runs(conn, site, d["id"])),
                    "too_long": on_min is not None and on_min >= limit_min(usual)})
    return out


# ---------------- water-day schedule (rule-based) ----------------

_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")

# 0 = Sunday ... 6 = Saturday (same as backend/schedules.py)
_DAY_WORDS = [
    (r"احد", 0), (r"اثنين|اتنين|ثنين", 1), (r"ثلاثا|ثلاثاء|تلاتا|ثلثا", 2), (r"اربعا", 3),
    (r"خميس", 4), (r"جمعه", 5), (r"سبت", 6),
]
# Parts of the day -> a start time (minutes after midnight)
_PART_WORDS = [
    (r"الفجر|فجر", 5 * 60), (r"الصبح|صباح|بكير", 7 * 60), (r"الظهر|ظهر", 12 * 60),
    (r"العصر|عصر", 16 * 60), (r"المغرب|مغرب", 18 * 60), (r"المسا|مساء|بالليل|الليل", 20 * 60),
]


def _norm(text: str) -> str:
    t = (text or "").translate(_AR_DIGITS)
    t = re.sub(r"[ً-ْـ]", "", t)           # tashkeel and tatweel
    return t.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ة", "ه").replace("ى", "ي")


def water_days(hint: str) -> list[int]:
    t = _norm(hint)
    return sorted({n for rx, n in _DAY_WORDS if re.search(rx, t)})


def water_time(hint: str) -> int | None:
    """The time the water comes, in minutes after midnight. A clock time wins over a part of the day."""
    from backend.schedules import shower_times   # reads "٦ ونص", "المسا ٩" the same way
    times = shower_times(hint)
    if times:
        return times[0]
    t = _norm(hint)
    for rx, minute in _PART_WORDS:
        if re.search(rx, t):
            return minute
    return None


def _round_up(minutes: float, step: int = 5) -> int:
    return int(-(-minutes // step) * step)


def suggest_schedule(conn, site: str, hint: str) -> dict:
    """Pump on when the water comes, off after the usual fill time (+ a small margin)."""
    from backend import schedules
    from backend.actions import ActionError, require_site
    require_site(site)
    pump = next((d for d in db.devices(conn, site) if d["kind"] == "pump"
                 and policy.check_timer(d, 1).allowed), None)
    if not pump:
        raise ActionError("لا يوجد موتور مي في هذا الموقع. أضفه أولًا من البيت التفاعلي.")
    days = water_days(hint)
    start = water_time(hint)
    usual, measured = usual_min(conn, site, pump["id"])
    run = min(policy.PUMP_MAX_WINDOW_MIN, max(policy.MIN_WINDOW_MIN, _round_up(usual * 1.2)))
    notes = []
    if start is None:
        start = 7 * 60
        notes.append("لم تذكر وقتًا، فاخترنا ٧ الصبح. عدّله كما تشاء.")
    if not days:
        notes.append("لم تذكر أيامًا، فالجدول لكل يوم. اكتب مثلًا «الثلاثاء والسبت» ليكون أدق.")
    end = (start + run) % 1440
    on_t, off_t = f"{start // 60:02d}:{start % 60:02d}", f"{end // 60:02d}:{end % 60:02d}"
    decision = policy.check_schedule(pump, on_t, off_t)
    if not decision.allowed:
        raise ActionError(decision.reason_ar)
    basis = "حسب آخر مرات التعبئة" if measured else "تقديرًا، إلى أن نقيس أول مرات"
    reply = (f"نشغّل {pump['name']} وقت وصول المي، ونطفئه بعد {schedules.fmt_minutes(run)} "
             f"(المعتاد ≈ {usual:.0f} دقيقة {basis}، مع هامش صغير). هكذا لا يبقى شغّالًا إن نسيه أحد.")
    est = schedules.estimate_day(conn, site, pump, on_t, off_t)
    return {"device_id": pump["id"], "device_name": pump["name"], "reply": reply, "notes": notes,
            "items": [{"on_time": on_t, "off_time": off_t, "why": "تعبئة الخزانات وقت وصول المي", "estimate": est}],
            "days": days, "days_text": schedules.days_text(schedules.normalize_days(days) if days else None),
            "by": "rules"}


def apply_schedule(conn, site: str, device_id: str, on_time: str, off_time: str, days=None) -> dict:
    """Save the pump schedule the human confirmed (replaces the pump's old schedules)."""
    from backend import schedules
    from backend.actions import ActionError, require_device
    d = require_device(conn, site, device_id)
    if d["kind"] != "pump":
        raise ActionError("هذا الجهاز ليس موتور مي.")
    on_t, off_t = schedules.normalize_time(on_time), schedules.normalize_time(off_time)
    if not (on_t and off_t):
        raise ActionError("يجب تحديد وقت التشغيل ووقت الإطفاء.")
    decision = policy.check_schedule(d, on_t, off_t)
    if not decision.allowed:
        raise ActionError(decision.reason_ar)
    norm_days = schedules.normalize_days(days) if days else None
    conn.execute("DELETE FROM schedules WHERE site=? AND device_id=?", (site, device_id))
    conn.execute(
        "INSERT INTO schedules (site, device_id, on_time, off_time, days, enabled, source, created_ts) "
        "VALUES (?,?,?,?,?,1,'suggested',?)", (site, device_id, on_t, off_t, norm_days, time.time()))
    db.audit(conn, site, schedules.TIER, "human", "pump_schedule",
             f"جدول موتور المي الذكي: {on_t}–{off_t} · {schedules.days_text(norm_days)}. أكّده المستخدم.")
    return {"ok": True}
