"""
Realtime worker process: drains ROWIDs from a multiprocessing.Queue
populated by the master's CQN callback. Runs an asyncio loop with a
bounded `Semaphore(realtime_concurrency)` of in-flight Zoho calls
through `httpx.AsyncClient`.

Each task:
  1. Claims the SYNC_EVENTS row by ROWID with FOR UPDATE SKIP LOCKED
     (so two workers can never process the same event).
  2. Marks it INFLIGHT.
  3. Hydrates the source row.
  4. Awaits the Zoho call.
  5. Marks DONE on success or DEAD on failure (fail-fast).

DB calls stay synchronous (cx_Oracle has no async API). Each in-flight
task creates its own short-lived cursor on the worker's persistent
connection. Sub-millisecond DB calls don't meaningfully block the loop;
the long pole is the Zoho HTTP request, which IS async.
"""

import asyncio
import os
import threading
from multiprocessing import Queue
from typing import Any, Dict, List, Optional

import cx_Oracle

from mappings.tables import BY_NAME
from zoho.client import (
    AsyncZohoClient,
    ZohoTransientError,
    ZohoPermanentError,
)
from .delivery import (
    deliver_upsert_async,
    deliver_delete_async,
    hydrate_row,
    key_values_from_event,
)


REALTIME_CONCURRENCY = int(os.environ.get("UNIFIED_REALTIME_CONCURRENCY", "16"))


# ---------------------------------------------------------------------
def _claim_event(conn: cx_Oracle.Connection, rowid: str) -> Optional[Dict[str, Any]]:
    """
    Try to lock + claim a SYNC_EVENTS row by ROWID. Returns the event
    fields if claimed, None if another worker already took it / it has
    been processed.
    """
    cur = conn.cursor()
    try:
        cur.execute(
            """
            SELECT id, source_table, op, k_cp, k_yr, k_n1, k_n2
              FROM SYNC_EVENTS
             WHERE ROWID = :r
               AND status = 'NEW'
             FOR UPDATE SKIP LOCKED
            """,
            r=rowid,
        )
        row = cur.fetchone()
        if not row:
            return None
        ev_id, src, op, k_cp, k_yr, k_n1, k_n2 = row
        cur.execute(
            "UPDATE SYNC_EVENTS SET status='INFLIGHT', picked_at=SYSTIMESTAMP, "
            "attempts=1 WHERE id=:i",
            i=ev_id,
        )
        conn.commit()
        return {
            "id": ev_id, "source_table": src, "op": op,
            "k_cp": k_cp, "k_yr": k_yr, "k_n1": k_n1, "k_n2": k_n2,
        }
    finally:
        cur.close()


def _mark_done(conn: cx_Oracle.Connection, ev_id: int) -> None:
    cur = conn.cursor()
    cur.execute(
        "UPDATE SYNC_EVENTS SET status='DONE', finished_at=SYSTIMESTAMP, "
        "last_error=NULL WHERE id=:i",
        i=ev_id,
    )
    conn.commit()
    cur.close()


def _mark_dead(conn: cx_Oracle.Connection, ev_id: int, err: str) -> None:
    cur = conn.cursor()
    cur.execute(
        "UPDATE SYNC_EVENTS SET status='DEAD', finished_at=SYSTIMESTAMP, "
        "last_error=SUBSTR(:e, 1, 4000) WHERE id=:i",
        e=err, i=ev_id,
    )
    conn.commit()
    cur.close()


# ---------------------------------------------------------------------
async def _process_one(rowid: str,
                       conn: cx_Oracle.Connection,
                       client: AsyncZohoClient,
                       sem: asyncio.Semaphore) -> None:
    async with sem:
        event = _claim_event(conn, rowid)
        if event is None:
            return  # already taken / done

        spec = BY_NAME.get(event["source_table"])
        ev_id = event["id"]

        if spec is None:
            _mark_dead(conn, ev_id, f"unknown source_table {event['source_table']}")
            return

        slots = {"k_cp": event["k_cp"], "k_yr": event["k_yr"],
                 "k_n1": event["k_n1"], "k_n2": event["k_n2"]}
        key_values = key_values_from_event(spec, slots)
        op = event["op"]

        cur = conn.cursor()
        try:
            if op == "D":
                ok, detail = await deliver_delete_async(cur, client, spec, key_values)
            else:
                row = hydrate_row(cur, spec, key_values)
                if row is None:
                    ok, detail = True, "row not found (skipped)"
                else:
                    for k, v in key_values.items():
                        row.setdefault(k, v)
                    ok, detail = await deliver_upsert_async(cur, client, spec, row)
            conn.commit()
        except ZohoTransientError as exc:
            _mark_dead(conn, ev_id, f"transient: {exc}")
            return
        except ZohoPermanentError as exc:
            _mark_dead(conn, ev_id, f"permanent: {exc}")
            return
        except cx_Oracle.DatabaseError as exc:
            _mark_dead(conn, ev_id, f"oracle: {exc}")
            return
        except Exception as exc:
            _mark_dead(conn, ev_id, f"unexpected: {exc}")
            return
        finally:
            cur.close()

        if ok:
            _mark_done(conn, ev_id)
            print(f"[OK] {spec.source_table} #{ev_id} {op} — {detail}", flush=True)
        else:
            _mark_dead(conn, ev_id, detail)


# ---------------------------------------------------------------------
async def _worker_loop(dsn: str,
                       mp_queue: Queue,
                       limiter,
                       tables_filter: Optional[List[str]],
                       concurrency: int) -> None:
    conn = cx_Oracle.connect(dsn)
    sem = asyncio.Semaphore(concurrency)
    in_flight: set = set()

    print(f"[WORKER {os.getpid()}] up "
          f"(concurrency={concurrency}, tables={tables_filter or 'ALL'})", flush=True)

    async with AsyncZohoClient(limiter=limiter) as client:

        # Bridge mp.Queue → asyncio: a thread blocks on mp_queue.get() and
        # forwards items to the asyncio.Queue running on this loop.
        local_q: asyncio.Queue = asyncio.Queue()
        loop = asyncio.get_running_loop()

        def _bridge():
            while True:
                try:
                    rowid = mp_queue.get()
                except Exception:
                    return
                if rowid is None:
                    asyncio.run_coroutine_threadsafe(local_q.put(None), loop)
                    return
                asyncio.run_coroutine_threadsafe(local_q.put(rowid), loop)

        bridge_thread = threading.Thread(target=_bridge, daemon=True, name="mpq-bridge")
        bridge_thread.start()

        try:
            while True:
                rowid = await local_q.get()
                if rowid is None:
                    break
                # Optional table filter at worker side too.
                if tables_filter:
                    pass  # filtering is enforced by the master's scanner; nothing to do here.

                task = asyncio.create_task(_process_one(rowid, conn, client, sem))
                in_flight.add(task)
                task.add_done_callback(in_flight.discard)
        finally:
            # Drain in-flight tasks before shutting down.
            if in_flight:
                await asyncio.gather(*in_flight, return_exceptions=True)
            conn.close()


def worker_main(dsn: str,
                mp_queue: Queue,
                limiter,
                tables_filter: Optional[List[str]] = None,
                concurrency: int = REALTIME_CONCURRENCY) -> None:
    """multiprocessing.Process target."""
    try:
        asyncio.run(_worker_loop(dsn, mp_queue, limiter, tables_filter, concurrency))
    except KeyboardInterrupt:
        pass
