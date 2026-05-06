"""
Master process for the realtime mode.

Owns the Oracle CQN subscription. The callback does ONE thing:
shove each affected row's ROWID into a multiprocessing.Queue and return.
Workers (separate processes) drain the queue.

Also runs:
 - `_recover_on_startup` once: reset DEAD/INFLIGHT events back to NEW
   so the run resumes from failure (DONE rows are skipped — ZOHO_MAP
   keeps upserts idempotent).
 - A backlog scanner that periodically enqueues any NEW rows whose
   ROWIDs haven't been delivered (covers initial backlog, missed CQN
   notifications, and DEAD-reset rows).

The master never calls Zoho.
"""

import os
import threading
import time
from multiprocessing import Queue
from typing import List, Optional

import cx_Oracle


SCAN_SECONDS = float(os.environ.get("UNIFIED_SCAN_SECONDS", "5"))
SCAN_BATCH   = int(os.environ.get("UNIFIED_SCAN_BATCH",   "500"))


# ---------------------------------------------------------------------
def _recover_on_startup(conn: cx_Oracle.Connection,
                        tables_filter: Optional[List[str]]) -> int:
    cur = conn.cursor()
    binds = {}
    table_clause = ""
    if tables_filter:
        placeholders = ",".join(f":t{i}" for i in range(len(tables_filter)))
        table_clause = f" AND source_table IN ({placeholders})"
        for i, t in enumerate(tables_filter):
            binds[f"t{i}"] = t

    cur.execute(
        f"""
        UPDATE SYNC_EVENTS
           SET status = 'NEW',
               attempts = 0,
               picked_at = NULL
         WHERE status IN ('INFLIGHT', 'DEAD')
               {table_clause}
        """,
        binds,
    )
    n = cur.rowcount
    conn.commit()
    cur.close()
    return n


def _scan_and_enqueue(conn: cx_Oracle.Connection,
                      mp_queue: Queue,
                      tables_filter: Optional[List[str]]) -> int:
    """
    Pull NEW rows' ROWIDs and push them onto the queue. Workers will
    contend with FOR UPDATE SKIP LOCKED, so duplicates are harmless.
    """
    cur = conn.cursor()
    binds = {"limit": SCAN_BATCH}
    table_clause = ""
    if tables_filter:
        placeholders = ",".join(f":t{i}" for i in range(len(tables_filter)))
        table_clause = f" AND source_table IN ({placeholders})"
        for i, t in enumerate(tables_filter):
            binds[f"t{i}"] = t

    cur.execute(
        f"""
        SELECT ROWIDTOCHAR(ROWID)
          FROM SYNC_EVENTS
         WHERE status = 'NEW'
               {table_clause}
         ORDER BY id
         FETCH FIRST :limit ROWS ONLY
        """,
        binds,
    )
    rows = cur.fetchall()
    cur.close()

    for (rowid,) in rows:
        try:
            mp_queue.put_nowait(rowid)
        except Exception:
            pass
    return len(rows)


# ---------------------------------------------------------------------
def run(dsn: str, mp_queue: Queue,
        tables_filter: Optional[List[str]] = None,
        scan_seconds: float = SCAN_SECONDS) -> None:
    print(f"[MASTER] connecting to {dsn} (tables={tables_filter or 'ALL'})", flush=True)

    conn = cx_Oracle.connect(dsn, events=True)

    recovered = _recover_on_startup(conn, tables_filter)
    if recovered:
        print(f"[MASTER] recovered {recovered} stale event(s) (DEAD/INFLIGHT → NEW)", flush=True)

    # Initial backlog flush so existing NEW rows ship even before any DML.
    initial = _scan_and_enqueue(conn, mp_queue, tables_filter)
    if initial:
        print(f"[MASTER] initial enqueue: {initial} event(s)", flush=True)

    def _on_change(_message):
        # Cheapest possible callback: enqueue one task per affected ROWID.
        # cx_Oracle CQN gives us message.tables[].rows[].rowid; we don't
        # even need to read the DB here. Workers will look up by ROWID.
        try:
            for table in _message.tables:
                if not table.rows:
                    continue
                for row in table.rows:
                    try:
                        mp_queue.put_nowait(row.rowid)
                    except Exception:
                        # If queue is unbounded (default) this won't happen.
                        # If somebody sets a maxsize, drop and rely on the
                        # backlog scanner to catch up.
                        pass
        except Exception as exc:
            print(f"[MASTER] callback error: {exc}", flush=True)

    sub = conn.subscribe(
        callback=_on_change,
        operations=cx_Oracle.OPCODE_INSERT | cx_Oracle.OPCODE_UPDATE,
        qos=cx_Oracle.SUBSCR_QOS_ROWIDS,
        timeout=0,
        clientInitiated=True,
    )
    sub.registerquery("SELECT ROWID FROM SYNC_EVENTS WHERE status = 'NEW'")
    print("[MASTER] CQN subscribed; awaiting DML", flush=True)

    # Backlog scanner thread — covers missed notifications & DEAD-reset.
    stop_evt = threading.Event()

    def _scanner_loop():
        scanner_conn = cx_Oracle.connect(dsn)
        try:
            while not stop_evt.is_set():
                stop_evt.wait(scan_seconds)
                if stop_evt.is_set():
                    break
                try:
                    n = _scan_and_enqueue(scanner_conn, mp_queue, tables_filter)
                    if n:
                        print(f"[MASTER] scan enqueued {n} NEW event(s)", flush=True)
                except Exception as exc:
                    print(f"[MASTER] scan error: {exc}", flush=True)
        finally:
            scanner_conn.close()

    scanner = threading.Thread(target=_scanner_loop, daemon=True, name="bglog-scan")
    scanner.start()

    try:
        while True:
            time.sleep(60)
    except KeyboardInterrupt:
        print("[MASTER] shutting down", flush=True)
    finally:
        stop_evt.set()
        try:
            conn.unsubscribe(sub)
        except Exception:
            pass
        conn.close()
