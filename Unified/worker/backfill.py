"""
Backfill worker: keyset-paginated bulk push of existing rows.

Single-process but uses `httpx.AsyncClient` + `asyncio.gather` to issue
`backfill_concurrency` (default 8) Zoho calls in parallel within each
chunk. Per-chunk completion advances `BACKFILL_CHECKPOINT` so a crash
resumes safely without duplicates (ZOHO_MAP short-circuits).
"""

import asyncio
import os
import time
from typing import Any, Dict, List, Optional, Tuple

import cx_Oracle

from mappings.tables import TableSpec, BY_NAME
from zoho.client import AsyncZohoClient, ZohoTransientError, ZohoPermanentError
from .delivery import deliver_upsert_async, slot_values_from_row


CHUNK_SIZE             = int(os.environ.get("UNIFIED_BACKFILL_CHUNK", "500"))
BACKFILL_CONCURRENCY   = int(os.environ.get("UNIFIED_BACKFILL_CONCURRENCY", "8"))
SLEEP_BETWEEN_CHUNKS   = float(os.environ.get("UNIFIED_BACKFILL_SLEEP", "0.2"))
TRANSIENT_RETRY_DELAY  = float(os.environ.get("UNIFIED_BACKFILL_RETRY_DELAY", "5"))


# ---------------------------------------------------------------------
# Checkpoint helpers
# ---------------------------------------------------------------------
def _read_checkpoint(cur, source_table: str):
    cur.execute(
        """SELECT last_cp, last_yr, last_n1, last_n2, rows_done, finished_at
             FROM BACKFILL_CHECKPOINT
            WHERE source_table = :s""",
        {"s": source_table},
    )
    return cur.fetchone()


def _save_checkpoint(cur, conn, spec: TableSpec, last_row: Dict[str, Any], processed: int) -> None:
    slots = slot_values_from_row(spec, last_row)
    cur.execute(
        """
        UPDATE BACKFILL_CHECKPOINT
           SET last_cp = :cp,
               last_yr = :yr,
               last_n1 = :n1,
               last_n2 = :n2,
               rows_done = rows_done + :n
         WHERE source_table = :s
        """,
        {
            "cp": slots.get("k_cp"),
            "yr": slots.get("k_yr"),
            "n1": slots.get("k_n1"),
            "n2": slots.get("k_n2"),
            "n":  processed,
            "s":  spec.source_table,
        },
    )
    conn.commit()


def _mark_finished(cur, conn, source_table: str) -> None:
    cur.execute(
        """UPDATE BACKFILL_CHECKPOINT SET finished_at = SYSTIMESTAMP
            WHERE source_table = :s""",
        {"s": source_table},
    )
    conn.commit()


# ---------------------------------------------------------------------
def _build_chunk_sql(spec: TableSpec) -> str:
    cols = [c for (c, _z, _k) in spec.field_map]
    select_list = ", ".join(cols)

    order = list(spec.backfill_order)
    slot_for_col = {c: s for c, s in zip(spec.key_cols, spec.key_slots)}

    where_parts = []
    for i in range(len(order)):
        eq = " AND ".join(
            f"{order[j]} = :{slot_for_col[order[j]]}_b" for j in range(i)
        )
        gt = f"{order[i]} > :{slot_for_col[order[i]]}_b"
        clause = f"({eq + ' AND ' if eq else ''}{gt})"
        where_parts.append(clause)
    cursor_clause = " OR ".join(where_parts)

    return f"""
        SELECT {select_list}
          FROM {spec.source_table}
         WHERE ({cursor_clause}) OR (:has_cursor = 0)
         ORDER BY {", ".join(order)}
         FETCH FIRST :chunk ROWS ONLY
    """


def _chunk_binds(spec: TableSpec, checkpoint, chunk_size: int) -> dict:
    last_cp, last_yr, last_n1, last_n2, *_ = checkpoint or (None, None, None, None, 0, None)
    slot_values = {"k_cp": last_cp, "k_yr": last_yr, "k_n1": last_n1, "k_n2": last_n2}
    binds = {"chunk": chunk_size, "has_cursor": 1}
    if all(slot_values[s] is None for s in spec.key_slots):
        binds["has_cursor"] = 0
    for slot in spec.key_slots:
        binds[f"{slot}_b"] = slot_values[slot]
    return binds


# ---------------------------------------------------------------------
async def _push_row(client: AsyncZohoClient,
                    spec: TableSpec,
                    row: Dict[str, Any],
                    conn: cx_Oracle.Connection,
                    sem: asyncio.Semaphore) -> Tuple[bool, str, Dict[str, Any]]:
    """Each row gets its own cursor; we're inside the same connection."""
    async with sem:
        cur = conn.cursor()
        try:
            ok, detail = await deliver_upsert_async(cur, client, spec, row)
            conn.commit()
            return ok, detail, row
        finally:
            cur.close()


async def _run_one_async(dsn: str, source_table: str,
                         limiter,
                         concurrency: int) -> None:
    spec = BY_NAME[source_table]
    print(f"[BACKFILL {source_table}] starting (concurrency={concurrency})", flush=True)

    conn = cx_Oracle.connect(dsn)
    sem  = asyncio.Semaphore(concurrency)
    sql  = _build_chunk_sql(spec)
    cols = [c for (c, _z, _k) in spec.field_map]

    async with AsyncZohoClient(limiter=limiter) as client:
        cur = conn.cursor()
        while True:
            checkpoint = _read_checkpoint(cur, source_table)
            if checkpoint and checkpoint[5] is not None:
                print(f"[BACKFILL {source_table}] already finished at {checkpoint[5]}", flush=True)
                break

            binds = _chunk_binds(spec, checkpoint, CHUNK_SIZE)
            cur.execute(sql, binds)
            rows = cur.fetchall()
            if not rows:
                _mark_finished(cur, conn, source_table)
                done = checkpoint[4] if checkpoint else 0
                print(f"[BACKFILL {source_table}] complete; {done} rows total", flush=True)
                break

            row_dicts = [dict(zip(cols, r)) for r in rows]
            tasks = [
                asyncio.create_task(_push_row(client, spec, rd, conn, sem))
                for rd in row_dicts
            ]
            results = await asyncio.gather(*tasks, return_exceptions=True)

            transient_hit = False
            processed = 0
            last_row: Optional[Dict[str, Any]] = None
            for res in results:
                if isinstance(res, ZohoTransientError):
                    transient_hit = True
                    continue
                if isinstance(res, Exception):
                    print(f"[BACKFILL {source_table}] error: {res}", flush=True)
                    continue
                ok, detail, row = res
                if ok:
                    print(f"[BACKFILL {source_table}] {detail}", flush=True)
                else:
                    print(f"[BACKFILL {source_table}] SKIP: {detail}", flush=True)
                processed += 1
                last_row = row

            if transient_hit and processed == 0:
                print(f"[BACKFILL {source_table}] transient error — retrying chunk in {TRANSIENT_RETRY_DELAY}s", flush=True)
                await asyncio.sleep(TRANSIENT_RETRY_DELAY)
                continue  # don't advance checkpoint; replay chunk

            if last_row is not None and processed > 0:
                # Advance checkpoint to the last processed row in key order.
                # row_dicts is already ordered by spec.backfill_order from the
                # SELECT; pick the last one we actually saw.
                _save_checkpoint(cur, conn, spec, row_dicts[-1], processed)

            await asyncio.sleep(SLEEP_BETWEEN_CHUNKS)
        cur.close()
    conn.close()


def run_one(dsn: str, source_table: str,
            limiter=None,
            concurrency: int = BACKFILL_CONCURRENCY) -> None:
    asyncio.run(_run_one_async(dsn, source_table, limiter, concurrency))


def run(dsn: str, tables: List[str],
        limiter=None,
        concurrency: int = BACKFILL_CONCURRENCY) -> None:
    for t in tables:
        if t not in BY_NAME:
            print(f"[BACKFILL] unknown table: {t}", flush=True)
            continue
        run_one(dsn, t, limiter=limiter, concurrency=concurrency)
