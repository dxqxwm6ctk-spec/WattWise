"""The list of device types a user can add (the "add a device" picker).

Each type has an Arabic name, a typical power and a typical power factor. These are
FIRST GUESSES only (common nameplate values, not measurements). A device added from
this list shows its signature as "تقديرية" (estimated) until a meter or a smart plug
measures the real value. We never report savings from these guesses: savings come
only from meter-verified actions (backend/agent.py).

Kinds in config.FORBIDDEN_KINDS (fridge, medical, ...) can be added so they show in
the house, but they are always Tier 2: nobody can switch them, ever.
"""

# kind, Arabic name, typical watts, typical power factor
KINDS = [
    {"kind": "pump", "name": "موتور المي (تعبئة الخزانات)", "short": "موتور المي", "w": 750, "pf": 0.80},
    {"kind": "heater", "name": "سخّان مي", "w": 2000, "pf": 1.0},
    {"kind": "ac", "name": "مكيّف", "w": 1100, "pf": 0.85},
    {"kind": "fan", "name": "مروحة", "w": 45, "pf": 0.80},
    {"kind": "light", "name": "إنارة", "w": 30, "pf": 0.95},
    {"kind": "tv", "name": "تلفزيون", "w": 110, "pf": 0.90},
    {"kind": "washer", "name": "غسالة ملابس", "w": 600, "pf": 0.70},
    {"kind": "dishwasher", "name": "جلاية صحون", "w": 1200, "pf": 0.95},
    {"kind": "microwave", "name": "ميكروويف", "w": 1000, "pf": 0.92},
    {"kind": "kettle", "name": "غلاية مي", "w": 2000, "pf": 1.0},
    {"kind": "iron", "name": "مكواة", "w": 1200, "pf": 1.0},
    {"kind": "oven", "name": "فرن كهربا", "w": 2000, "pf": 1.0},
    {"kind": "space_heater", "name": "دفاية / صوبة كهربا", "short": "دفاية كهربا", "w": 1500, "pf": 1.0},
    {"kind": "water_cooler", "name": "كولر مي", "w": 100, "pf": 0.80},
    {"kind": "pc", "name": "كمبيوتر", "w": 180, "pf": 0.95},
    {"kind": "router", "name": "راوتر", "w": 12, "pf": 0.55},
    {"kind": "fridge", "name": "ثلاجة", "w": 150, "pf": 0.80},
    {"kind": "other", "name": "جهاز آخر", "w": 75, "pf": 0.90},
]

BY_KIND = {k["kind"]: k for k in KINDS}
TYPICAL_W = {k["kind"]: k["w"] for k in KINDS}
TYPICAL_PF = {k["kind"]: k["pf"] for k in KINDS}
# Short name, used as the device's name when the user does not type one.
for _k in KINDS:
    _k.setdefault("short", _k["name"])
NAME_AR = {k["kind"]: k["short"] for k in KINDS}

# A user-typed power is accepted in this range (W). Anything bigger needs an electrician anyway.
MIN_W, MAX_W = 1, 10_000
