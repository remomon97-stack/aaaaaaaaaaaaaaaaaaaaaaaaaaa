"""
Unified dashboard for the 8-table Oracle->Zoho sync.

Per-table modes: off | realtime | backfill | both.
Each non-off mode launches `python -m worker.runner --mode <mode> --tables <T>`
as a subprocess; stdout/stderr are streamed line-by-line over WebSocket.

Token refresh: forced on demand via /api/auth (re-runs zoho.auth refresh).
There is no 50-min restart-the-world cycle — `ZohoClient` auto-refreshes
on 401.

Also surfaces BACKFILL_CHECKPOINT (rows_done / finished_at) per table.
"""

import asyncio
import json
import os
import sys
import threading
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, Optional

from flask import Flask, jsonify, request, send_from_directory
import websockets

# Make Unified/ importable when launched directly.
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from mappings.tables import ALL_SPECS, BY_NAME  # noqa: E402


app = Flask(__name__)

ALLOWED_MODES = ("off", "realtime", "backfill", "both")
MAX_LOGS      = 300
WS_PORT       = int(os.environ.get("UNIFIED_WS_PORT",    "8765"))
FLASK_PORT    = int(os.environ.get("UNIFIED_HTTP_PORT",  "5000"))


# ---------------------------------------------------------------------
# Per-table state
# ---------------------------------------------------------------------
state: Dict[str, dict] = {
    spec.source_table: {
        "spec":          spec,
        "mode":          "off",
        "process":       None,
        "thread":        None,
        "status":        "stopped",
        "pid":           None,
        "started_at":    None,
        "event_count":   0,
        "last_event_at": None,
        "logs":          [],
    }
    for spec in ALL_SPECS
}
state_lock = threading.Lock()

# Asyncio / WebSocket globals
_loop: Optional[asyncio.AbstractEventLoop] = None
_clients: set = set()
_queue: Optional[asyncio.Queue] = None


def _now_ts() -> str:
    return datetime.now().strftime("%H:%M:%S")


def _push(msg: dict) -> None:
    if _loop and _queue:
        asyncio.run_coroutine_threadsafe(_queue.put(msg), _loop)


def _public_status() -> dict:
    with state_lock:
        return {
            t: {
                "source_table":  s["spec"].source_table,
                "zoho_form":     s["spec"].zoho_form,
                "mode":          s["mode"],
                "status":        s["status"],
                "pid":           s["pid"],
                "started_at":    s["started_at"],
                "event_count":   s["event_count"],
                "last_event_at": s["last_event_at"],
            }
            for t, s in state.items()
        }


# ---------------------------------------------------------------------
# Subprocess management
# ---------------------------------------------------------------------
def _read_output(table: str, process: subprocess.Popen) -> None:
    for raw in iter(process.stdout.readline, ""):
        if not raw:
            break
        line = raw.rstrip("\n")
        ts = _now_ts()
        is_event = ("[OK]" in line) or ("[CQN]" in line) or ("[BACKFILL" in line and "inserted" in line) or ("[BACKFILL" in line and "updated" in line)
        with state_lock:
            entry = {"timestamp": ts, "line": line, "is_event": is_event}
            s = state[table]
            s["logs"].append(entry)
            if len(s["logs"]) > MAX_LOGS:
                s["logs"].pop(0)
            if is_event:
                s["event_count"] += 1
                s["last_event_at"] = datetime.now().isoformat()
        _push({"type": "log", "table": table, "timestamp": ts,
               "line": line, "is_event": is_event})
        _push({"type": "status", "data": _public_status()})

    with state_lock:
        if state[table]["status"] == "running":
            state[table]["status"] = "stopped"
            state[table]["pid"]    = None
            state[table]["mode"]   = "off"
    _push({"type": "log", "table": table, "timestamp": _now_ts(),
           "line": "[SERVICE] process exited", "is_event": False})
    _push({"type": "status", "data": _public_status()})


def _spawn(table: str, mode: str) -> tuple:
    if mode not in ALLOWED_MODES or mode == "off":
        return False, "off mode does not spawn"

    env = {
        **os.environ,
        "PYTHONUNBUFFERED": "1",
        "NLS_LANG": os.environ.get("NLS_LANG", "AMERICAN_AMERICA.AR8MSWIN1256"),
    }
    cmd = [sys.executable, "-m", "worker.runner",
           "--mode", mode, "--tables", table]
    try:
        process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            cwd=str(ROOT),
            env=env,
        )
    except Exception as exc:
        return False, str(exc)

    t = threading.Thread(target=_read_output, args=(table, process),
                         daemon=True, name=f"reader-{table}")
    with state_lock:
        state[table].update({
            "process":    process,
            "thread":     t,
            "status":     "running",
            "pid":        process.pid,
            "started_at": datetime.now().isoformat(),
            "mode":       mode,
        })
    t.start()
    return True, f"started PID {process.pid} ({mode})"


def _terminate(table: str) -> tuple:
    with state_lock:
        process = state[table]["process"]
        if not process or state[table]["status"] != "running":
            return False, "not running"
        state[table]["status"] = "stopping"
    try:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
    except Exception as exc:
        return False, str(exc)
    with state_lock:
        state[table].update({"status": "stopped", "process": None,
                             "pid": None, "mode": "off"})
    return True, "stopped"


def _set_mode(table: str, mode: str) -> tuple:
    if table not in state:
        return False, "unknown table"
    if mode not in ALLOWED_MODES:
        return False, f"mode must be one of {ALLOWED_MODES}"

    # Terminate whatever is running first.
    with state_lock:
        running = state[table]["status"] == "running"
    if running:
        _terminate(table)

    if mode == "off":
        return True, "off"
    return _spawn(table, mode)


# ---------------------------------------------------------------------
# Backfill checkpoint surfacing (read-only Oracle query)
# ---------------------------------------------------------------------
def _resolve_dsn() -> Optional[str]:
    dsn = os.environ.get("ORACLE_DSN")
    if dsn:
        return dsn
    env_path = os.environ.get("UNIFIED_ENV", str(ROOT / "env"))
    p = Path(env_path)
    if p.exists():
        for line in p.read_text().splitlines():
            if line.startswith("oracle_dsn="):
                return line.split("=", 1)[1].strip()
    return None


def _db_snapshot() -> dict:
    """
    Return {backfill: {...}, pipeline: {table: {NEW, INFLIGHT, DONE, DEAD,
    oldest_age_seconds}}}. Empty / partial on Oracle errors.
    """
    out = {"backfill": {}, "pipeline": {}}
    try:
        import cx_Oracle
    except ImportError:
        return out
    dsn = _resolve_dsn()
    if not dsn:
        return out
    try:
        conn = cx_Oracle.connect(dsn)
        cur  = conn.cursor()

        cur.execute("""
            SELECT source_table, rows_done, finished_at
              FROM BACKFILL_CHECKPOINT
        """)
        for src, rows_done, finished in cur.fetchall():
            out["backfill"][src] = {
                "rows_done":   int(rows_done or 0),
                "finished_at": finished.isoformat() if finished else None,
            }

        cur.execute("""
            SELECT source_table,
                   status,
                   COUNT(*),
                   MIN(enqueued_at)
              FROM SYNC_EVENTS
             GROUP BY source_table, status
        """)
        pipeline: dict = {}
        for src, status, count, oldest in cur.fetchall():
            slot = pipeline.setdefault(src, {
                "NEW": 0, "INFLIGHT": 0, "DONE": 0, "DEAD": 0,
                "oldest_age_seconds": None,
            })
            slot[status] = int(count)
            if status in ("NEW", "INFLIGHT") and oldest is not None:
                age = (datetime.now() - oldest).total_seconds()
                cur_age = slot["oldest_age_seconds"]
                slot["oldest_age_seconds"] = age if cur_age is None else max(cur_age, age)
        out["pipeline"] = pipeline

        cur.close()
        conn.close()
    except Exception as exc:
        out["_error"] = str(exc)
    return out


def _backfill_progress() -> dict:
    """Backwards-compatible accessor for the backfill section only."""
    return _db_snapshot().get("backfill", {})


# ---------------------------------------------------------------------
# HTTP API
# ---------------------------------------------------------------------
@app.route("/")
def index():
    return send_from_directory(str(HERE), "index.html")


@app.route("/api/status")
def api_status():
    snap = _db_snapshot()
    return jsonify({
        "tables":   _public_status(),
        "backfill": snap.get("backfill", {}),
        "pipeline": snap.get("pipeline", {}),
    })


@app.route("/api/table/<table>/mode", methods=["POST"])
def api_set_mode(table):
    body = request.get_json(force=True, silent=True) or {}
    mode = (body.get("mode") or "").lower()
    ok, msg = _set_mode(table, mode)
    _push({"type": "status", "data": _public_status()})
    return jsonify({"ok": ok, "message": msg})


@app.route("/api/global/mode", methods=["POST"])
def api_global_mode():
    body = request.get_json(force=True, silent=True) or {}
    mode = (body.get("mode") or "").lower()
    results = {}
    for table in state:
        ok, msg = _set_mode(table, mode)
        results[table] = {"ok": ok, "message": msg}
    _push({"type": "status", "data": _public_status()})
    return jsonify({"ok": True, "results": results})


@app.route("/api/table/<table>/clear", methods=["POST"])
def api_clear(table):
    if table not in state:
        return jsonify({"ok": False, "message": "unknown table"}), 404
    with state_lock:
        state[table]["logs"] = []
    return jsonify({"ok": True})


@app.route("/api/auth", methods=["POST"])
def api_auth():
    """Force a Zoho token refresh."""
    try:
        sys.path.insert(0, str(ROOT))
        from zoho.auth import ZohoAuth
        token = ZohoAuth().get_access_token(force_refresh=True)
        masked = token[:12] + "..." if token else ""
        _push({"type": "auth", "ok": True, "token_preview": masked})
        return jsonify({"ok": True, "token_preview": masked})
    except Exception as exc:
        _push({"type": "auth", "ok": False, "error": str(exc)})
        return jsonify({"ok": False, "message": str(exc)}), 500


@app.route("/api/logs/<table>")
def api_logs(table):
    if table not in state:
        return jsonify({"ok": False}), 404
    with state_lock:
        return jsonify({"ok": True, "logs": list(state[table]["logs"])})


# ---------------------------------------------------------------------
# WebSocket
# ---------------------------------------------------------------------
async def _ws_handler(websocket):
    _clients.add(websocket)
    try:
        await websocket.send(json.dumps({
            "type": "status", "data": _public_status()
        }))
        with state_lock:
            for table, s in state.items():
                for entry in s["logs"]:
                    await websocket.send(json.dumps(
                        {"type": "log", "table": table, **entry}
                    ))
        await websocket.wait_closed()
    except Exception:
        pass
    finally:
        _clients.discard(websocket)


async def _broadcaster():
    while True:
        msg = await _queue.get()
        if _clients:
            data = json.dumps(msg)
            results = await asyncio.gather(
                *[c.send(data) for c in list(_clients)],
                return_exceptions=True,
            )
            for c, r in zip(list(_clients), results):
                if isinstance(r, Exception):
                    _clients.discard(c)


async def _async_main():
    global _queue
    _queue = asyncio.Queue()
    print(f"[WS] listening on ws://0.0.0.0:{WS_PORT}", flush=True)
    async with websockets.serve(_ws_handler, "0.0.0.0", WS_PORT):
        await _broadcaster()


def _run_flask():
    print(f"[HTTP] listening on http://0.0.0.0:{FLASK_PORT}", flush=True)
    app.run(host="0.0.0.0", port=FLASK_PORT, debug=False, use_reloader=False)


# ---------------------------------------------------------------------
def main() -> int:
    global _loop
    _loop = asyncio.new_event_loop()
    asyncio.set_event_loop(_loop)

    threading.Thread(target=_run_flask, daemon=True, name="flask").start()

    try:
        _loop.run_until_complete(_async_main())
    except KeyboardInterrupt:
        print("\n[SHUTDOWN] stopping all tables", flush=True)
        for table in list(state):
            _terminate(table)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
