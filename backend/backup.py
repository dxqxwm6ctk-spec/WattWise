"""Durable copy of the user's own data in Supabase (online copy only).

Why: the free Render plan has no permanent disk. Every time the server sleeps
(about 15 minutes with no visitors) or is redeployed, the SQLite file starts
empty, so schedules, timers, added devices, the goal and the logs were lost.

How (kept simple on purpose):
  * SQLite stays the fast working database. Nothing else in the code changes.
  * Every BACKUP_INTERVAL_S seconds we look at each table below. If its
    content changed since the last push, we send the whole table (as JSON)
    to ONE Supabase table: wattwise_backup(table_name, rows, ...).
  * When the server starts with an EMPTY database, we load those rows back
    before the simulators start. So the user's data survives restarts.

The raw meter and room readings (one row every second) are NOT copied: they
are synthetic, very many, and the simulators refill them within seconds.

Turned on only when SUPABASE_URL and SUPABASE_SECRET_KEY are set (on Render).
The laptop demo needs neither and works with no internet, as before.
"""

import hashlib
import json
import logging
import time
import urllib.error
import urllib.request

from backend import config

log = logging.getLogger("wattwise.backup")

# Table name -> how many of the newest rows to keep (None = the whole table).
# Logs grow forever, so only their newest rows are kept (those tables all have an "id" column).
TABLES: dict[str, int | None] = {
    "rooms": None,
    "devices": None,
    "schedules": None,
    "timers": None,
    "goals": 200,
    "approvals": 1000,
    "audit_log": 2000,
    "alerts": 1000,
    "anomaly_stats": None,
    "smart_plugs": None,
    "fingerprints": None,
    "chat_messages": 500,
    "assistant_chat": 500,
    "system_state": None,
}

REMOTE_TABLE = "wattwise_backup"
_last_hash: dict[str, str] = {}      # what we pushed last time, per table
_restore_ready = False
_restore_failed = False
status = {"last_push_ts": None, "last_error": None, "restored_tables": 0}


def enabled() -> bool:
    return bool(config.SUPABASE_URL and config.SUPABASE_SECRET_KEY)


# ---------- talking to Supabase (its REST API, no extra library) ----------

def _headers() -> dict:
    key = config.SUPABASE_SECRET_KEY
    h = {"apikey": key, "Content-Type": "application/json"}
    if key.startswith("eyJ"):            # older "service_role" keys also go in Authorization
        h["Authorization"] = f"Bearer {key}"
    return h


def _request(method: str, path: str, body=None, extra_headers: dict | None = None):
    url = config.SUPABASE_URL.rstrip("/") + "/rest/v1/" + path
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode()
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={**_headers(), **(extra_headers or {})})
    with urllib.request.urlopen(req, timeout=15) as res:
        text = res.read().decode() or "null"
    return json.loads(text)


def _download() -> list[dict]:
    return _request("GET", f"{REMOTE_TABLE}?select=table_name,rows")


def _upload(items: list[dict]) -> None:
    # "merge-duplicates" = insert, or replace the row with the same table_name.
    _request("POST", f"{REMOTE_TABLE}?on_conflict=table_name", items,
             {"Prefer": "resolution=merge-duplicates,return=minimal"})


# ---------- reading and writing the local SQLite tables ----------

def _table_rows(conn, table: str, keep: int | None) -> list[dict]:
    if keep is None:
        cur = conn.execute(f"SELECT * FROM {table}")
    else:   # the newest rows (every capped table has an "id" column), back in their order
        cur = conn.execute(f"SELECT * FROM (SELECT * FROM {table} ORDER BY id DESC LIMIT ?) "
                           f"ORDER BY id", (keep,))
    return [dict(r) for r in cur.fetchall()]


def _local_columns(conn, table: str) -> list[str]:
    return [r["name"] for r in conn.execute(f"PRAGMA table_info({table})")]


def restore(conn) -> int:
    """Load the backup into a FRESH database. Returns how many tables were restored.

    Called from db.init_db() after the tables are created and before the
    seeding from sites.json. It does nothing if the database already has data,
    so it can never overwrite newer local data.
    """
    global _restore_failed, _restore_ready
    if not enabled():
        return 0
    if conn.execute("SELECT COUNT(*) FROM devices").fetchone()[0] > 0:
        if not _restore_failed:
            _restore_ready = True
        return 0
    try:
        saved = _download()
    except Exception as exc:     # no internet / Supabase asleep: start fresh, as before
        _restore_failed = True
        status["last_error"] = f"restore: {exc}"
        log.warning("Backup restore failed, starting with an empty database: %s", exc)
        return 0
    _restore_ready = True
    _restore_failed = False
    count = 0
    for item in saved:
        table, rows = item.get("table_name"), item.get("rows") or []
        if table not in TABLES or not rows:
            continue
        cols = _local_columns(conn, table)
        for row in rows:
            keys = [k for k in row if k in cols]   # ignore columns this version does not have
            if not keys:
                continue
            conn.execute(f"INSERT OR REPLACE INTO {table} ({', '.join(keys)}) "
                         f"VALUES ({', '.join('?' for _ in keys)})", [row[k] for k in keys])
        count += 1
    status["restored_tables"] = count
    if count:
        log.warning("Backup restored: %d tables from Supabase.", count)
    return count


def push(conn, force: bool = False) -> int:
    """Send every table that changed since the last push. Returns how many were sent."""
    if not enabled() or not _restore_ready:
        return 0
    items, hashes = [], {}
    for table, keep in TABLES.items():
        rows = _table_rows(conn, table, keep)
        text = json.dumps(rows, ensure_ascii=False, sort_keys=True)
        h = hashlib.sha1(text.encode()).hexdigest()
        if force or _last_hash.get(table) != h:
            items.append({"table_name": table, "rows": rows, "row_count": len(rows),
                          "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
            hashes[table] = h
    if not items:
        return 0
    try:
        _upload(items)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        status["last_error"] = f"push: {exc}"
        log.warning("Backup push failed (will retry): %s", exc)
        return 0
    _last_hash.update(hashes)      # only after Supabase accepted them
    status["last_push_ts"] = time.time()
    status["last_error"] = None
    return len(items)


def reset_for_tests() -> None:
    global _restore_failed, _restore_ready
    _last_hash.clear()
    _restore_ready = False
    _restore_failed = False
    status.update(last_push_ts=None, last_error=None, restored_tables=0)
