"""LLM planner and explainer (optional layer on top of the rule-based agent).

What the LLM is allowed to do:
  - split the goal into a short Arabic plan,
  - look at the data through tools (sensors, weather, tariff, detected waste),
  - choose ONE of the waste candidates (or none) and explain it in plain Arabic.

What it is NOT allowed to do: switch anything. Its choice goes back to the
agent loop, which asks the Policy Guard again and then asks the human.
If there is no key, no internet, the budget is spent, or the answer is late or
broken, the agent uses the rule-based planner instead (fallback).

The provider is behind a tiny interface (`Provider.run`), so another model
provider can be added without touching the agent.
"""

import json
import time
from dataclasses import dataclass, field

from backend import config, connectivity, db, weather


class ProviderError(Exception):
    """The provider could not give a usable answer (network, API error, refusal...)."""


class BadFileError(ProviderError):
    """The API refused this one file (damaged, unsupported). The provider itself is still up."""


@dataclass
class RunResult:
    final_tool: str | None = None       # name of the "final" tool the model called
    final_input: dict = field(default_factory=dict)
    text: str = ""
    input_tokens: int = 0
    output_tokens: int = 0


class Provider:
    """Interface: run a tool-use conversation until the model calls a final tool."""

    name = "base"
    model = ""

    def run(self, system: str, user: str, tools: list[dict], call_tool, final_tools: set[str]) -> RunResult:
        raise NotImplementedError

    def read_image(self, system: str, prompt: str, image_b64: str, media_type: str, schema: dict) -> tuple[dict, RunResult]:
        """Look at one image or PDF and answer with JSON that matches `schema` (used by the bill reader)."""
        raise NotImplementedError


class AnthropicProvider(Provider):
    """Claude through the official `anthropic` SDK, manual tool loop."""

    name = "anthropic"

    def __init__(self, api_key: str, model: str):
        import anthropic  # imported here so the app runs even without the package

        self._anthropic = anthropic
        self.model = model
        self.client = anthropic.Anthropic(api_key=api_key, timeout=config.LLM_TIMEOUT_S, max_retries=1)

    def run(self, system, user, tools, call_tool, final_tools):
        api_tools = [{**t, "strict": True} for t in tools]
        messages = [{"role": "user", "content": user}]
        result = RunResult()
        for _ in range(config.LLM_MAX_TOOL_ROUNDS):
            try:
                r = self.client.beta.messages.create(
                    model=self.model,
                    max_tokens=8000,
                    system=system,
                    tools=api_tools,
                    messages=messages,
                    output_config={"effort": "low"},  # small decision, keep it cheap
                    # If the model declines, the API retries on a fallback model by itself.
                    betas=["server-side-fallback-2026-07-01"],
                    fallbacks="default",
                )
            except self._anthropic.APIError as e:
                raise ProviderError(f"{type(e).__name__}") from e
            result.input_tokens += r.usage.input_tokens or 0
            result.output_tokens += r.usage.output_tokens or 0

            if r.stop_reason == "refusal":
                raise ProviderError("refusal")
            messages.append({"role": "assistant", "content": r.content})
            if r.stop_reason == "pause_turn":
                continue
            calls = [b for b in r.content if b.type == "tool_use"]
            if not calls:
                result.text = "".join(b.text for b in r.content if b.type == "text")
                return result
            tool_results = []
            for b in calls:
                if b.name in final_tools:
                    result.final_tool, result.final_input = b.name, dict(b.input)
                    return result
                out = call_tool(b.name, dict(b.input))
                tool_results.append({"type": "tool_result", "tool_use_id": b.id,
                                     "content": json.dumps(out, ensure_ascii=False, default=str)})
            messages.append({"role": "user", "content": tool_results})
        raise ProviderError("too_many_rounds")

    def read_image(self, system, prompt, image_b64, media_type, schema):
        # A PDF is sent as a "document" block, a photo as an "image" block.
        block = "document" if media_type == "application/pdf" else "image"
        try:
            r = self.client.with_options(timeout=config.LLM_VISION_TIMEOUT_S).beta.messages.create(
                model=self.model,
                max_tokens=8000,
                system=system,
                messages=[{"role": "user", "content": [
                    {"type": block, "source": {"type": "base64", "media_type": media_type, "data": image_b64}},
                    {"type": "text", "text": prompt},
                ]}],
                # The answer must be JSON that matches the schema (structured outputs).
                output_config={"effort": "low", "format": {"type": "json_schema", "schema": schema}},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except self._anthropic.BadRequestError as e:
            raise BadFileError("bad_file") from e   # Claude is fine, this file is not
        except self._anthropic.APIError as e:
            raise ProviderError(f"{type(e).__name__}") from e
        result = RunResult(input_tokens=r.usage.input_tokens or 0, output_tokens=r.usage.output_tokens or 0)
        if r.stop_reason in ("refusal", "max_tokens"):
            raise ProviderError(r.stop_reason)
        text = "".join(b.text for b in r.content if b.type == "text")
        try:
            data = json.loads(text)
        except json.JSONDecodeError as e:
            raise ProviderError("bad_json") from e
        return data, result


# ---------------- availability and spending cap ----------------

_provider: Provider | None = None
_down_until = 0.0          # after a failure, do not wait for the LLM again for a while
DOWN_BACKOFF_S = 300
_call_times: list[float] = []   # when we called the model in the last hour (hourly brake)
_key_check: dict | None = None  # last result of check_key(), cached
KEY_CHECK_CACHE_S = 600


def set_provider(p: Provider | None) -> None:
    """Used by tests (fake provider) and by get_provider()."""
    global _provider, _down_until, _key_check
    _provider, _down_until, _key_check = p, 0.0, None
    _call_times.clear()


def get_provider() -> Provider | None:
    global _provider
    if _provider is None and config.LLM_PROVIDER == "anthropic" and config.LLM_API_KEY:
        try:
            _provider = AnthropicProvider(config.LLM_API_KEY, config.LLM_MODEL)
        except ImportError:
            return None
    return _provider


def _month_key() -> str:
    return "llm_spend:" + time.strftime("%Y-%m")


def spent_usd(conn) -> float:
    return float(db.get_state(conn, _month_key(), 0.0))


def _calls_last_hour(now: float | None = None) -> int:
    now = time.time() if now is None else now
    while _call_times and now - _call_times[0] > 3600:
        _call_times.pop(0)
    return len(_call_times)


def add_spend(conn, result: RunResult) -> float:
    _call_times.append(time.time())
    cost = (result.input_tokens * config.LLM_PRICE_IN_PER_MTOK
            + result.output_tokens * config.LLM_PRICE_OUT_PER_MTOK) / 1_000_000
    db.set_state(conn, _month_key(), round(spent_usd(conn) + cost, 6))
    return cost


def mark_down() -> None:
    global _down_until
    _down_until = time.time() + DOWN_BACKOFF_S


def status(conn) -> dict:
    """Which brain is in charge right now, and why (shown in the UI)."""
    spent, budget = spent_usd(conn), config.LLM_MONTHLY_BUDGET_USD
    base = {"spent_usd": round(spent, 4), "budget_usd": budget}
    p = get_provider()
    if p is None:
        return {**base, "mode": "rules", "reason_ar": "دون نموذج ذكاء اصطناعي (لا يوجد مفتاح). نعمل بالقواعد."}
    if not connectivity.is_online():
        return {**base, "mode": "rules", "model": p.model, "offline": True,
                "reason_ar": "لا يوجد إنترنت. يعمل الوكيل محليًا بالقواعد، والموافقة والإطفاء مستمران."}
    if spent >= budget:
        return {**base, "mode": "rules", "model": p.model, "reason_ar": "نفدت ميزانية الشهر، فعدنا إلى القواعد."}
    if _calls_last_hour() >= config.LLM_MAX_CALLS_PER_HOUR:
        return {**base, "mode": "rules", "model": p.model,
                "reason_ar": "وصلنا حدّ الاستدعاءات في الساعة (حماية للمفتاح). نعمل بالقواعد مؤقتًا."}
    if time.time() < _down_until:
        return {**base, "mode": "rules", "model": p.model, "reason_ar": "لم يردّ النموذج (مشكلة اتصال أو خطأ). نعمل بالقواعد مؤقتًا."}
    return {**base, "mode": "llm", "model": p.model, "reason_ar": "النموذج يخطّط ويشرح، والقواعد والموافقة في الكود."}


def available(conn) -> bool:
    return status(conn)["mode"] == "llm"


def check_key() -> dict:
    """Is the key set, and does Anthropic accept it? Never returns the key itself.

    Uses the free Models API (no tokens are spent). The answer is cached for
    10 minutes so nobody can hammer Anthropic through this check.
    """
    global _key_check
    if not config.LLM_API_KEY or config.LLM_PROVIDER != "anthropic":
        return {"key_set": False, "ok": False,
                "reason_ar": "لا يوجد مفتاح على السيرفر. أضف ANTHROPIC_API_KEY في Render > Environment."}
    if _key_check and time.time() - _key_check["checked_ts"] < KEY_CHECK_CACHE_S:
        return _key_check
    p = get_provider()
    if not isinstance(p, AnthropicProvider):
        return {"key_set": True, "ok": False, "reason_ar": "مكتبة anthropic غير مثبّتة على السيرفر."}
    a = p._anthropic
    try:
        p.client.with_options(timeout=10).models.retrieve(p.model)
        out = {"ok": True, "reason_ar": f"المفتاح شغّال، والنموذج {p.model} متاح."}
    except a.AuthenticationError:
        out = {"ok": False, "reason_ar": "Anthropic رفضت المفتاح. انسخه من جديد من الـ Console وتأكد ما في مسافات."}
    except a.PermissionDeniedError:
        out = {"ok": False, "reason_ar": "المفتاح صحيح بس ما عنده صلاحية. تأكد إنه في رصيد بالحساب."}
    except a.NotFoundError:
        out = {"ok": False, "reason_ar": f"المفتاح صحيح بس النموذج {p.model} مش متاح لحسابك. غيّر LLM_MODEL."}
    except a.APIConnectionError:
        out = {"ok": False, "reason_ar": "السيرفر ما قدر يوصل لـ Anthropic (مشكلة نت). جرّب بعد شوي."}
    except a.APIError as e:
        out = {"ok": False, "reason_ar": f"خطأ من Anthropic ({type(e).__name__}). جرّب بعد شوي."}
    _key_check = {"key_set": True, "model": p.model, "checked_ts": time.time(), **out}
    return _key_check


# ---------------- tools the model can call ----------------
# Handlers only read a snapshot taken by the agent loop (plus the weather),
# so nothing here can change a device.

SNAPSHOT_TOOLS = [
    {"name": "read_sensors",
     "description": "Latest meter power and every room's temperature, light, occupancy and window state, plus devices that are on.",
     "input_schema": {"type": "object", "properties": {}, "required": [], "additionalProperties": False}},
    {"name": "get_weather",
     "description": "Outdoor temperature and solar radiation now (Open-Meteo). available=false when offline.",
     "input_schema": {"type": "object", "properties": {}, "required": [], "additionalProperties": False}},
    {"name": "forecast_load",
     "description": "Expected average watts for this hour and the next 5, with kWh, JOD and measured forecast accuracy.",
     "input_schema": {"type": "object", "properties": {}, "required": [], "additionalProperties": False}},
    {"name": "get_tariff",
     "description": "Tariff type, this month's kWh, and the price of the next kWh in JOD.",
     "input_schema": {"type": "object", "properties": {}, "required": [], "additionalProperties": False}},
]


def _snapshot_handler(snapshot: dict):
    def call(name: str, _input: dict) -> dict:
        if name == "get_weather":
            return weather.get_weather()
        if name in snapshot:
            return snapshot[name]
        return {"error": f"unknown tool {name}"}
    return call


# ---------------- job 1: split the goal into a plan ----------------

PLAN_SYSTEM = (
    "You are WattWise, an energy-saving agent for a small home or lab in Jordan. "
    "The owner gives you a goal. Split it into 3 to 6 short, concrete steps you will follow, "
    "in simple, friendly Modern Standard Arabic (not dialect), one sentence each. You can read sensors, weather and the tariff first. "
    "Rules you cannot change: you never switch a device without the owner's approval, "
    "you never touch critical loads (fridge, fire alarm, medical, emergency light), and comfort limits "
    "are enforced in code. Do not promise savings numbers; savings are only counted after the meter confirms them. "
    "Finish by calling submit_plan."
)

PLAN_FINAL = {
    "name": "submit_plan",
    "description": "Submit the plan: 3 to 6 Arabic steps and a one-sentence Arabic summary.",
    "input_schema": {
        "type": "object",
        "properties": {
            "steps_ar": {"type": "array", "items": {"type": "string"}},
            "summary_ar": {"type": "string"},
        },
        "required": ["steps_ar", "summary_ar"],
        "additionalProperties": False,
    },
}


def plan_goal(provider: Provider, goal_text: str, bill_target_jd, snapshot: dict) -> tuple[dict | None, RunResult]:
    user = json.dumps({"goal": goal_text, "bill_target_jd": bill_target_jd}, ensure_ascii=False)
    r = provider.run(PLAN_SYSTEM, user, SNAPSHOT_TOOLS + [PLAN_FINAL], _snapshot_handler(snapshot), {"submit_plan"})
    if r.final_tool != "submit_plan":
        return None, r
    steps = [str(s).strip() for s in r.final_input.get("steps_ar", []) if str(s).strip()][:6]
    if len(steps) < 2:
        return None, r
    return {"steps": steps, "summary": str(r.final_input.get("summary_ar", "")).strip()}, r


# ---------------- job 2: choose and explain one action ----------------

DECIDE_SYSTEM = (
    "You are WattWise, an energy-saving agent. The detect_waste tool lists devices running in empty rooms; "
    "each one already passed the safety checks. Look at the data you need, then either call propose_action "
    "for the ONE candidate that is most worth switching off now, or call no_action if switching is not a good idea "
    "(for example it would hurt comfort, or the room is too hot or too cold to switch off its fan or air conditioner). "
    "The owner chose how long a room must be empty before you act (owner_empty_delay_minutes); every candidate has "
    "already been empty at least that long, so a short absence is NEVER a reason for no_action: respect the owner's choice. "
    "Write in simple, friendly Modern Standard Arabic (not dialect), short, "
    "with the real numbers from the tools (watts, JOD per hour). Never invent numbers. "
    "The owner must approve; you only suggest."
)


def decide_tools(candidate_ids: list[str]) -> list[dict]:
    return SNAPSHOT_TOOLS + [
        {"name": "detect_waste",
         "description": "Devices that are on in rooms that have been empty for a while, with watts and saving per hour.",
         "input_schema": {"type": "object", "properties": {}, "required": [], "additionalProperties": False}},
        {"name": "propose_action",
         "description": "Ask the owner to approve switching OFF one candidate device.",
         "input_schema": {
             "type": "object",
             "properties": {
                 "device_id": {"type": "string", "enum": candidate_ids},
                 "title_ar": {"type": "string", "description": "Short question, e.g. إطفاء مكيّف غرفة النوم؟"},
                 "reason_ar": {"type": "string", "description": "Why, with numbers, 1-2 sentences."},
                 "alternative_ar": {"type": "string", "description": "What happens if the owner says no."},
             },
             "required": ["device_id", "title_ar", "reason_ar", "alternative_ar"],
             "additionalProperties": False,
         }},
        {"name": "no_action",
         "description": "Decide not to propose anything now.",
         "input_schema": {"type": "object", "properties": {"reason_ar": {"type": "string"}},
                          "required": ["reason_ar"], "additionalProperties": False}},
    ]


def decide(provider: Provider, goal_text: str, snapshot: dict) -> tuple[dict | None, RunResult]:
    ids = [c["device_id"] for c in snapshot["detect_waste"]]
    user = json.dumps({"goal": goal_text}, ensure_ascii=False)
    r = provider.run(DECIDE_SYSTEM, user, decide_tools(ids), _snapshot_handler(snapshot), {"propose_action", "no_action"})
    if r.final_tool == "no_action":
        return {"action": "none", "reason": str(r.final_input.get("reason_ar", "")).strip()}, r
    if r.final_tool == "propose_action" and r.final_input.get("device_id") in ids:
        i = r.final_input
        return {"action": "propose", "device_id": i["device_id"],
                "title": str(i.get("title_ar", "")).strip()[:120],
                "reason": str(i.get("reason_ar", "")).strip()[:600],
                "alternative": str(i.get("alternative_ar", "")).strip()[:300]}, r
    return None, r


# ---------------- job 3: read the owner's reply in "teach mode" ----------------

READ_SYSTEM = (
    "You help WattWise, an energy agent, understand the owner's short reply in Arabic (Modern Standard or Jordanian dialect). "
    "The meter found some electrical devices (numbered candidates with watts and a guess). "
    "The owner may confirm the guesses (intent yes), refuse (no), give names to some numbers (labels), "
    "or ask to ignore some (ignore, with ignore=true on those items). For one unknown device, the reply "
    "is usually its name and maybe its room; put the name in item n=1 and the room id in room_id. "
    "Use only the numbers and room ids given. Keep names short, in the owner's words. Never invent devices. "
    "Call submit_reading once."
)


def read_tools(room_ids: list[str]) -> list[dict]:
    return [{
        "name": "submit_reading",
        "description": "What the owner's reply means.",
        "input_schema": {
            "type": "object",
            "properties": {
                "intent": {"type": "string", "enum": ["yes", "no", "labels", "ignore", "unclear"]},
                "items": {"type": "array", "items": {
                    "type": "object",
                    "properties": {"n": {"type": "integer"}, "name": {"type": "string"},
                                   "ignore": {"type": "boolean"}},
                    "required": ["n", "name", "ignore"], "additionalProperties": False}},
                "room_id": {"type": "string", "enum": room_ids + [""]},
            },
            "required": ["intent", "items", "room_id"],
            "additionalProperties": False,
        },
    }]


def read_reply(provider: Provider, question: str, candidates: list[dict], rooms: list[dict],
               reply: str) -> tuple[dict | None, RunResult]:
    """Returns {"intent", "items", "room_id"} or None when the answer is unusable (rules take over)."""
    user = json.dumps({"question_type": question, "candidates": candidates, "rooms": rooms, "reply": reply},
                      ensure_ascii=False)
    r = provider.run(READ_SYSTEM, user, read_tools([x["id"] for x in rooms]), lambda *_: {}, {"submit_reading"})
    if r.final_tool != "submit_reading" or r.final_input.get("intent") == "unclear":
        return None, r
    i = r.final_input
    items = [it for it in i.get("items", []) if isinstance(it, dict)]
    return {"intent": i.get("intent"), "items": items, "room_id": i.get("room_id") or ""}, r


# ---------------- identifying a device from its power fingerprint (NILM) ----------------
# The meter saw a step (watts + power factor) that matches no saved fingerprint.
# The model looks at the step and its context through read-only tools and names
# the most likely appliance in Arabic. It only names; saving a fingerprint still
# needs the owner's "yes", and nothing here switches a device.

IDENTIFY_SYSTEM = (
    "You are the device-recognition part of WattWise, an energy agent for a home in Jordan. "
    "One power meter measures the whole circuit. When an appliance switches on or off, the meter jumps by "
    "that appliance's power: this step (watts and power factor PF) is its fingerprint. "
    "PF near 1.0 means a resistive load (kettle, heater, iron, incandescent lamp); a motor or compressor "
    "(fan, fridge, washer, pump, AC) is about 0.6-0.9; small electronics with cheap power supplies "
    "(phone or laptop chargers, routers, LED lamps) are about 0.3-0.75. A PF marked weak or missing is unreliable. "
    "Use the tools to read the room, the time and the devices already known, then decide what appliance "
    "this most likely is (for example a phone on its charger, a laptop, a washing machine, a fridge, a kettle). "
    "Give a short Arabic name, a kind, an honest confidence from 0 to 1, a second-best option, and a one-sentence "
    "reason in simple Arabic that mentions the numbers. Do not claim certainty you do not have. "
    "Call submit_identification once."
)

IDENTIFY_KINDS = ["light", "fan", "ac", "heater", "tv", "pc", "router", "fridge", "washer", "pump", "ev", "charger", "other"]


def identify_tools() -> list[dict]:
    empty = {"type": "object", "properties": {}, "required": [], "additionalProperties": False}
    return [
        {"name": "read_room", "description": "The room where the step was seen: name, occupancy, temperature, light, local time.",
         "input_schema": empty},
        {"name": "list_known_devices",
         "description": "Devices WattWise already knows on this site (relay devices and saved fingerprints) with their watts and PF.",
         "input_schema": empty},
        {"name": "typical_appliances",
         "description": "Typical watts and PF ranges of common appliances (rough nameplate values, a hint only).",
         "input_schema": empty},
        {"name": "submit_identification", "description": "The most likely appliance for this step.",
         "input_schema": {
             "type": "object",
             "properties": {
                 "label": {"type": "string", "description": "Short Arabic name, e.g. شاحن هاتف"},
                 "kind": {"type": "string", "enum": IDENTIFY_KINDS},
                 "confidence": {"type": "number"},
                 "second_label": {"type": "string", "description": "Second-best Arabic name, or empty"},
                 "reason_ar": {"type": "string", "description": "One simple Arabic sentence with the numbers"},
             },
             "required": ["label", "kind", "confidence", "second_label", "reason_ar"],
             "additionalProperties": False}},
    ]


def identify_device(provider: Provider, step: dict, context: dict) -> tuple[dict | None, RunResult]:
    """Returns {"label", "kind", "confidence", "second_label", "reason_ar"} or None (rules take over)."""
    user = json.dumps({"step": step}, ensure_ascii=False)
    r = provider.run(IDENTIFY_SYSTEM, user, identify_tools(), lambda name, _i: context.get(name, {}),
                     {"submit_identification"})
    if r.final_tool != "submit_identification":
        return None, r
    i = r.final_input
    label = str(i.get("label") or "").strip()[:40]
    if not label:
        return None, r
    try:
        conf = max(0.0, min(1.0, float(i.get("confidence", 0))))
    except (TypeError, ValueError):
        conf = 0.0
    return {"label": label, "kind": i.get("kind") if i.get("kind") in IDENTIFY_KINDS else "other",
            "confidence": round(conf, 2), "second_label": str(i.get("second_label") or "").strip()[:40],
            "reason_ar": str(i.get("reason_ar") or "").strip()[:300]}, r


# ---------------- job 5: the assistant chat (the app's first page) ----------------
# Claude answers every message of the owner, as an agent with tools:
#   - read tools: the home now, the bill, savings, schedules, alerts, weather, forecast;
#   - propose_actions: switch / timer / schedule devices. This only PREPARES a plan:
#     every item is checked by the Policy Guard, shown with "لا / نعم، نفّذ", and runs
#     only after the owner presses "نعم" (checked again then). The model can never run it;
#   - set_goal: the owner's energy goal (changes no device);
#   - show_report: adds the report links to the answer.
# Handlers live in backend/chat.py (they need the database).

CHAT_SYSTEM = (
    "You are WattWise, an energy agent for one home, office building or lab in Jordan, chatting with its owner in a "
    "phone app and a website. Write in warm, simple Jordanian Arabic, short (1 to 5 sentences), plain text with no "
    "markdown, no bullet symbols and no emojis. "
    "Always read real numbers with the tools before you talk about consumption, devices, the bill or savings; never "
    "invent or estimate numbers that no tool gave you. Savings count only when the meter measured them (read_savings). "
    "To switch a device on or off, set a timer or a daily schedule, call propose_actions. That only prepares a plan: "
    "the owner sees it with buttons and nothing happens until they press yes, so never say it is done; say you prepared "
    "it and they should confirm. If the Policy Guard refuses an item, explain the reason it gave. Critical loads "
    "(fridge, fire alarm, medical devices, emergency light) are never switched. If the owner asks to turn something off "
    "that is already off, say so instead of proposing it. "
    "If an approval request from the agent is waiting, tell the owner to answer it with the buttons on its card. "
    "You may call set_goal when the owner states an energy or bill goal, and cancel_goal when they ask to cancel or stop "
    "the goal. Use show_report when they ask for a report. "
    "The owner can attach a photo or a PDF of the electricity bill with the + button. A message with bill_from_file holds "
    "the numbers already read from that bill and the code's checks: use them when the owner asks about that bill, and keep "
    "them apart from read_bill, which is what the meter measures this month. You never see the file itself. "
    "The conversation may refer to earlier messages (for example: turn it off) - use the history to know which device. "
    "Only help with this building's electricity, devices, comfort and bill; for anything else say kindly that you only "
    "help with energy here. Say when data is simulated (data_source=simulator) if it matters. "
    "Finish every turn by calling reply once, with up to 3 short follow-up suggestions written as the owner would type them."
)


def chat_tools(device_ids: list[str]) -> list[dict]:
    empty = {"type": "object", "properties": {}, "required": [], "additionalProperties": False}
    item = {
        "type": "object",
        "properties": {
            "device_id": {"type": "string", "enum": device_ids or [""]},
            "action": {"type": "string", "enum": ["on", "off", "timer", "run_for", "schedule"],
                       "description": "on/off now; timer = switch after N minutes (turn_on says which way); "
                                      "run_for = on now and off after N minutes; schedule = every day on_time..off_time"},
            "minutes": {"type": ["integer", "null"], "description": "for timer and run_for, 1 to 720"},
            "turn_on": {"type": ["boolean", "null"], "description": "for timer: true = switch on, false = switch off"},
            "on_time": {"type": ["string", "null"], "description": "for schedule, HH:MM 24h, or null"},
            "off_time": {"type": ["string", "null"], "description": "for schedule, HH:MM 24h, or null"},
        },
        "required": ["device_id", "action", "minutes", "turn_on", "on_time", "off_time"],
        "additionalProperties": False,
    }
    return [
        {"name": "read_home", "description": "Now: meter power, data source, every room (occupied, temperature, window) and "
                                             "every device (id, name, room, on/off, watts, protected, allowed, in an empty room).",
         "input_schema": empty},
        {"name": "read_bill", "description": "This month: bill so far and projected (JOD), kWh, tariff tier and price, "
                                             "where the money goes by category, the goal, and the measured causes.",
         "input_schema": empty},
        {"name": "read_savings", "description": "Measured savings (JOD, kWh, CO2) in total and today, from verified actions only.",
         "input_schema": empty},
        {"name": "read_schedules", "description": "Daily schedules and running timers.", "input_schema": empty},
        {"name": "read_alerts", "description": "Open warnings, the approval request waiting for the owner (if any) and the last answered one.",
         "input_schema": empty},
        {"name": "get_weather", "description": "Outdoor temperature and solar radiation now (Open-Meteo). available=false when offline.",
         "input_schema": empty},
        {"name": "forecast_load", "description": "Expected watts for this hour and the next 5, with kWh and JOD.",
         "input_schema": empty},
        {"name": "propose_actions",
         "description": "Prepare a plan of device actions for the owner to confirm with a yes button. Runs NOTHING by itself. "
                        "Returns each item with ok=false and the reason when the Policy Guard refuses it.",
         "input_schema": {"type": "object", "properties": {"items": {"type": "array", "items": item}},
                          "required": ["items"], "additionalProperties": False}},
        {"name": "set_goal", "description": "Save the owner's energy goal for this month (changes no device).",
         "input_schema": {"type": "object",
                          "properties": {"text_ar": {"type": "string", "description": "The goal in the owner's own words. "
                                                     "Keep every exception they said (e.g. لا تطفي مكيف غرفة النوم)."},
                                         "bill_target_jd": {"type": ["number", "null"]}},
                          "required": ["text_ar", "bill_target_jd"], "additionalProperties": False}},
        {"name": "cancel_goal", "description": "Cancel the current goal when the owner asks: the agent stops working on it and "
                                               "a request still waiting on the phone is cancelled. Changes no device.",
         "input_schema": empty},
        {"name": "show_report", "description": "Attach links to the savings report to your answer.", "input_schema": empty},
        {"name": "reply", "description": "Your answer to the owner, and up to 3 short follow-up suggestions.",
         "input_schema": {"type": "object",
                          "properties": {"text_ar": {"type": "string"},
                                         "suggestions_ar": {"type": "array", "items": {"type": "string"}}},
                          "required": ["text_ar", "suggestions_ar"], "additionalProperties": False}},
    ]


def chat_agent(provider: Provider, context: dict, device_ids: list[str], call_tool) -> tuple[dict | None, RunResult]:
    """One turn of the chat. context: the conversation so far and the time. Returns {"text", "suggestions"}."""
    user = json.dumps(context, ensure_ascii=False)
    r = provider.run(CHAT_SYSTEM, user, chat_tools(device_ids), call_tool, {"reply"})
    if r.final_tool == "reply":
        text = str(r.final_input.get("text_ar", "")).strip()
        sugg = [str(x).strip()[:60] for x in r.final_input.get("suggestions_ar", []) if str(x).strip()][:3]
    else:
        text, sugg = (r.text or "").strip(), []
    if not text:
        return None, r
    return {"text": text[:1200], "suggestions": sugg}, r
