"""WattWise backend: one FastAPI server for the ESP32, the simulator, the dashboard and the phone app.

Run:  uvicorn backend.main:app --host 0.0.0.0 --port 8000
"""

import asyncio
from contextlib import asynccontextmanager

import hmac

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend import (actions, agent, alerts, assistant, bill_reader, chat, config, connectivity, db, discovery, llm, plugs, pump,
                     report,
                     schedules, smartplugs, state, teach)
from backend import backup, swap
from backend.plugs import scan as plug_scan


async def _agent_loop():
    while True:
        try:
            await asyncio.to_thread(agent.tick_all)
        except Exception as exc:  # keep the loop alive, never crash the server
            print("agent tick failed:", exc)
        await asyncio.sleep(config.AGENT_INTERVAL_S)


async def _plug_loop():
    """Push the wanted on/off state to every WiFi smart plug and read it back (watts)."""
    while True:
        try:
            await asyncio.to_thread(smartplugs.sync_all)
        except Exception as exc:  # a plug problem must never crash the server
            print("plug sync failed:", exc)
        await asyncio.sleep(config.PLUG_POLL_S)


def _backup_push() -> int:
    with db.connect() as conn:
        return backup.push(conn)


async def _backup_loop():
    """Online copy only: send changed tables to Supabase every few seconds."""
    while True:
        await asyncio.sleep(config.BACKUP_INTERVAL_S)
        try:
            await asyncio.to_thread(_backup_push)
        except Exception as exc:   # never let the backup stop the server
            backup.status["last_error"] = f"loop: {exc}"


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    smartplugs.restore_simulated()
    task = asyncio.create_task(_agent_loop())
    plug_task = asyncio.create_task(_plug_loop())
    backup_task = asyncio.create_task(_backup_loop()) if backup.enabled() else None
    announcer = discovery.Announcer()   # lets the phone app find this laptop on the Wi-Fi
    announcer.start()
    yield
    announcer.stop()
    task.cancel()
    plug_task.cancel()
    if backup_task:
        backup_task.cancel()
        await asyncio.to_thread(_backup_push)   # last copy before the host stops us


app = FastAPI(title="WattWise", lifespan=lifespan)


def _key_ok(given: str | None, expected: str) -> bool:
    return not expected or hmac.compare_digest((given or "").encode(), expected.encode())


def _is_real_device_site(site: str) -> bool:
    return (config.load_sites().get(site) or {}).get("source") == "device"


@app.middleware("http")
async def control_key_guard(request: Request, call_next):
    """Online copy only: changes to a REAL device site (the lab relays) need the control key."""
    path = request.url.path
    if config.CONTROL_KEY and request.method not in ("GET", "HEAD", "OPTIONS"):
        parts = path.strip("/").split("/")
        protected = (path == "/api/internet/simulate"
                     or (len(parts) >= 3 and parts[:2] == ["api", "sites"] and _is_real_device_site(parts[2])))
        if protected and not _key_ok(request.headers.get("x-control-key"), config.CONTROL_KEY):
            return JSONResponse({"detail": "هذا جهاز حقيقي ويلزم مفتاح التحكم: في التطبيق من تبويب «الأمان»، وفي المتصفح بالرابط الذي فيه ?key=..."},
                                status_code=401)
    return await call_next(request)


def _run(fn, *args, **kwargs):
    """Run an action in a DB transaction and turn ActionError into HTTP 400."""
    try:
        with db.connect() as conn:
            return fn(conn, *args, **kwargs)
    except actions.ActionError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# ---------- request bodies ----------

class Meter(BaseModel):
    power_w: float
    energy_kwh: float | None = None
    voltage_v: float | None = None
    current_a: float | None = None
    freq_hz: float | None = None
    pf: float | None = Field(default=None, ge=0, le=1)   # power factor (PZEM-004T v3)


class Circuit(BaseModel):
    """Optional: the PZEM clamped on one room's breaker (teach mode)."""
    room_id: str
    power_w: float
    pf: float | None = Field(default=None, ge=0, le=1)


class RoomReading(BaseModel):
    room_id: str
    temp_c: float | None = None
    humidity: float | None = None
    light: float | None = None
    occupied: bool | None = None
    window_open: bool | None = None


class Reading(BaseModel):
    site: str
    source: str = "device"
    meter_ts: float | None = None
    # None = the device has no working meter yet (e.g. the PZEM is being replaced): room sensors are
    # still stored, but with no meter data the agent takes no automatic action (fail-safe rule).
    meter: Meter | None = None
    rooms: list[RoomReading] = []
    circuit: Circuit | None = None
    estop_pressed: bool = False
    ev: dict | None = None          # optional: what a home EV charger reports (battery %, plugged in)


class Goal(BaseModel):
    text: str = Field(max_length=500)
    bill_target_jd: float | None = Field(default=None, ge=1, le=1000)


class Toggle(BaseModel):
    on: bool
    confirmed: bool = False


class Setpoint(BaseModel):
    value: float


class Scenario(BaseModel):
    name: str


class TariffType(BaseModel):
    type: str


class EmptyDelay(BaseModel):
    minutes: float   # 0 = the quick demo default


class LearnStart(BaseModel):
    kind: str


class NewDevice(BaseModel):
    kind: str
    room: str
    name: str = Field(default="", max_length=60)
    allow: bool = True
    # What the agent may do with it: "approval" (suggest switching off, with the human's yes),
    # "manual" (watch and warn only) or "protected" (never switched, like a fridge).
    access: str | None = None
    max_min: int | None = Field(default=None, ge=5, le=60)   # water pump: warn after this many minutes
    # Watts from the device's label, when the meter cannot measure it (lab without a working PZEM).
    label_w: float | None = Field(default=None, ge=1, le=3500)


class PlugTarget(BaseModel):
    brand: str
    host: str = Field(max_length=100)
    options: dict = Field(default_factory=dict)
    kind: str = "other"


class NewPlug(PlugTarget):
    room: str
    name: str = Field(default="", max_length=60)
    allow: bool = True
    confirm_high_power: bool = False
    model: str | None = Field(default=None, max_length=60)
class TeachStart(BaseModel):
    room: str


class ChatText(BaseModel):
    text: str = Field(max_length=300)


class ChatFile(BaseModel):
    # base64 of a bill photo or PDF (a data: URL is fine). Read once, never saved.
    file_b64: str = Field(max_length=6_000_000)


class Command(BaseModel):
    text: str = Field(max_length=300)


class BillPhoto(BaseModel):
    # base64 of a JPG/PNG/WEBP photo (a data: URL is fine). Used once, never saved.
    image_b64: str = Field(max_length=6_000_000)


class BillNumbers(BaseModel):
    kwh: float = Field(gt=0, le=100_000)
    days: float | None = Field(default=None, gt=0, le=120)
    amount_jod: float | None = Field(default=None, gt=0, le=100_000)


class NewSchedule(BaseModel):
    device_id: str
    on_time: str | None = None
    off_time: str | None = None
    days: list[int] | None = None     # 0 = Sunday ... 6 = Saturday; empty/None = every day
    preview: bool = False             # True = only check and estimate, save nothing (the review step)


class NewTimer(BaseModel):
    device_id: str
    minutes: int
    turn_on: bool = False
    # run_now=True: "for N minutes". Switch to the opposite now, then to turn_on after N.
    # (turn_on=False + run_now: "run it FOR 30 min"; turn_on=True + run_now: "keep it off FOR 30 min")
    run_now: bool = False


class Offline(BaseModel):
    offline: bool


class Enabled(BaseModel):
    enabled: bool


class HeaterHint(BaseModel):
    hint: str = Field(default="", max_length=200)


class HeaterWindows(BaseModel):
    device_id: str
    windows: list[dict] = Field(max_length=3)


# ---------- device / simulator side ----------

@app.get("/api/health")
def health():
    return {"ok": True, "app": "wattwise",
            "backup": {"enabled": backup.enabled(), **backup.status}}


@app.get("/api/connect")
def connect_info():
    """The address the phone app should use (also inside the QR code)."""
    return {"url": discovery.server_url()}


@app.get("/api/connect/qr.svg")
def connect_qr(path: str = ""):
    """QR with the server address. With ?path=/app.html?site=home it opens that page directly
    (the judge scans it and gets the approval page on their own phone)."""
    if path and (not path.startswith("/") or path.startswith("//") or len(path) > 200):
        raise HTTPException(status_code=400, detail="bad path")
    return Response(discovery.qr_svg(discovery.server_url() + path), media_type="image/svg+xml")


# ---------- internet (the offline demo) ----------

@app.get("/api/internet")
def get_internet():
    s = connectivity.snapshot()
    return {"online": connectivity.is_online(), "forced": s["forced_offline"], "checked": s["online"] is not None}


@app.post("/api/internet/simulate")
def post_internet_simulate(body: Offline):
    """Rehearsal switch: pretend the internet is gone. The UI labels it as simulated."""
    connectivity.set_forced_offline(body.offline)
    with db.connect() as conn:
        agent.note_internet_changes(conn)
    return {"ok": True, "online": connectivity.is_online()}


@app.post("/api/readings")
def post_reading(reading: Reading, x_device_key: str | None = Header(default=None)):
    if _is_real_device_site(reading.site) and not _key_ok(x_device_key, config.DEVICE_KEY):
        raise HTTPException(401, "wrong or missing device key")
    _run(actions.ingest, reading.model_dump())
    return {"ok": True}


@app.get("/api/sites/{site}/commands")
def get_commands(site: str):
    return _run(actions.commands_for, site)


# ---------- dashboard / phone app ----------

@app.get("/api/sites")
def list_sites():
    return {k: {"name": v["name"], "source": v["source"]} for k, v in config.load_sites().items()}


@app.get("/api/sites/{site}/report", response_class=HTMLResponse)
def savings_report(site: str):
    """Printable savings report (M&V, verified actions, approvals, audit log)."""
    return HTMLResponse(_run(report.build, site))


@app.get("/api/sites/{site}/state")
def get_state(site: str):
    return _run(state.build, site)


@app.post("/api/sites/{site}/goal")
def post_goal(site: str, goal: Goal):
    return _run(actions.set_goal, site, goal.text, goal.bill_target_jd)


@app.post("/api/sites/{site}/goal/cancel")
def post_goal_cancel(site: str):
    """Cancel the goal: the agent stops working on it (a waiting request is cancelled too)."""
    return _run(actions.cancel_goal, site)


@app.post("/api/sites/{site}/approvals/{approval_id}/approve")
def post_approve(site: str, approval_id: int):
    return _run(actions.approve, site, approval_id)


@app.post("/api/sites/{site}/approvals/{approval_id}/reject")
def post_reject(site: str, approval_id: int):
    return _run(actions.reject, site, approval_id)


@app.get("/api/sites/{site}/alerts")
def get_alerts(site: str):
    """Warnings from the agent. The phone app turns new ones into local notifications."""
    return _run(alerts.listing, site, 20)


@app.post("/api/sites/{site}/alerts/{alert_id}/act")
def post_alert_act(site: str, alert_id: int):
    """"أطفئه؟" on a warning: creates an approval request only. Nothing is switched yet."""
    return _run(alerts.act, site, alert_id)


@app.post("/api/sites/{site}/alerts/{alert_id}/dismiss")
def post_alert_dismiss(site: str, alert_id: int):
    return _run(alerts.dismiss, site, alert_id)


@app.post("/api/sites/{site}/devices/{device_id}/toggle")
def post_toggle(site: str, device_id: str, body: Toggle):
    return _run(actions.human_toggle, site, device_id, body.on, body.confirmed)


@app.post("/api/sites/{site}/devices/{device_id}/setpoint")
def post_setpoint(site: str, device_id: str, body: Setpoint):
    return _run(actions.set_setpoint, site, device_id, body.value)


@app.post("/api/sites/{site}/estop")
def post_estop(site: str):
    _run(actions.emergency_stop, site)
    return {"ok": True}


@app.post("/api/sites/{site}/estop/release")
def post_estop_release(site: str):
    _run(actions.release_estop, site)
    return {"ok": True}


@app.post("/api/sites/{site}/reset")
def post_reset(site: str):
    _run(actions.reset_demo, site)
    return {"ok": True}


@app.post("/api/sites/{site}/scenario")
def post_scenario(site: str, body: Scenario):
    _run(actions.set_scenario, site, body.name)
    return {"ok": True}


@app.post("/api/sites/{site}/empty-delay")
def post_empty_delay(site: str, body: EmptyDelay):
    """The user picks how long a room must be empty before the agent notifies them."""
    return _run(actions.set_empty_delay, site, body.minutes)


@app.post("/api/sites/{site}/tariff")
def post_tariff(site: str, body: TariffType):
    if body.type not in config.load_tariff()["types"]:
        raise HTTPException(status_code=400, detail="نوع اشتراك غير معروف.")
    with db.connect() as conn:
        db.set_state(conn, f"tariff_type:{site}", body.type)
    return {"ok": True}


@app.post("/api/sites/{site}/learn")
def post_learn(site: str, body: LearnStart):
    return _run(actions.start_learning, site, body.kind)


@app.delete("/api/sites/{site}/learn")
def delete_learn(site: str):
    _run(actions.cancel_learning, site)
    return {"ok": True}


@app.post("/api/sites/{site}/devices")
def post_device(site: str, body: NewDevice):
    return _run(actions.add_device, site, body.room, body.name, body.kind, body.allow, body.access, body.max_min, body.label_w)


class SwapAnswer(BaseModel):
    name: str = Field(default="", max_length=60)
    kind: str | None = None


@app.post("/api/sites/{site}/swap/{swap_id}/accept")
def post_swap_accept(site: str, swap_id: int, body: SwapAnswer):
    """Yes: a different device is on this relay socket now. Move the relay to it."""
    return _run(swap.accept, site, swap_id, body.name, body.kind)


@app.post("/api/sites/{site}/swap/{swap_id}/dismiss")
def post_swap_dismiss(site: str, swap_id: int):
    """No: it is still the same device (its fingerprint is updated)."""
    return _run(swap.dismiss, site, swap_id)


# ---------- WiFi smart plugs (Shelly, TP-Link Tapo/Kasa, Tuya, Sonoff/Tasmota, simulated) ----------

@app.get("/api/plugs/brands")
def get_plug_brands():
    return {"brands": plugs.BRANDS, "default_max_a": plugs.DEFAULT_MAX_A}


@app.get("/api/sites/{site}/plugs/scan")
def get_plug_scan(site: str, lan: bool = True):
    """Look for smart plugs on the local Wi-Fi (a few seconds). Changes nothing."""
    if site not in config.load_sites():
        raise HTTPException(status_code=400, detail="هذا الموقع غير معروف.")
    with db.connect() as conn:
        used = {p["host"] for p in smartplugs.by_device(conn, site).values()}
    found = plug_scan.scan(include_lan=lan)
    for f in found:
        f["added"] = f["host"] in used
        f["brand_name"] = plugs.brand_name(f["brand"])
        f["simulated"] = f["brand"] == "simulated"
    return {"plugs": found}


@app.post("/api/sites/{site}/plugs/check")
def post_plug_check(site: str, body: PlugTarget):
    """Talk to the plug once and show the safety check. Changes nothing."""
    try:
        return smartplugs.check(site, body.brand, body.host, body.options, body.kind)
    except actions.ActionError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/sites/{site}/plugs")
def post_plug(site: str, body: NewPlug):
    return _run(smartplugs.add, site, body.brand, body.host, body.options, body.name, body.room, body.kind,
                body.allow, body.confirm_high_power, body.model)


@app.delete("/api/sites/{site}/plugs/{device_id}")
def delete_plug(site: str, device_id: str):
    _run(smartplugs.remove, site, device_id)
    return {"ok": True}
# ---------- teach mode: the AI learns each room's appliances by talking ----------

@app.get("/api/sites/{site}/teach")
def get_teach(site: str):
    return _run(teach.state, site)


@app.post("/api/sites/{site}/teach/start")
def post_teach_start(site: str, body: TeachStart):
    return _run(teach.start, site, body.room)


@app.post("/api/sites/{site}/teach/done")
def post_teach_done(site: str):
    return _run(teach.finish, site)


@app.post("/api/sites/{site}/teach/cancel")
def post_teach_cancel(site: str):
    return _run(teach.cancel, site)


@app.post("/api/sites/{site}/teach/say")
def post_teach_say(site: str, body: ChatText):
    """The user's reply in the conversation. Saving fingerprints needs an explicit yes."""
    return _run(teach.say, site, body.text)


@app.delete("/api/sites/{site}/fingerprints/{fp_id}")
def delete_fingerprint(site: str, fp_id: int):
    return _run(teach.delete_fingerprint, site, fp_id)


# ---------- talking to the agent (commands, analysis, report) ----------

@app.post("/api/sites/{site}/command/parse")
def post_command_parse(site: str, body: Command):
    """Understand the order and show what would happen. Changes nothing."""
    return _run(assistant.parse_command, site, body.text)


@app.post("/api/sites/{site}/command/run")
def post_command_run(site: str, body: Command):
    """The human confirmed: parse again on the server and run only the allowed items."""
    return _run(assistant.run_command, site, body.text)


# The assistant chat (the app's first page). Nothing switches without "confirm".

@app.get("/api/sites/{site}/chat")
def get_chat(site: str):
    return _run(chat.history, site)


@app.post("/api/sites/{site}/chat")
def post_chat(site: str, body: ChatText):
    return _run(chat.say, site, body.text)


@app.post("/api/sites/{site}/chat/file")
def post_chat_file(site: str, body: ChatFile):
    """The owner attached a bill (photo or PDF) in the chat. It is read, answered, and not stored."""
    return _run(chat.say_file, site, body.file_b64)


@app.post("/api/sites/{site}/chat/new")
def post_chat_new(site: str):
    return _run(chat.new_chat, site)


@app.post("/api/sites/{site}/chat/{msg_id}/confirm")
def post_chat_confirm(site: str, msg_id: int):
    """The owner said yes to a plan in the chat: parse again, Policy Guard again, then run."""
    return _run(chat.confirm, site, msg_id)


@app.post("/api/sites/{site}/chat/{msg_id}/cancel")
def post_chat_cancel(site: str, msg_id: int):
    return _run(chat.cancel, site, msg_id)


@app.get("/api/sites/{site}/why")
def get_why(site: str):
    return _run(assistant.why_bill, site)


@app.get("/api/ai/status")
def get_ai_status():
    """Is the Claude key working? Shows only yes/no, the model and this month's spend, never the key."""
    with db.connect() as conn:
        brain = llm.status(conn)
    return {"key": llm.check_key(), "brain": brain,
            "limits": {"monthly_budget_usd": config.LLM_MONTHLY_BUDGET_USD,
                       "max_calls_per_hour": config.LLM_MAX_CALLS_PER_HOUR}}


@app.get("/api/bill/status")
def get_bill_status():
    """Can the server read bill photos now (is there an API key)? If not, the apps show the manual form."""
    with db.connect() as conn:
        return bill_reader.status(conn)


@app.post("/api/sites/{site}/bill/photo")
def post_bill_photo(site: str, body: BillPhoto):
    """Claude reads the bill photo; the code checks it against the tariff and the meter. Photo is not stored."""
    return _run(bill_reader.from_photo, site, body.image_b64)


@app.post("/api/sites/{site}/bill/manual")
def post_bill_manual(site: str, body: BillNumbers):
    """Same analysis from numbers typed by hand (works with no key and no internet)."""
    return _run(bill_reader.from_manual, site, body.kwh, body.days, body.amount_jod)


@app.get("/api/sites/{site}/weekly.txt", response_class=PlainTextResponse)
def get_weekly(site: str):
    text = _run(assistant.weekly_report, site)
    return PlainTextResponse(text, headers={
        "Content-Disposition": f'attachment; filename="wattwise-weekly-{site}.txt"'})


# ---------- timers and schedules (on/off only) ----------

@app.get("/api/sites/{site}/schedules")
def get_schedules(site: str):
    return _run(schedules.listing, site)


@app.post("/api/sites/{site}/schedules")
def post_schedule(site: str, body: NewSchedule):
    if body.preview:
        return _run(schedules.preview_schedule, site, body.device_id, body.on_time, body.off_time, body.days)
    return _run(schedules.add_schedule, site, body.device_id, body.on_time, body.off_time, days=body.days)


@app.post("/api/sites/{site}/schedules/{schedule_id}/enabled")
def post_schedule_enabled(site: str, schedule_id: int, body: Enabled):
    _run(schedules.set_enabled, site, schedule_id, body.enabled)
    return {"ok": True}


@app.delete("/api/sites/{site}/schedules/{schedule_id}")
def delete_schedule(site: str, schedule_id: int):
    _run(schedules.delete_schedule, site, schedule_id)
    return {"ok": True}


@app.post("/api/sites/{site}/timers")
def post_timer(site: str, body: NewTimer):
    return _run(schedules.add_timer, site, body.device_id, body.minutes, body.turn_on, body.run_now)


@app.delete("/api/sites/{site}/timers/{timer_id}")
def delete_timer(site: str, timer_id: int):
    _run(schedules.delete_timer, site, timer_id)
    return {"ok": True}


@app.post("/api/sites/{site}/heater/suggest")
def post_heater_suggest(site: str, body: HeaterHint):
    """A proposal only. Nothing is saved until the human confirms with /heater/apply."""
    return _run(schedules.suggest_heater, site, body.hint)


@app.post("/api/sites/{site}/heater/apply")
def post_heater_apply(site: str, body: HeaterWindows):
    return _run(schedules.apply_heater, site, body.device_id, body.windows)


class PumpPlan(BaseModel):
    days: list[int] = []          # 0 = Sunday ... 6 = Saturday: the days the water arrives
    part: str = "morning"         # morning / noon / evening: when it usually arrives
    max_min: int | None = None    # maximum run time per session (minutes)
    device_id: str | None = None


@app.post("/api/sites/{site}/pump/suggest")
def post_pump_suggest(site: str, body: PumpPlan):
    """A proposal only (estimated kWh / JD). Nothing is saved until /pump/apply."""
    return _run(pump.suggest, site, body.days, body.part, body.max_min, body.device_id)


@app.post("/api/sites/{site}/pump/apply")
def post_pump_apply(site: str, body: PumpPlan):
    if not body.device_id or not body.max_min:
        raise HTTPException(400, "device_id و max_min مطلوبان.")
    return _run(pump.apply, site, body.device_id, body.days, body.part, body.max_min)


# ---------- web pages ----------

@app.get("/")
def root():
    return RedirectResponse("/index.html")


app.mount("/", StaticFiles(directory=config.ROOT / "frontend"), name="frontend")
