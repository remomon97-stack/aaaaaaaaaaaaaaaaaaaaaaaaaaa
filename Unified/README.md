# Unified Oracle → Zoho Creator Sync

Covers all 8 tables from `SyncOracleToZoho_English.md` (Carton app):

| Oracle  | Zoho Form              |
|---------|------------------------|
| GRBR   | Branches_Codes         |
| GRCR   | Currencies_Codes       |
| CL18S  | Directions_Codes       |
| SK16S  | Item_Status_Carton     |
| PS30S  | Items_Filters_Types    |
| PS31S  | Items_Filters_Codes    |
| CL5S   | Payment_Terms          |
| SK9S   | Recipients_Codes       |

Three runtime modes per table:
- **realtime** — Oracle CQN drives a worker that drains `SYNC_EVENTS`.
- **backfill** — keyset-paginated bulk push of existing rows via `ZOHO_MAP`.
- **both**     — realtime + backfill running concurrently.

## Architecture

```
Oracle DML
   │ (AFTER INSERT/UPDATE/DELETE trigger per table)
   ▼
SYNC_EVENTS ──CQN──► master process
                       │ callback: mp_queue.put_nowait(rowid) — non-blocking
                       │ + backlog scanner (resume / missed-CQN safety net)
                       ▼
              multiprocessing.Queue
                       │
        ┌──────────────┼──────────────┐
        ▼              ▼              ▼
   worker_1        worker_2   …   worker_N      (asyncio + httpx,
   FOR UPDATE      FOR UPDATE     FOR UPDATE     bounded Semaphore,
   SKIP LOCKED     SKIP LOCKED    SKIP LOCKED    own DB conn each)
        │              │              │
        └──────────────┴──────────────┘
                       │
                Zoho Creator REST
                       │
            ZOHO_MAP / SYNC_EVENTS status

worker.backfill  ─── keyset ─▶  AsyncZohoClient (gather, BACKFILL_CHECKPOINT)
```

All 8 tables share a single `SYNC_EVENTS` outbox (generalized
`k_cp`, `k_yr`, `k_n1`, `k_n2` key slots) and a single `ZOHO_MAP` for
idempotent upserts and lookup-field resolution.

### Why this shape

- **Zero-latency CQN.** The Oracle callback only enqueues a ROWID and
  returns — no DB locks, no HTTP calls. The cx_Oracle listener thread
  is never held.
- **Process pool + async HTTP per worker.** Each worker is its own
  Python process running an `asyncio` event loop with `httpx.AsyncClient`
  and a bounded `Semaphore`. `FOR UPDATE SKIP LOCKED` ensures no event
  is processed twice across the pool.
- **Multi-process rate limiter.** A `multiprocessing.Manager`-proxied
  `RateLimiter` sits in the master so the per-minute caps are enforced
  *across* the pool, not per-worker.

## Setup

1. Copy `env.example` to `env`, fill in Zoho credentials and `oracle_dsn`.
2. Bring up the SQL schema (run as the schema owner — TC2025 / TC):

   ```bash
   sqlplus tc2025/tc@dreamer-laptop:1521/orcl @sql/99_drop_old.sql
   sqlplus tc2025/tc@dreamer-laptop:1521/orcl @sql/01_schema.sql
   sqlplus tc2025/tc@dreamer-laptop:1521/orcl @sql/02_triggers.sql
   sqlplus tc2025/tc@dreamer-laptop:1521/orcl @sql/03_seed_checkpoints.sql
   ```

3. Authenticate once with Zoho (writes `response.txt`):

   ```bash
   curl -X POST http://localhost:5000/api/auth     # via dashboard, or
   python -c "from zoho.auth import ZohoAuth; ZohoAuth().get_access_token(force_refresh=True)"
   ```

## Running

### CLI (headless)

```bash
python -m worker.runner --mode realtime
python -m worker.runner --mode realtime --tables GRBR,GRCR
python -m worker.runner --mode backfill --tables GRBR
python -m worker.runner --mode both     --tables GRBR
```

### Dashboard

```bash
python dashboard/app.py
# open http://localhost:5000
```

The dashboard exposes per-table mode dropdowns (Off / Realtime /
Backfill / Both), a global toolbar, live log streaming, and backfill
row counters from `BACKFILL_CHECKPOINT`. Each non-Off mode spawns a
`runner.py` subprocess scoped to that table.

## Foreign-key integrity (auto-parent-creation)

The spec defines four parent → child relationships:

| Child   | Foreign key on child           | Parent → parent PK                  |
|---------|--------------------------------|-------------------------------------|
| CL18S  | (CL18SCP, CL18SYR, CL18S1)     | GRBR (GRBRCP, GRBRYR, BN)          |
| PS31S  | PS31S1                         | PS30S (PS30S1)                     |
| SK9S   | (SK9SCP, SK9SYR, SK9S1)        | GRBR (GRBRCP, GRBRYR, BN)          |
| SK9S   | SK9S30                         | SK9S (self-ref: parent recipient)  |

When a child INSERT/UPDATE event is processed (in **any** mode —
realtime, backfill, or both — since all paths share
`worker.delivery.deliver_upsert_async`):

1. The worker resolves each lookup field via `ZOHO_MAP`.
2. If the parent's ID is missing, the worker hydrates the parent row
   from Oracle and recursively upserts it through Zoho first.
3. Then the child's own upsert proceeds with the resolved lookup IDs.

The recursion has a hard depth cap (`parent_max_depth`, default 10)
and an in-call cycle-detection set, so a malformed self-referential
SK9S chain fails fast instead of looping. If the parent row is
missing in **Oracle itself**, the child event is marked DEAD with
`parent missing in source: <table>(<key>)` — we never fabricate parent
data.

DELETE on a child does **not** trigger parent creation; the child is
removed regardless of parent state.

## Failure handling & resume

- **Fail-fast:** any error on an event marks it `DEAD` immediately
  (no in-flight retries, no exponential backoff).
- **Resume on restart:** on every realtime worker startup, all events
  with status `INFLIGHT` (orphaned by a previous kill) and `DEAD`
  (failed in a prior run) — within the `--tables` filter — are reset
  to `NEW`. Already-`DONE` events are skipped, so re-runs never
  re-push successful rows. `ZOHO_MAP` ensures upsert is idempotent
  even if a row is processed twice across runs.
- **Backfill resume:** `BACKFILL_CHECKPOINT.last_*` advances per chunk;
  killing mid-run and restarting picks up from the last committed cursor.

## Rate limits & scaling knobs

```
realtime_max_rpm=120        # blank/'none' = unlimited; shared across the pool
backfill_max_rpm=600        # blank/'none' = unlimited
realtime_workers=4          # process pool size (blank/none = 4)
realtime_concurrency=16     # in-flight Zoho calls per worker (blank/none = 16)
backfill_concurrency=8      # in-flight Zoho calls in the single backfill process
```

The token-bucket limiter is owned by a `multiprocessing.Manager` proxy
in the master, so all N workers share the same per-minute budget. When
the budget is exhausted the worker sleeps until the rolling 60-second
window has capacity — no events are dropped.

## Files

- `sql/`  — SYNC_EVENTS, ZOHO_MAP, BACKFILL_CHECKPOINT + 8 AIUD triggers
- `mappings/tables.py` — 8 `TableSpec` declarations (oracle ↔ zoho field map + lookups)
- `zoho/auth.py` — OAuth refresh, multi-process safe (shared `response.txt`)
- `zoho/client.py` — sync `ZohoClient` + async `AsyncZohoClient` (httpx, HTTP/2)
- `zoho/lookups.py` — ZOHO_MAP query/upsert/delete helpers
- `zoho/rate_limit.py` — token-bucket limiter, Manager-proxyable for pool-wide enforcement
- `worker/master.py` — CQN owner; cheap callback + backlog scanner
- `worker/delivery.py` — row hydration, payload build, upsert/delete (shared by both modes)
- `worker/realtime.py` — CQN subscriber + SKIP-LOCKED drainer + exponential backoff
- `worker/backfill.py` — keyset pagination + per-chunk checkpoint
- `worker/runner.py` — CLI entry point
- `dashboard/app.py` — Flask + WebSocket
- `dashboard/index.html` — 8-card dashboard

## Reference

- `LocalToZoho/` — original 30% (Items + Branches via per-table `_zoho_temp` tables).
  Untouched. Different integration (Items) and out of scope for this 8-table spec.
- `AdvancedLike/` — earlier SQL design that the unified `SYNC_EVENTS` /
  `ZOHO_MAP` / `BACKFILL_CHECKPOINT` schema is derived from. Untouched.
