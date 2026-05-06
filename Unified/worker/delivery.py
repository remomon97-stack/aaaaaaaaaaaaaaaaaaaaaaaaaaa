"""
Shared delivery primitives used by both realtime and backfill workers.

`hydrate_row`     -- read a full row from the source table by composite key
`build_payload`   -- map Oracle row dict to Zoho field dict, resolving Lookups
`deliver_upsert`  -- insert or update a row in Zoho, maintaining ZOHO_MAP
`deliver_delete`  -- delete a row in Zoho by ZOHO_MAP-tracked id
"""

import os
from typing import Any, Dict, List, Optional, Set, Tuple

from mappings.tables import TableSpec, Lookup, get as get_spec
from zoho.client import (
    ZohoClient,
    ZohoTransientError,
    ZohoPermanentError,
    is_success,
    extract_id,
)
from zoho.lookups import (
    resolve_lookup,
    upsert_zoho_map,
    delete_zoho_map,
    _query_zoho_map,
    build_parent_slots,
    parent_keys_from_slots,
)


# Hard cap on parent-creation recursion (covers SK9S self-referential
# parent recipient chains). Env-tunable via parent_max_depth.
def _parent_max_depth() -> int:
    raw = os.environ.get("UNIFIED_PARENT_MAX_DEPTH")
    if raw and raw.strip() and raw.lower() != "none":
        try:
            return int(raw)
        except ValueError:
            pass
    try:
        from zoho.auth import env_optional_int
        v = env_optional_int("parent_max_depth")
        if v is not None:
            return v
    except Exception:
        pass
    return 10


# ---------------------------------------------------------------------
# Row hydration
# ---------------------------------------------------------------------
def hydrate_row(cur, spec: TableSpec, key_values: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """
    Fetch the live source row by composite key. Returns a column->value
    dict, or None if the row no longer exists (e.g. INSERT then DELETE
    before the worker drained).
    """
    cols = [c for (c, _z, _k) in spec.field_map]
    where = " AND ".join(f"{c} = :{c.lower()}" for c in spec.key_cols)
    sql = f"SELECT {', '.join(cols)} FROM {spec.source_table} WHERE {where}"
    binds = {c.lower(): key_values.get(c) for c in spec.key_cols}
    cur.execute(sql, binds)
    row = cur.fetchone()
    if not row:
        return None
    return dict(zip(cols, row))


def key_values_from_event(spec: TableSpec, event_row: Dict[str, Any]) -> Dict[str, Any]:
    """Translate a SYNC_EVENTS row's slot values back to oracle column names."""
    out: Dict[str, Any] = {}
    for col, slot in zip(spec.key_cols, spec.key_slots):
        out[col] = event_row.get(slot)
    return out


def slot_values_from_row(spec: TableSpec, row: Dict[str, Any]) -> Dict[str, Any]:
    """Build a {k_cp, k_yr, k_n1, k_n2} dict from a hydrated/event row."""
    out: Dict[str, Any] = {"k_cp": None, "k_yr": None, "k_n1": None, "k_n2": None}
    for col, slot in zip(spec.key_cols, spec.key_slots):
        out[slot] = row.get(col)
    return out


# ---------------------------------------------------------------------
# Payload building
# ---------------------------------------------------------------------
def _convert(value: Any, kind: str) -> Any:
    if value is None:
        return ""  # Zoho Creator generally accepts empty string for blanks
    if kind == "number":
        return value
    if kind == "decimal":
        return float(value)
    return str(value)


def build_payload(cur, spec: TableSpec, row: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str]]:
    """
    Build a Zoho payload dict from a hydrated Oracle row, resolving each
    Lookup via ZOHO_MAP. Returns (payload, missing_lookups).

    `missing_lookups` is a list of zoho_field names whose parent could not
    be resolved. The caller decides whether to skip / retry / proceed.
    """
    payload: Dict[str, Any] = {}
    for oracle_col, zoho_field, kind in spec.field_map:
        payload[zoho_field] = _convert(row.get(oracle_col), kind)

    missing: List[str] = []
    for lookup in spec.lookups:
        zid = resolve_lookup(cur, spec, lookup, row)
        if zid:
            payload[lookup.zoho_field] = zid
        else:
            missing.append(lookup.zoho_field)
    return payload, missing


# ---------------------------------------------------------------------
# Delivery (insert / update / delete)
# ---------------------------------------------------------------------
def deliver_upsert(cur,
                   client: ZohoClient,
                   spec: TableSpec,
                   row: Dict[str, Any]) -> Tuple[bool, str]:
    """
    Push a row to Zoho. Uses ZOHO_MAP to decide insert vs. update.
    Returns (ok, detail). On ok=True, ZOHO_MAP is upserted. Caller commits.
    """
    slots = slot_values_from_row(spec, row)
    payload, missing = build_payload(cur, spec, row)
    if missing:
        return False, f"unresolved lookups: {','.join(missing)}"

    zoho_id = _query_zoho_map(cur, spec.source_table, slots)

    if zoho_id:
        body = client.update(spec.zoho_report, zoho_id, payload)
        if is_success(body):
            upsert_zoho_map(cur, spec.source_table, slots, zoho_id)
            return True, f"updated {zoho_id}"
        # Maybe Zoho-side row was deleted out-of-band; fall through to insert.
        if str(body).find("invalid") < 0 and body.get("code") != 3100:
            return False, f"update failed: {body}"

    # No mapping (or lost): try a fallback criteria lookup before inserting,
    # mirroring LocalToZoho's behavior so we never duplicate.
    found = _fallback_lookup(client, spec, payload)
    if found:
        body = client.update(spec.zoho_report, found, payload)
        if is_success(body):
            upsert_zoho_map(cur, spec.source_table, slots, found)
            return True, f"updated via fallback {found}"
        return False, f"fallback update failed: {body}"

    body = client.insert(spec.zoho_form, payload)
    new_id = extract_id(body)
    if new_id:
        upsert_zoho_map(cur, spec.source_table, slots, new_id)
        return True, f"inserted {new_id}"
    return False, f"insert failed: {body}"


def deliver_delete(cur,
                   client: ZohoClient,
                   spec: TableSpec,
                   key_values: Dict[str, Any]) -> Tuple[bool, str]:
    """Delete a Zoho record by ZOHO_MAP-tracked id; remove the map entry."""
    slots = slot_values_from_row(spec, key_values)
    zoho_id = _query_zoho_map(cur, spec.source_table, slots)
    if not zoho_id:
        return True, "no zoho_id; nothing to delete"
    body = client.delete(spec.zoho_report, zoho_id)
    if is_success(body):
        delete_zoho_map(cur, spec.source_table, slots)
        return True, f"deleted {zoho_id}"
    return False, f"delete failed: {body}"


# ---------------------------------------------------------------------
# Internal: fallback criteria lookup (only used when ZOHO_MAP is empty)
# ---------------------------------------------------------------------
def _fallback_lookup(client: ZohoClient, spec: TableSpec,
                     payload: Dict[str, Any]) -> Optional[str]:
    """
    Build a criteria string from this table's key fields and search Zoho.
    Avoids duplicates if a previous run lost ZOHO_MAP but the row exists.
    """
    parts = _fallback_criteria(spec, payload)
    if not parts:
        return None
    criteria = " && ".join(parts)
    try:
        records = client.lookup(spec.zoho_report, criteria, max_records=1)
    except (ZohoTransientError, ZohoPermanentError):
        return None
    if records:
        return records[0].get("ID")
    return None


def _fallback_criteria(spec: TableSpec, payload: Dict[str, Any]) -> List[str]:
    parts: List[str] = []
    for oracle_col, zoho_field, kind in spec.field_map:
        if oracle_col not in spec.key_cols:
            continue
        value = payload.get(zoho_field)
        if value in ("", None):
            continue
        if kind in ("number", "decimal"):
            parts.append(f"{zoho_field} == {value}")
        else:
            parts.append(f'{zoho_field} == "{value}"')
    return parts


# =====================================================================
# Async variants — same semantics, await HTTP calls. DB calls stay sync
# (cx_Oracle is synchronous; PK lookups are sub-ms so blocking the loop
# briefly is acceptable).
# =====================================================================
async def deliver_upsert_async(cur, async_client, spec: TableSpec,
                               row: Dict[str, Any],
                               resolving: Optional[Set[Tuple]] = None,
                               depth: int = 0) -> Tuple[bool, str]:
    """
    Insert or update `row` in Zoho. If a lookup parent is missing from
    `ZOHO_MAP`, the parent is hydrated from Oracle and recursively
    upserted first (foreign-key integrity). Cycles and excessive depth
    fail-fast with a clear message.
    """
    slots = slot_values_from_row(spec, row)

    # Build static fields first.
    payload: Dict[str, Any] = {}
    for oracle_col, zoho_field, kind in spec.field_map:
        payload[zoho_field] = _convert(row.get(oracle_col), kind)

    # Resolve every lookup, creating the parent in Zoho on demand.
    for lookup in spec.lookups:
        parent_zid, detail = await ensure_parent_async(
            cur, async_client, spec, lookup, row,
            resolving=resolving, depth=depth,
        )
        if parent_zid is None:
            return False, detail
        payload[lookup.zoho_field] = parent_zid

    zoho_id = _query_zoho_map(cur, spec.source_table, slots)

    if zoho_id:
        body = await async_client.update(spec.zoho_report, zoho_id, payload)
        if is_success(body):
            upsert_zoho_map(cur, spec.source_table, slots, zoho_id)
            return True, f"updated {zoho_id}"
        if body.get("code") != 3100:
            return False, f"update failed: {body}"

    found = await _fallback_lookup_async(async_client, spec, payload)
    if found:
        body = await async_client.update(spec.zoho_report, found, payload)
        if is_success(body):
            upsert_zoho_map(cur, spec.source_table, slots, found)
            return True, f"updated via fallback {found}"
        return False, f"fallback update failed: {body}"

    body = await async_client.insert(spec.zoho_form, payload)
    new_id = extract_id(body)
    if new_id:
        upsert_zoho_map(cur, spec.source_table, slots, new_id)
        return True, f"inserted {new_id}"
    return False, f"insert failed: {body}"


async def deliver_delete_async(cur, async_client, spec: TableSpec,
                               key_values: Dict[str, Any]) -> Tuple[bool, str]:
    slots = slot_values_from_row(spec, key_values)
    zoho_id = _query_zoho_map(cur, spec.source_table, slots)
    if not zoho_id:
        return True, "no zoho_id; nothing to delete"
    body = await async_client.delete(spec.zoho_report, zoho_id)
    if is_success(body):
        delete_zoho_map(cur, spec.source_table, slots)
        return True, f"deleted {zoho_id}"
    return False, f"delete failed: {body}"


async def _fallback_lookup_async(async_client, spec: TableSpec,
                                 payload: Dict[str, Any]) -> Optional[str]:
    parts = _fallback_criteria(spec, payload)
    if not parts:
        return None
    criteria = " && ".join(parts)
    try:
        records = await async_client.lookup(spec.zoho_report, criteria, max_records=1)
    except (ZohoTransientError, ZohoPermanentError):
        return None
    if records:
        return records[0].get("ID")
    return None


# =====================================================================
# Foreign-key integrity: ensure parent exists in Zoho before child upsert.
# =====================================================================
async def ensure_parent_async(cur, async_client,
                              spec: TableSpec,
                              lookup: Lookup,
                              row: Dict[str, Any],
                              resolving: Optional[Set[Tuple]] = None,
                              depth: int = 0
                              ) -> Tuple[Optional[str], str]:
    """
    Return (parent_zoho_id, detail). If the parent already has a
    ZOHO_MAP entry, return its id. Otherwise hydrate the parent row
    from Oracle and recursively upsert it. Returns (None, reason) on
    any failure (parent missing in source DB, recursion limit, cycle,
    upstream Zoho error).
    """
    parent = get_spec(lookup.source_table)
    parent_slots = build_parent_slots(spec, lookup, row)

    # Already mapped?
    zid = _query_zoho_map(cur, parent.source_table, parent_slots)
    if zid:
        return zid, "cached"

    # Recursion guard.
    if depth >= _parent_max_depth():
        return None, (f"parent depth limit ({depth}) at "
                      f"{parent.source_table}{tuple(parent_slots.values())}")

    # Cycle guard.
    key = (parent.source_table,
           parent_slots.get("k_cp"), parent_slots.get("k_yr"),
           parent_slots.get("k_n1"), parent_slots.get("k_n2"))
    resolving = resolving or set()
    if key in resolving:
        return None, f"parent cycle at {key}"
    next_resolving = resolving | {key}

    # Hydrate parent row from Oracle.
    parent_keys = parent_keys_from_slots(parent, parent_slots)
    parent_row = hydrate_row(cur, parent, parent_keys)
    if parent_row is None:
        return None, (f"parent missing in source: "
                      f"{parent.source_table}{tuple(parent_keys.values())}")

    # Make sure the key columns are also visible to build_payload's
    # static-field loop (hydrate_row already returns them since they're
    # in field_map; this is a defensive merge).
    for k, v in parent_keys.items():
        parent_row.setdefault(k, v)

    ok, detail = await deliver_upsert_async(
        cur, async_client, parent, parent_row,
        resolving=next_resolving, depth=depth + 1,
    )
    if not ok:
        return None, f"parent upsert failed ({parent.source_table}): {detail}"

    new_zid = _query_zoho_map(cur, parent.source_table, parent_slots)
    if new_zid:
        return new_zid, f"created parent {parent.source_table}/{new_zid}"
    return None, f"parent {parent.source_table} upsert returned no id"
