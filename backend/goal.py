"""Understanding a goal written in plain Arabic, without any LLM (works offline).

The rule-based agent reads the goal and builds a plan that depends on what the
human actually asked for:

  "نزّل استهلاك غرفة النوم 15% هالأسبوع بدون ما نحس بالحر"
      -> target: 15 % less energy, measured with the M&V baseline
      -> focus:  the bedroom first
      -> limit:  comfort (temperature) is checked before every action
      -> period: this week

  "بدي الفاتورة ما تتعدى 25 دينار"
      -> target: bill under 25 JD (tariff tiers)

  "وفّر 15% بس لا تطفي مكيف غرفة النوم"
      -> protected: the bedroom AC is never proposed (backend/keep_on.py)

The plan's focus is used by the agent loop: waste in the rooms or device kinds
the human named is handled first. Nothing here switches anything; every action
still goes through the Policy Guard and the human's approval.
"""

import re

from backend import config, db, keep_on

# Words -> device kind. Kept small on purpose (same idea as the command parser).
KIND_WORDS = {
    "ac": r"مكيف|تكييف|تبريد|air ?con|\bac\b",
    "fan": r"مروح|\bfans?\b",
    "light": r"اناره|لمبه|لمبات|لمض|\bضو|\blights?\b|\blamps?\b",
    "heater": r"سخان|حمام ميه|ميه سخنه|heater",
    "tv": r"تلفزيون|شاشه|\btv\b",
    "pc": r"كمبيوتر|لابتوب|computer|laptop|\bpc\b",
    "washer": r"غسال|washing|washer",
}
KIND_NAMES = {"ac": "المكيّفات", "fan": "المراوح", "light": "الإنارة", "heater": "السخّان",
              "tv": "التلفزيون", "pc": "الكمبيوترات", "washer": "الغسالة"}

PERIODS = [
    (r"الليل|بالليل|ليلا|night", "ليلًا"),
    (r"اليوم|هاليوم|today", "اليوم"),
    (r"الاسبوع|هالاسبوع|اسبوع|week", "هذا الأسبوع"),
    (r"الشهر|هالشهر|شهر|month", "هذا الشهر"),
]

# Inputs that are not really a saving goal. The agent still accepts them (it watches the
# whole place and saves without a number), but it says clearly how it understood them.
QUESTION_RX = r"[؟?]|^(شو|ليش|كيف|قديش|متى|وين|هل|what|why|how|when|where)\b"
COMMAND_RX = r"^(اطف|طف|سكر|وقف|اغلق|بطل|شغل|افتح|اشعل|ولع|خلي|turn|switch)"
FORBIDDEN_RX = r"ثلاج|براد|فريزر|انذار|حريق|طبي|اسعاف|طوارئ|fridge|freezer|alarm|medical|emergency"

def _norm(text: str) -> str:
    from backend.assistant import norm   # same Arabic normalisation as the command parser
    return norm(text).lower().strip()


def read_percent(text: str) -> float | None:
    """'نزّل 15%' or '١٥ بالمية' -> 15. Only 1..90 makes sense as a reduction target."""
    from backend.assistant import read_goal_percent   # one rule for the whole app
    return read_goal_percent(text)


def notes_for(text: str, percent: float | None) -> list[str]:
    """Short honest notes when the input is odd: a question, a direct order, a forbidden device,
    or a percentage that makes no sense. Nothing here blocks the goal; the Policy Guard still decides."""
    t = _norm(text)
    notes = []
    if percent is None and re.search(r"\d" + r"\s*(?:%|٪|بالميه|في الميه|بالمئه|بالمائه)", t):
        notes.append("النسبة التي كتبتها غير منطقية كهدف (المقبول من 1٪ إلى 90٪)، لذلك تجاهلتها.")
    if re.search(QUESTION_RX, t):
        notes.append("كلامك يبدو سؤالًا وليس هدفًا. سأراقب المكان وأوفّر بشكل عام؛ ولتحليل الفاتورة استخدم «ليش الفاتورة هيك؟».")
    elif re.search(COMMAND_RX, t):
        notes.append("هذا يبدو أمرًا مباشرًا. اعتبرته هدف توفير، وأي إطفاء سيحتاج موافقتك؛ وللأوامر الفورية استخدم خانة الأوامر.")
    if re.search(FORBIDDEN_RX, t):
        notes.append("الثلاجة وأجهزة الأمان والطوارئ ممنوعة برمجيًا (فئة T2)، لن أقترح إطفاءها أبدًا.")
    return notes


def tokens(name: str) -> list[str]:
    words = [w[2:] if w.startswith("ال") else w for w in _norm(name).split()]
    return [w for w in words if w not in ("غرفه", "مكتب") and len(w) >= 2] or words


def has(text: str, tok: str) -> bool:
    """Word piece inside the text; a number must stand alone ("مكتب 1" is not "15%")."""
    if tok.isdigit():
        return re.search(rf"(?<!\d){tok}(?!\d|\s*%|\s*٪)", text) is not None
    return tok in text


def rooms_in(conn, site: str, t: str) -> list[dict]:
    """Rooms named in a normalised text: by their Arabic name, or in English by their id ("bedroom", "office 1")."""
    found = []
    for r in db.rooms(conn, site):
        toks = tokens(r["name"])
        # "مكتب ١" needs the number too, otherwise every office matches.
        by_name = toks and all(has(t, tok) for tok in toks)
        by_id = re.search(rf"(?<!\w){re.sub(r'(?=[0-9]+$)', ' ?', r['id'].lower())}(?!\w)", t)
        if by_name or by_id:
            found.append({"id": r["id"], "name": r["name"]})
    return found


def understand(conn, site: str, text: str, bill_target_jd: float | None) -> dict:
    """Pull the parts of the goal out of the text. Returns plain data, no side effects."""
    t = _norm(text)
    # Exceptions first: "لا تطفي مكيف غرفة النوم" must not make the bedroom AC the focus.
    exc = keep_on.find(conn, site, t)
    rest = exc["rest"]
    keep = keep_on.names(conn, site, exc["rules"])
    notes = notes_for(text, read_percent(text))
    if keep:
        shown = "، ".join(keep[:4]) + (f" و{len(keep) - 4} غيرها" if len(keep) > 4 else "")
        notes.insert(0, f"استثنيت حسب طلبك: {shown}. لن أقترح إطفاء ذلك ما دام هذا الهدف فعّالًا.")
    elif exc["rules"] or exc["unclear"]:
        notes.insert(0, "ذكرت استثناءً ولم أعرف أي جهاز تقصد. اكتب اسم الجهاز أو الغرفة كما يظهر في صفحة الأجهزة.")
    rooms = rooms_in(conn, site, rest)
    kinds = [k for k, rx in KIND_WORDS.items() if re.search(rx, rest)]
    period = next((label for rx, label in PERIODS if re.search(rx, t)), None)
    return {
        "percent": read_percent(text),
        "bill_jd": bill_target_jd,
        "rooms": rooms,
        "kinds": kinds,
        "period": period,
        "comfort": bool(re.search(r"راحه|حر|برد|نشوب|نحس|مرتاح|دافي|حراره", t)),
        "report": bool(re.search(r"تقرير|ملخص|خبرني|اعطيني", t)),
        "peak": bool(re.search(r"ذروه|غالي|الشريحه|شريحه|سخان|peak", rest)),
        "protect": exc["rules"],
        "protected_names": keep,
        "notes": notes,
    }


def plan_steps(intent: dict) -> list[str]:
    """The plan in plain Arabic. Different goals give different plans."""
    steps = ["أقرأ العدّاد والحسّاسات في كل غرفة كل ثانية."]

    # What to look at first.
    focus = [r["name"] for r in intent["rooms"]] + [KIND_NAMES.get(k, k) for k in intent["kinds"]]
    if focus:
        steps.append(f"أبدأ بـ: {' و'.join(focus)} (المذكورة في الهدف)، ثم بقية المكان.")
    steps.append("أبحث عن أجهزة تعمل في غرف فارغة، وعن أي حمل غريب لا يطابق أي بصمة.")

    if intent.get("protected_names"):
        steps.append(f"لا أقترح إطفاء ما استثنيته: {'، '.join(intent['protected_names'][:4])}"
                     f"{' وغيرها' if len(intent['protected_names']) > 4 else ''}.")

    # Comfort limits are always enforced by the Policy Guard; say it louder if the goal mentions comfort.
    lo, hi = config.COMFORT_MIN_TEMP_C, config.COMFORT_MAX_TEMP_C
    if intent["comfort"]:
        steps.append(f"قبل أي اقتراح أتأكد أن حرارة الغرفة تبقى بين {lo:g} و{hi:g} درجة، لأنك طلبت الحفاظ على الراحة.")
    else:
        steps.append("أتأكد أن الإطفاء لا يتجاوز حدود الراحة ولا يمس جهازًا ممنوعًا.")

    if intent["peak"]:
        steps.append("أقترح جدولًا للسخّان بساعات أقصر حتى لا ننتقل إلى شريحة أغلى.")

    steps.append("أسألك قبل أي إطفاء، وإن لم تردّ فلن أفعل شيئًا.")
    steps.append("بعد التنفيذ أتحقق بالعدّاد من انخفاض الاستهلاك فعلًا.")

    # How success is measured.
    period = f" {intent['period']}" if intent["period"] else ""
    if intent["percent"]:
        steps.append(f"أقيس التوفير{period} مقابل خط الأساس (M&V) وأقارنه بهدف {intent['percent']:g}٪، "
                     "ولا أذكر رقمًا إلا إذا قِيس.")
    if intent["bill_jd"]:
        steps.append(f"أقارن الفاتورة المتوقعة بهدفك ({intent['bill_jd']:g} دينار) حسب شرائح التعرفة.")
    if not intent["percent"] and not intent["bill_jd"]:
        steps.append(f"أحسب التوفير المُقاس{period} بالدينار.")
    if intent["report"] or intent["period"]:
        steps.append("أُعدّ لك تقريرًا بالأرقام المُقاسة فقط.")
    return steps


def summary(intent: dict) -> str:
    parts = []
    if intent["percent"]:
        parts.append(f"خفض الاستهلاك {intent['percent']:g}٪")
    if intent["bill_jd"]:
        parts.append(f"الفاتورة تحت {intent['bill_jd']:g} دينار")
    if intent["rooms"] or intent["kinds"]:
        names = [r["name"] for r in intent["rooms"]] + [KIND_NAMES.get(k, k) for k in intent["kinds"]]
        parts.append("التركيز على " + " و".join(names))
    if intent["period"]:
        parts.append(intent["period"])
    if intent["comfort"]:
        parts.append("مع الحفاظ على الراحة")
    notes = intent.get("notes", [])
    if not parts:
        return " ".join(["لم أجد رقمًا أو غرفة محددة في كلامك، لذا سأراقب المكان كله وأوفّر دون هدف رقمي.", *notes])
    return " ".join(["فهمت: " + "، ".join(parts) + ".", *notes])


def focus_rank(plan: dict | None, device: dict) -> int:
    """0 for a device the goal named (room or kind), 1 otherwise. Used to order waste candidates."""
    if not plan:
        return 1
    focus = plan.get("focus") or {}
    if device["room"] in focus.get("rooms", []) or device["kind"] in focus.get("kinds", []):
        return 0
    return 1
