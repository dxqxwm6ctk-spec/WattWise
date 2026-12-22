"""Exceptions in the owner's words: what the agent must NOT switch off.

  "وفّر 15% بس لا تطفي مكيف غرفة النوم"   -> the bedroom AC is protected
  "طفّي كل إشي إلا غرفة النوم"            -> everything in the bedroom is protected
  "لا تطفي إلا الإنارة"                   -> everything except the lights is protected
  "خلّي مكيف الصالون شغّال"               -> the living room AC is protected

How it works, without any LLM:
  1. find a marker ("لا تطفي", "إلا", "ما عدا", "خلي ... شغال", "don't turn off", "except");
  2. read the rooms and device kinds after it, up to the end of that clause;
  3. save them as rules. The agent drops matching devices before it proposes anything.

When the words are ambiguous it protects MORE, not less. The owner can always switch by hand.
"""

import re

from backend import db

# Off verbs with a "you / it" prefix (تطفي، ينطفي، تسكّر...) or as a noun (إطفاء).
_OFF = (r"(?:(?:ت|ي|ن|ان|تن|ين)(?:طف|سكر|وقف|لمس|مس|قرب|فصل|غلق|دق|شيل)\w*"
        r"|اطفاء|ايقاف|لمس|فصل|(?:turn|switch|shut)(?:ing)?(?: it| them)? off|touch\w*|stop\w*)")
_NOT = (r"(?:[وف]?(?:لا|ما|مو|مش|بلاش|ممنوع|اوعك|اوعي|اوعا|اياك|بدناش|بديش)"
        r"|don'?t|do not|never|not|without|no)")
_NEGATED = re.compile(rf"(?<!\w)(?:{_NOT}(?P<gap>(?:\s+[^\s،,.;؛!?؟]+){{0,4}}?)\s+{_OFF}|[وف]?م?ت(?:طف|سكر|وقف|لمس|قرب)\w*ش)(?!\w)")
_EXCEPT = re.compile(r"(?<!\w)(?:و?(?:الا|ما عدا|ماعدا|عدا|باستثناء|بستثني|استثني)|except(?: for)?|apart from|but not)(?!\w)")
_KEEP = re.compile(r"(?<!\w)(?<!don't )(?<!dont )(?<!not )(?<!never )(?:و?(?:خلي|خلوا|خلو|اترك|اتركي|سيب)|keep|leave)(?!\w)")
_KEEP_END = re.compile(r"(?<!\w)(?:شغال\w*|مشغل\w*|يضل|تضل|يشتغل|تشتغل|بحاله\w*|علي حاله\w*|لحاله\w*|زي ما|on(?! \d)|running|alone)(?!\w)")

# "Don't forget to switch it off" and "why don't you switch it off?" are not exceptions.
_NOT_AN_EXCEPTION = re.compile(r"تنس|نسي|تتردد|forget|hesitate")
_WHY_BEFORE = re.compile(r"(?:ليش|ليه|لماذا|why)\s*$")
# "Nothing without asking me" and "only when the room is empty" describe what the agent already does.
_ALREADY_DONE = re.compile(r"(?:بدون|قبل|من غير|الا|لحد|without|before|unless|until).{0,14}(?:موافق|اوافق|تسال|اسال|اذن|تحكيلي|تخبر|ask|approv|permission)"
                           r"|(?:اذا|لما|وقت|طول ما|when|while|if|الا).{0,22}(?:موجود|فاضي|فارغ|في حدا|في ناس|فيها حدا|empty|occupied|home|someone)")

_PUNCT = re.compile(r"[،,.;؛!?؟\n]")
_BUT = re.compile(r"(?<!\w)(?:بس|لكن|ولكن|انما|but)(?!\w)")
_NEW_ORDER = re.compile(r"(?<!\w)(?:(?:و|and )?(?:وفر|نزل|خفف|قلل|اطف|طف|سكر|ركز|ابدا|بدي|بدنا|اريد|شغل|save|reduce|cut|turn off|switch off|focus)\w*)")
_HIM = re.compile(r"(?<!\w)(?:علي(?:ها|ه|هم)|في(?:ها|ه|هم)|عند(?:ها|ه|هم)|هناك|there|her|him)(?!\w)")
_EVERYTHING = re.compile(r"(?<!\w)(?:اي|كل|ولا)?\s*(?:اشي|شي|شيء|حاجه|جهاز|anything|everything|any device)(?!\w)")

# Kinds that only matter as exceptions (the agent never starts with them on its own).
_EXTRA_KINDS = {"ev": r"سياره|\bcar\b|\bev\b", "pump": r"مضخه|ماتور|\bpump\b",
                "fridge": r"ثلاج|براد|فريزر|fridge|freezer", "router": r"راوتر|واي فاي|router|wifi"}


def _clause_end(t: str, start: int, stops=(_BUT, _NEW_ORDER)) -> int:
    """Where the exception stops: 'but', a new order, or a comma that starts something new."""
    end = min([m.start() for rx in stops if (m := rx.search(t, start))] + [len(t)])
    for p in _PUNCT.finditer(t, start, end):
        nxt = _PUNCT.search(t, p.end())
        chunk = t[p.end():nxt.start() if nxt else len(t)]
        is_list = p.group() in "،," and not _NEW_ORDER.search(chunk) and len(chunk.split()) <= 4
        if not is_list:
            return p.start()
    return end


def _read(conn, site: str, text: str) -> list[dict]:
    """Rooms, kinds and devices named in a piece of text, one rule for each item of a list."""
    from backend import goal
    rules, prev = [], None
    for item in re.split(r"[،,]|\s+و(?=\S)|(?<!\w)(?:و|او|and|or)(?!\w)", text):
        rooms = [r["id"] for r in goal.rooms_in(conn, site, item)]
        kinds = [k for k, rx in {**goal.KIND_WORDS, **_EXTRA_KINDS}.items() if re.search(rx, item)]
        devices = [d["id"] for d in db.devices(conn, site)
                   if all(goal.has(item, tok) for tok in goal.tokens(re.sub(r"\(.*?\)", "", d["name"])))]
        if devices:            # an exact device name is more precise than its kind and room
            rule = {"devices": devices, "rooms": [], "kinds": []}
        elif rooms or kinds:
            if rooms and not kinds and prev and prev["kinds"] and prev["rooms"]:
                kinds = prev["kinds"]   # "مكيف غرفة النوم والصالون": the AC of both rooms
            rule = {"devices": [], "rooms": rooms, "kinds": kinds}
        else:
            continue
        prev = {"rooms": rooms, "kinds": kinds}
        rules.append(rule)
    return rules


def find(conn, site: str, text: str, keep_words: bool = True) -> dict:
    """Read the exceptions. `text` must already be normalised (assistant.norm, lower case).

    Returns {"rules": [...], "rest": text without the exceptions, "unclear": bool}.
    keep_words=False ignores "خلي المكيف شغال" (in the orders box that means: switch it on).
    """
    rules, unclear = [], False
    rest = list(t := text)
    pos = 0

    def blank(a: int, b: int) -> None:
        rest[a:b] = " " * (b - a)

    while True:
        found = [m for rx in ((_NEGATED, _EXCEPT, _KEEP) if keep_words else (_NEGATED, _EXCEPT))
                 if (m := rx.search(t, pos))]
        if not found:
            break
        m = min(found, key=lambda x: x.start())
        end = _clause_end(t, m.end())
        if m.re is _KEEP:
            stop = _KEEP_END.search(t, m.end(), end)
            if not stop:
                pos = m.end()
                continue
            scope, end = t[m.end():stop.start()], stop.end()
        else:
            scope = t[m.end():end]
            if m.re is _NEGATED:
                scope = f"{m.group('gap') or ''} {scope}"   # "ما بدي المكيف ينطفي": the device is in the middle
        pos = max(end, m.end())
        if _NOT_AN_EXCEPTION.search(scope) or _WHY_BEFORE.search(t[:m.start()]):
            pos = m.end()
            continue
        if _ALREADY_DONE.search(m.group() + scope):
            blank(m.start(), end)
            continue

        # "لا تطفي إلا الإنارة": the part after "إلا" may be switched off, the rest may not.
        allowed = []
        if m.re is _NEGATED and (e := _EXCEPT.search(scope)):
            allowed = _read(conn, site, scope[e.end():])
            scope = scope[:e.start()]
        new = _read(conn, site, scope)
        if not new and (allowed or _EVERYTHING.search(scope)):
            new = [{"all": True}]
        before_start = max([0] + [p.end() for rx in (_PUNCT, _BUT) for p in rx.finditer(t, 0, m.start())])
        before = t[before_start:m.start()]
        if m.re is _NEGATED and not allowed:
            if not new:                                       # "مكيف غرفة النوم لا تطفيه"
                new = _read(conn, site, before)
                if new:
                    blank(before_start, m.start())
            elif _HIM.search(scope):                          # "ستي بغرفة النوم ولا تطفي عليها المكيف"
                rooms = [r for x in _read(conn, site, before) for r in x["rooms"]]
                if rooms:
                    for x in new:
                        if not x.get("all") and not x["rooms"] and not x["devices"]:
                            x["rooms"] = rooms
                    blank(before_start, m.start())
        if not new:
            unclear = True
        for x in new:
            rules.append({**x, "allowed": allowed})
        blank(m.start(), end)
        if allowed:                                           # what may be switched off is still the focus
            e = _EXCEPT.search(t, m.end(), end)
            rest[e.end():end] = t[e.end():end]
    return {"rules": rules, "rest": "".join(rest), "unclear": unclear}


def _matches(rule: dict, device: dict) -> bool:
    if rule.get("all"):
        return True
    if rule["devices"]:
        return device["id"] in rule["devices"]
    return ((not rule["rooms"] or device["room"] in rule["rooms"])
            and (not rule["kinds"] or device["kind"] in rule["kinds"]))


def protected(rules: list[dict] | None, device: dict) -> bool:
    """True when the owner said not to switch this device off."""
    return any(_matches(r, device) and not any(_matches(a, device) for a in r.get("allowed", []))
               for r in rules or [])


def by_goal(conn, site: str, device: dict) -> bool:
    """True when the active goal protects this device. Checked before every proposal."""
    plan = db.get_state(conn, f"plan:{site}", None) or {}
    return protected((plan.get("focus") or {}).get("protect"), device)


def names(conn, site: str, rules: list[dict]) -> list[str]:
    """The protected devices by name, so the owner can check that we understood."""
    return [d["name"] for d in db.devices(conn, site) if protected(rules, d)]
