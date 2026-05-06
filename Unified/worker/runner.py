"""
CLI entry point. Spawns:
  - realtime: 1 master process (CQN owner) + N worker processes (asyncio
              + httpx). They share a multiprocessing.Queue and a
              Manager-proxied RateLimiter.
  - backfill: 1 single-process async loop with bounded concurrency.
  - both    : both of the above in the same OS process tree.

Examples:
    python -m worker.runner --mode realtime
    python -m worker.runner --mode realtime --tables GRBR,GRCR
    python -m worker.runner --mode backfill --tables GRBR
    python -m worker.runner --mode both     --tables GRBR
"""

import argparse
import multiprocessing as mp
import os
import sys
import threading
from pathlib import Path
from typing import List

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from mappings.tables import BY_NAME                   # noqa: E402
from worker import master, realtime, backfill         # noqa: E402
from zoho.auth import env_optional_int                # noqa: E402
from zoho.rate_limit import make_limiter_manager      # noqa: E402


os.environ.setdefault("NLS_LANG", "AMERICAN_AMERICA.AR8MSWIN1256")


def _resolve_dsn() -> str:
    dsn = os.environ.get("ORACLE_DSN")
    if dsn:
        return dsn
    env_path = os.environ.get("UNIFIED_ENV", "env")
    p = Path(env_path)
    if p.exists():
        for line in p.read_text().splitlines():
            if line.startswith("oracle_dsn="):
                return line.split("=", 1)[1].strip()
    raise SystemExit("ORACLE_DSN not set (and no oracle_dsn= line in env)")


def _parse_tables(arg: str) -> List[str]:
    if not arg:
        return list(BY_NAME.keys())
    tables = [t.strip().upper() for t in arg.split(",") if t.strip()]
    for t in tables:
        if t not in BY_NAME:
            raise SystemExit(f"unknown table: {t}")
    return tables


# ---------------------------------------------------------------------
def _start_realtime_pool(dsn: str, tables: List[str]):
    """Spin up Manager + worker pool + master. Returns (procs, mgr)."""
    workers     = env_optional_int("realtime_workers")     or 4
    concurrency = env_optional_int("realtime_concurrency") or 16
    rt_rpm      = env_optional_int("realtime_max_rpm")

    mgr = make_limiter_manager()
    rt_limiter = mgr.RateLimiter(rt_rpm)

    mp_queue: mp.Queue = mp.Queue()

    procs: List[mp.Process] = []
    for i in range(workers):
        p = mp.Process(
            target=realtime.worker_main,
            args=(dsn, mp_queue, rt_limiter, tables, concurrency),
            name=f"rt-worker-{i}",
            daemon=False,
        )
        p.start()
        procs.append(p)

    print(f"[RUNNER] realtime: spawned {workers} worker(s), "
          f"concurrency={concurrency}, max_rpm={rt_rpm}", flush=True)

    return procs, mgr, mp_queue


# ---------------------------------------------------------------------
def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Oracle->Zoho unified worker")
    p.add_argument("--mode", required=True, choices=("realtime", "backfill", "both"))
    p.add_argument("--tables", default="",
                   help="Comma-separated subset; default = all 8")
    args = p.parse_args(argv)

    dsn    = _resolve_dsn()
    tables = _parse_tables(args.tables)

    bf_rpm         = env_optional_int("backfill_max_rpm")
    bf_concurrency = env_optional_int("backfill_concurrency") or 8

    print(f"[RUNNER] mode={args.mode} tables={tables} "
          f"backfill_max_rpm={bf_rpm} backfill_concurrency={bf_concurrency}",
          flush=True)

    if args.mode == "backfill":
        # Standalone manager just for the backfill limiter.
        mgr = make_limiter_manager()
        bf_limiter = mgr.RateLimiter(bf_rpm)
        try:
            backfill.run(dsn, tables, limiter=bf_limiter, concurrency=bf_concurrency)
        finally:
            mgr.shutdown()
        return 0

    if args.mode == "realtime":
        procs, mgr, _q = _start_realtime_pool(dsn, tables)
        try:
            # Master runs in this (parent) process.
            master.run(dsn, _q, tables_filter=tables)
        except KeyboardInterrupt:
            pass
        finally:
            for w in procs:
                if w.is_alive():
                    w.terminate()
            for w in procs:
                w.join(timeout=5)
            mgr.shutdown()
        return 0

    # both: realtime pool in background, backfill in main thread.
    procs, mgr, _q = _start_realtime_pool(dsn, tables)
    bf_limiter = mgr.RateLimiter(bf_rpm)

    bf_thread = threading.Thread(
        target=backfill.run,
        args=(dsn, tables),
        kwargs={"limiter": bf_limiter, "concurrency": bf_concurrency},
        daemon=True, name="backfill",
    )
    bf_thread.start()

    try:
        master.run(dsn, _q, tables_filter=tables)
    except KeyboardInterrupt:
        pass
    finally:
        for w in procs:
            if w.is_alive():
                w.terminate()
        for w in procs:
            w.join(timeout=5)
        mgr.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
