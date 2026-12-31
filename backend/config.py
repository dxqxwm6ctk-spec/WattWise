"""Central settings for WattWise.

Values come from environment variables (or a .env file) so nothing secret is
committed. Defaults are chosen to be safe for a demo.
"""

import json
import os
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv() -> None:
    """Tiny .env reader so we do not need an extra dependency."""
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


_load_dotenv()


# Site clock time zone. Schedules ("lamp off at 22:00") are typed in Jordan time, but a cloud
# host such as Render runs on UTC. Setting TZ here makes time.localtime() (and SQLite's
# 'localtime') use Jordan time on any host. Override with SITE_TZ if needed.
SITE_TZ = os.environ.get("SITE_TZ", "Asia/Amman")
os.environ["TZ"] = SITE_TZ
if hasattr(time, "tzset"):   # not on Windows; there the laptop's own clock zone is used
    time.tzset()


def _env_float(name: str, default: float) -> float:
    return float(os.environ.get(name, default))


DB_PATH = Path(os.environ.get("WATTWISE_DB", ROOT / "wattwise.db"))
SITES_FILE = ROOT / "config" / "sites.json"
TARIFF_FILE = ROOT / "config" / "tariff.json"

# --- Policy Guard settings (enforced in code, never by the LLM) ---

# Critical load kinds. Blocked for everyone, always (Tier 2), even if a config
# file by mistake marks them as T1.
FORBIDDEN_KINDS = {"fridge", "fire_alarm", "medical", "emergency_light"}

# Device kinds that cool a room. Switching them off can break comfort.
COOLING_KINDS = {"ac", "fan"}

COMFORT_MIN_TEMP_C = _env_float("COMFORT_MIN_TEMP_C", 22.0)
COMFORT_MAX_TEMP_C = _env_float("COMFORT_MAX_TEMP_C", 27.0)

# Below this light reading (0..4095, LDR) an occupied room counts as dark.
DARK_LIGHT_LEVEL = _env_float("DARK_LIGHT_LEVEL", 1200)

# --- Agent timing (real seconds) ---

# An approval request with no answer in this time expires: no action.
APPROVAL_TIMEOUT_S = _env_float("APPROVAL_TIMEOUT_S", 45)

# A load running in an empty room for this long counts as waste.
WASTE_EMPTY_S = _env_float("WASTE_EMPTY_S", 3)

# Time between "waste detected" and "proposal sent", so the human can follow.
ANALYZE_S = _env_float("ANALYZE_S", 2.5)

# After an action, wait this long and then check the meter.
VERIFY_AFTER_S = _env_float("VERIFY_AFTER_S", 3)

# The real ESP32 can take several seconds to fetch the order and move the relay. If the meter
# shows no drop yet, keep looking this long before saying "no drop".
VERIFY_GIVE_UP_S = _env_float("VERIFY_GIVE_UP_S", 30)

# After a rejection or timeout, do not ask again about the same device for this long.
ASK_COOLDOWN_S = _env_float("ASK_COOLDOWN_S", 120)

# If a site sends nothing for this long, treat it as a sensor/connection fault.
STALE_READING_S = _env_float("STALE_READING_S", 15)

# A warning that cleared can come back only after this long (no notification spam).
ALERT_COOLDOWN_S = _env_float("ALERT_COOLDOWN_S", 300)

# How often the agent loop runs.
AGENT_INTERVAL_S = _env_float("AGENT_INTERVAL_S", 1)

# --- WiFi smart plugs (backend/smartplugs.py) ---
# How often each plug is pushed its wanted state and read back.
PLUG_POLL_S = _env_float("PLUG_POLL_S", 2)

# --- Weather tool (Open-Meteo, free, no key). Default: Irbid. ---
WEATHER_ENABLED = os.environ.get("WEATHER_ENABLED", "1") != "0"
WEATHER_LAT = _env_float("WEATHER_LAT", 32.56)
WEATHER_LON = _env_float("WEATHER_LON", 35.85)
WEATHER_PLACE = os.environ.get("WEATHER_PLACE", "Irbid")

# --- LLM planner (optional). With no key, the rule-based planner does everything. ---
# "anthropic" or "none". The key is read from the environment, never from the code.
LLM_PROVIDER = os.environ.get("LLM_PROVIDER", "anthropic")
LLM_API_KEY = os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("LLM_API_KEY") or ""
LLM_MODEL = os.environ.get("LLM_MODEL", "claude-opus-5-5")
# Spending cap: when this month's estimated spend reaches it, the agent uses rules only.
LLM_MONTHLY_BUDGET_USD = _env_float("LLM_MONTHLY_BUDGET_USD", 5)
# Second brake: at most this many model calls per hour. On the free Render plan the
# database (and so the monthly spend counter) starts fresh after every restart, so
# this hourly limit plus the spend limit in the Claude Console are what really protect the key.
LLM_MAX_CALLS_PER_HOUR = int(_env_float("LLM_MAX_CALLS_PER_HOUR", 30))
# Price per million tokens, used to estimate the spend (Claude Opus 5.5 list price).
LLM_PRICE_IN_PER_MTOK = _env_float("LLM_PRICE_IN_PER_MTOK", 4)
LLM_PRICE_OUT_PER_MTOK = _env_float("LLM_PRICE_OUT_PER_MTOK", 20)
# If the LLM does not answer within this time, the rule-based explanation is used.
LLM_TIMEOUT_S = _env_float("LLM_TIMEOUT_S", 30)
LLM_MAX_TOOL_ROUNDS = 6
# Reading a photo of a bill takes longer than a small decision.
LLM_VISION_TIMEOUT_S = _env_float("LLM_VISION_TIMEOUT_S", 60)
# Largest photo we accept (bytes, after decoding). The apps shrink photos before sending.
BILL_PHOTO_MAX_BYTES = int(_env_float("BILL_PHOTO_MAX_BYTES", 3_500_000))
# A bill is 1 or 2 pages. Longer PDFs are refused because every page costs money.
BILL_PDF_MAX_PAGES = int(_env_float("BILL_PDF_MAX_PAGES", 5))


# Keys for the ONLINE copy (Render). Empty = no check (the local demo on the laptop needs none).
# DEVICE_KEY: the ESP32 sends it in the "X-Device-Key" header, so nobody else can post fake device readings.
# CONTROL_KEY: needed (header "X-Control-Key") to change anything on a REAL device site such as "lab",
# so a stranger who finds the public link cannot switch the real lamp or fan. Set both in the host's
# environment settings, never in the code.
DEVICE_KEY = os.environ.get("WATTWISE_DEVICE_KEY", "")
CONTROL_KEY = os.environ.get("WATTWISE_CONTROL_KEY", "")

# Durable backup of the user's data in Supabase (online copy only, see backend/backup.py).
# Empty = no backup (the laptop demo keeps its data in the SQLite file anyway).
# SUPABASE_SECRET_KEY is the project's SECRET key: set it only in the host's settings, never in the code.
SUPABASE_URL = os.environ.get("SUPABASE_URL", "")
SUPABASE_SECRET_KEY = os.environ.get("SUPABASE_SECRET_KEY", "")
BACKUP_INTERVAL_S = _env_float("BACKUP_INTERVAL_S", 20)


def load_sites() -> dict:
    return json.loads(SITES_FILE.read_text(encoding="utf-8"))["sites"]


def load_tariff() -> dict:
    return json.loads(TARIFF_FILE.read_text(encoding="utf-8"))
