"""Keep the human's schedules safe when the online copy restarts.

Why this exists: the free Render plan has no permanent disk. Every redeploy, and
every wake-up after the service slept, starts with a NEW empty SQLite file, so
the daily schedules the user saved from the app or the dashboard disappeared.

What it does (only when SUPABASE_URL and SUPABASE_KEY are set, so on Render):
  - every few seconds it looks at each site's schedules; if they changed, it
    sends one small copy (JSON) to a table in a free Supabase database;
  - when the server starts with an empty database, it copies them back.

The local laptop demo does not set these variables, so nothing changes there and
it still works with no internet. A failed backup never breaks anything: the
schedule is still saved in SQLite and still runs; we just try again later.

Only schedule rows are stored (device id, on/off time, days, enabled). No
personal data. One-off timers are not backed up: they are short, and firing a
timer late after a restart would surprise the user.
"""

import hashlib
import json
import os
import time
import urllib.request

from backend import config, db

TABLE = "wattwise_backup"
FIELDS = ("device_id", "on_time", "off_time", "days", "enabled", "source", "created_ts")

_last_sent: dict[str, str] = {}   # site -> fingerprint of what the backup already holds
_restored = False                 # never push before we read the backup (an empty start must not wipe it)


def _settings() -> tuple[str, str]:
    return (os.environ.get("SUPABASE_URL", "").rstrip("/"), os.environ.get("SUPABASE_KEY", ""))


def enabled() -> bool:
    url, key = _settings()
    return bool(url and key)


def _request(method: str, path: str, body=None, prefer: str | None = None):
    url, key = _settings()
    headers = {"apikey": key, "Content-Type": "application/json"}
    if key.startswith("eyJ"):            # an older JWT-style key also goes in Authorization
        headers["Authorization"] = f"Bearer {key}"
    if prefer:
        headers["Prefer"] = prefer
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode()
    req = urllib.request.Request(f"{url}/rest/v1/{path}", data=data, method=method, headers=headers)
    with urllib.request.urlopen(req, timeout=8) as res:
        text = res.read().decode() or "null"
    return json.loads(text)


def snapshot(conn, site: str) -> list[dict]:
    rows = db.rows(conn.execute("SELECT * FROM schedules WHERE site=? ORDER BY id", (site,)))
    return [{f: r[f] for f in FIELDS} for r in rows]


def _fingerprint(items: list[dict]) -> str:
    return hashlib.sha1(json.dumps(items, sort_keys=True).encode()).hexdigest()


def push_changes() -> None:
    """Send each site's schedules to the backup if they changed. Called every few seconds."""
    if not enabled():
        return
    if not _restored:
        restore()
        if not _restored:   # still cannot read the backup: do not overwrite it with an empty list
            return
    with db.connect() as conn:   # read quickly, then close before any network call
        current = {site: snapshot(conn, site) for site in config.load_sites()}
    for site, items in current.items():
        fp = _fingerprint(items)
        if _last_sent.get(site) == fp:
            continue
        try:
            _request("POST", f"{TABLE}?on_conflict=site",
                     [{"site": site, "data": {"schedules": items}, "updated_ts": time.time()}],
                     prefer="resolution=merge-duplicates,return=minimal")
            _last_sent[site] = fp
        except Exception as exc:   # no internet, wrong key...: try again next time
            print("schedule backup failed:", exc)


def restore() -> int:
    """At start-up: put back the schedules of every site whose local table is empty.

    A site that already has schedules (a laptop with its own database file) is left
    alone. Returns how many schedules were restored.
    """
    global _restored
    if not enabled():
        return 0
    try:
        saved = _request("GET", f"{TABLE}?select=site,data") or []
    except Exception as exc:
        print("schedule backup could not be read:", exc)
        return 0
    sites = config.load_sites()
    total = 0
    with db.connect() as conn:
        total = _put_back(conn, saved, sites)
    _restored = True
    return total


def _put_back(conn, saved: list[dict], sites: dict) -> int:
    total = 0
    for row in saved:
        site, items = row.get("site"), (row.get("data") or {}).get("schedules") or []
        if site not in sites:
            continue
        if conn.execute("SELECT COUNT(*) FROM schedules WHERE site=?", (site,)).fetchone()[0]:
            _last_sent[site] = _fingerprint(snapshot(conn, site))
            continue
        for s in items:
            conn.execute(
                "INSERT INTO schedules (site, device_id, on_time, off_time, days, enabled, source, created_ts) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (site, s["device_id"], s.get("on_time"), s.get("off_time"), s.get("days"),
                 int(bool(s.get("enabled", 1))), s.get("source") or "user", s.get("created_ts") or time.time()))
        _last_sent[site] = _fingerprint(snapshot(conn, site))
        if items:
            total += len(items)
            db.audit(conn, site, "SCHED", "system", "schedules_restored",
                     f"أعدنا {len(items)} جدول من النسخة الاحتياطية بعد إعادة تشغيل الخادم.")
    return total
