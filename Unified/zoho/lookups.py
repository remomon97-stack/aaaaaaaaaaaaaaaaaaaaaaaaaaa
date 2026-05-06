"""
Resolve Zoho Lookup-field values via the local ZOHO_MAP table.

Spec lookups (Branch / Filter Type / Parent Recipient) all map to a parent
record whose Zoho ID was recorded when that parent was synced. We query
ZOHO_MAP rather than calling Zoho — fast, deterministic, and works offline.
"""

from typing import Any, Dict, Optional

from mappings.tables import Lookup, TableSpec, get as get_spec


def build_parent_slots(spec: TableSpec, lookup: Lookup,
                       row: Dict[str, Any]) -> Dict[str, Any]:
    """
    Derive the parent's {k_cp, k_yr, k_n1, k_n2} from the current row.

    - For slots in `lookup.slot_from_col`, read the named Oracle column.
    - When `inherit_cp_yr=True` and the parent has CP/YR slots, copy the
      child row's CP/YR into the parent's matching slots.

    Returns a dict with all four keys present (None when not applicable).
    """
    parent = get_spec(lookup.source_table)
    slots: Dict[str, Any] = {"k_cp": None, "k_yr": None, "k_n1": None, "k_n2": None}

    if lookup.inherit_cp_yr and "k_cp" in parent.key_slots:
        slots["k_cp"] = _row_value_for_slot(spec, row, "k_cp")
    if lookup.inherit_cp_yr and "k_yr" in parent.key_slots:
        slots["k_yr"] = _row_value_for_slot(spec, row, "k_yr")

    for parent_slot, oracle_col in lookup.slot_from_col:
        slots[parent_slot] = row.get(oracle_col)

    return slots


def parent_keys_from_slots(parent: TableSpec, slots: Dict[str, Any]) -> Dict[str, Any]:
    """Invert `slot_values_from_row`: {oracle_col: value} for a parent's PK."""
    out: Dict[str, Any] = {}
    for col, slot in zip(parent.key_cols, parent.key_slots):
        out[col] = slots.get(slot)
    return out


def resolve_lookup(cur,
                   spec: TableSpec,
                   lookup: Lookup,
                   row: Dict[str, Any]) -> Optional[str]:
    """
    Return the Zoho record ID of the parent record referenced by `lookup`,
    or None if the parent has not been synced yet.
    """
    parent = get_spec(lookup.source_table)
    slots = build_parent_slots(spec, lookup, row)
    return _query_zoho_map(cur, parent.source_table, slots)


def _row_value_for_slot(spec: TableSpec, row: Dict[str, Any], slot: str):
    """Find the Oracle column on the current row that maps to `slot`."""
    for col, sl in zip(spec.key_cols, spec.key_slots):
        if sl == slot:
            return row.get(col)
    return None


def _query_zoho_map(cur, source_table: str, slots: Dict[str, Any]) -> Optional[str]:
    """
    Query ZOHO_MAP using the unique-index column set.
    Slots not provided are matched as NULL (sentinel-equivalent).
    """
    binds = {
        "src": source_table,
        "cp":  slots.get("k_cp"),
        "yr":  slots.get("k_yr"),
        "n1":  slots.get("k_n1"),
        "n2":  slots.get("k_n2"),
    }
    cur.execute(
        """
        SELECT zoho_record_id
          FROM ZOHO_MAP
         WHERE source_table = :src
           AND NVL(k_cp, -1) = NVL(:cp, -1)
           AND NVL(k_yr, -1) = NVL(:yr, -1)
           AND NVL(k_n1, -1) = NVL(:n1, -1)
           AND NVL(k_n2, -1) = NVL(:n2, -1)
           FETCH FIRST 1 ROWS ONLY
        """,
        binds,
    )
    row = cur.fetchone()
    return row[0] if row else None


def upsert_zoho_map(cur, source_table: str, key_slots: Dict[str, Any],
                    zoho_record_id: str) -> None:
    """Insert-or-update a ZOHO_MAP entry. Caller commits."""
    binds = {
        "src": source_table,
        "cp":  key_slots.get("k_cp"),
        "yr":  key_slots.get("k_yr"),
        "n1":  key_slots.get("k_n1"),
        "n2":  key_slots.get("k_n2"),
        "zid": str(zoho_record_id),
    }
    cur.execute(
        """
        MERGE INTO ZOHO_MAP t
        USING (SELECT :src AS source_table,
                      :cp  AS k_cp,
                      :yr  AS k_yr,
                      :n1  AS k_n1,
                      :n2  AS k_n2 FROM dual) s
        ON (    t.source_table = s.source_table
            AND NVL(t.k_cp, -1) = NVL(s.k_cp, -1)
            AND NVL(t.k_yr, -1) = NVL(s.k_yr, -1)
            AND NVL(t.k_n1, -1) = NVL(s.k_n1, -1)
            AND NVL(t.k_n2, -1) = NVL(s.k_n2, -1))
        WHEN MATCHED THEN UPDATE SET
              zoho_record_id = :zid,
              last_synced_at = SYSTIMESTAMP
        WHEN NOT MATCHED THEN INSERT
              (source_table, k_cp, k_yr, k_n1, k_n2, zoho_record_id)
              VALUES (:src, :cp, :yr, :n1, :n2, :zid)
        """,
        binds,
    )


def delete_zoho_map(cur, source_table: str, key_slots: Dict[str, Any]) -> None:
    """Remove a ZOHO_MAP entry after a successful Zoho DELETE."""
    binds = {
        "src": source_table,
        "cp":  key_slots.get("k_cp"),
        "yr":  key_slots.get("k_yr"),
        "n1":  key_slots.get("k_n1"),
        "n2":  key_slots.get("k_n2"),
    }
    cur.execute(
        """
        DELETE FROM ZOHO_MAP
         WHERE source_table = :src
           AND NVL(k_cp, -1) = NVL(:cp, -1)
           AND NVL(k_yr, -1) = NVL(:yr, -1)
           AND NVL(k_n1, -1) = NVL(:n1, -1)
           AND NVL(k_n2, -1) = NVL(:n2, -1)
        """,
        binds,
    )
