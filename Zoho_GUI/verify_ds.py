#!/usr/bin/env python3
"""
verify_ds.py
============
Cross-checks a Zoho Creator .ds file against Unified/mappings/tables.py.

Read-only. Imports tables.py for ground truth, parses Carton.ds with
regex (Zoho .ds is a custom DSL with no public parser). Reports per-form:

    [OK]    form Branches_Codes
    [FAIL]  form Recipients_Codes — missing field: Parent_Recipient_Name

Exit codes:
    0 — every form / field / report from tables.py is present and the
        kind→.ds-type mapping matches.
    1 — at least one mismatch.
    2 — usage error / file missing.

Usage:
    python3 verify_ds.py
    python3 verify_ds.py --ds path/to/Other.ds
"""
from __future__ import annotations

import argparse
import importlib.util
import re
import sys
from pathlib import Path
from typing import Dict, List, Set, Tuple


ROOT       = Path(__file__).resolve().parent.parent
TABLES_PY  = ROOT / "Unified" / "mappings" / "tables.py"
DEFAULT_DS = ROOT / "Zoho_GUI" / "Carton.ds"

# kind -> set of acceptable .ds type tokens
KIND_TO_DS_TYPES: Dict[str, Set[str]] = {
    "number":  {"number"},
    "string":  {"text", "textarea", "string"},
    "decimal": {"decimal", "currency", "percent"},
}


# --------------------------------------------------------------------- #
# Load tables.py without triggering its imports of Unified.zoho.* etc. #
# --------------------------------------------------------------------- #
def load_specs():
    spec = importlib.util.spec_from_file_location("tables", TABLES_PY)
    if spec is None or spec.loader is None:
        sys.exit(f"[error] cannot load {TABLES_PY}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.ALL_SPECS


# --------------------------------------------------------------------- #
# Tiny .ds parser                                                       #
# --------------------------------------------------------------------- #
FORM_RE   = re.compile(r"^\s*form\s+([A-Za-z_]\w*)\s*$", re.M)
REPORT_RE = re.compile(r"^\s*list\s+([A-Za-z_]\w*)\s*$", re.M)
FIELD_RE  = re.compile(
    r"^\s*([A-Za-z_]\w*)\s*\(\s*\n"          # field_name (
    r"(?:[^()]*?)"                            # any non-paren content
    r"type\s*=\s*([A-Za-z_]+)"                # type = X
    r"(?:[^()]*?)"
    r"\)\s*$",
    re.M | re.S,
)


def parse_ds(path: Path) -> Tuple[Dict[str, Dict[str, str]], Set[str]]:
    """
    Returns:
        forms: { form_link_name -> { field_link_name -> ds_type } }
        reports: { report_link_name }
    """
    text = path.read_text(encoding="utf-8")

    # Find every "form X" header and its body { ... }
    forms: Dict[str, Dict[str, str]] = {}
    for m in FORM_RE.finditer(text):
        form_name = m.group(1)
        body_start = text.find("{", m.end())
        if body_start < 0:
            continue
        depth = 1
        i = body_start + 1
        while i < len(text) and depth > 0:
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
            i += 1
        body = text[body_start + 1:i - 1]
        fields: Dict[str, str] = {}
        for fm in FIELD_RE.finditer(body):
            fname, ftype = fm.group(1), fm.group(2)
            # Skip the special "Section" placeholder
            if ftype == "section":
                continue
            fields[fname] = ftype
        forms[form_name] = fields

    reports: Set[str] = {m.group(1) for m in REPORT_RE.finditer(text)}
    return forms, reports


# --------------------------------------------------------------------- #
# Validation                                                            #
# --------------------------------------------------------------------- #
def validate(specs, ds_forms, ds_reports) -> List[str]:
    errors: List[str] = []
    for spec in specs:
        ftag = f"form {spec.zoho_form}"
        if spec.zoho_form not in ds_forms:
            errors.append(f"[MISS] {ftag} — form not found in .ds")
            continue

        ds_fields = ds_forms[spec.zoho_form]
        # Required fields from field_map (kind-typed)
        for ora, zfield, kind in spec.field_map:
            if zfield not in ds_fields:
                errors.append(f"[MISS] {ftag} — missing field {zfield} (kind={kind})")
                continue
            if ds_fields[zfield] not in KIND_TO_DS_TYPES.get(kind, set()):
                errors.append(
                    f"[TYPE] {ftag} — field {zfield} has type "
                    f"'{ds_fields[zfield]}', expected one of "
                    f"{sorted(KIND_TO_DS_TYPES.get(kind, set()))}"
                )
        # Lookups
        for lk in spec.lookups:
            if lk.zoho_field not in ds_fields:
                errors.append(f"[MISS] {ftag} — missing lookup {lk.zoho_field} -> {lk.source_table}")
                continue
            if ds_fields[lk.zoho_field] != "list":
                errors.append(
                    f"[TYPE] {ftag} — lookup {lk.zoho_field} is "
                    f"'{ds_fields[lk.zoho_field]}', expected 'list'"
                )
        # Report
        if spec.zoho_report not in ds_reports:
            errors.append(f"[MISS] report {spec.zoho_report} — not found in .ds")
    return errors


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ds", type=Path, default=DEFAULT_DS,
                    help="path to .ds file (default: Zoho_GUI/Carton.ds)")
    args = ap.parse_args()

    if not TABLES_PY.exists():
        print(f"[error] missing tables.py at {TABLES_PY}", file=sys.stderr)
        return 2
    if not args.ds.exists():
        print(f"[error] missing .ds at {args.ds}", file=sys.stderr)
        return 2

    specs = load_specs()
    forms, reports = parse_ds(args.ds)

    print(f"[info] tables.py: {len(specs)} specs")
    print(f"[info] {args.ds.name}: {len(forms)} forms, {len(reports)} reports")
    for name in sorted(forms):
        print(f"        - form {name}: {len(forms[name])} fields")

    errors = validate(specs, forms, reports)
    if not errors:
        print("\n[OK] every spec in tables.py is satisfied by the .ds")
        return 0

    print(f"\n[FAIL] {len(errors)} contract violation(s):")
    for e in errors:
        print("  " + e)
    return 1


if __name__ == "__main__":
    sys.exit(main())
