"""
Single source of truth for all 8 Oracle->Zoho table mappings.

Each TableSpec carries everything the realtime + backfill workers need:
    - Oracle source table + composite-key columns
    - Slot mapping into SYNC_EVENTS / ZOHO_MAP (k_cp, k_yr, k_n1, k_n2)
    - Field map: (oracle_col, zoho_field, kind)
    - Lookups: parent records resolved through ZOHO_MAP
    - Backfill ordering for keyset pagination
"""

from dataclasses import dataclass, field
from typing import List, Optional, Tuple


# Allowed key slot names in SYNC_EVENTS / ZOHO_MAP.
KEY_SLOTS = ("k_cp", "k_yr", "k_n1", "k_n2")


@dataclass
class Lookup:
    """
    Resolves a Zoho Lookup field by reading ZOHO_MAP for a parent table.

    zoho_field      : the lookup field on the current Zoho form
    source_table    : parent table name in ZOHO_MAP
    slot_from_col   : list of (parent_slot, oracle_col_on_current_row) pairs.
                      The worker reads oracle_col from the current row and
                      matches it against parent's ZOHO_MAP slot.
    inherit_cp_yr   : if True, copy the current row's CP/YR into k_cp/k_yr
                      of the lookup criteria (used when parent is keyed by
                      the same CP/YR namespace).
    """
    zoho_field: str
    source_table: str
    slot_from_col: List[Tuple[str, str]]
    inherit_cp_yr: bool = True


@dataclass
class TableSpec:
    source_table: str                  # Oracle table name (also SYNC_EVENTS.source_table)
    zoho_form: str                     # Zoho Creator form link name
    zoho_report: str                   # Zoho Creator report link name (used for U/D/lookup)
    key_cols: Tuple[str, ...]          # Oracle PK columns, in canonical order
    key_slots: Tuple[str, ...]         # Matching SYNC_EVENTS slots: subset of KEY_SLOTS
    field_map: List[Tuple[str, str, str]] = field(default_factory=list)
    # field_map entries: (oracle_col, zoho_field, kind)
    #   kind in {"number", "string", "decimal"}
    lookups: List[Lookup] = field(default_factory=list)
    backfill_order: Tuple[str, ...] = ()   # ORDER BY for keyset pagination

    def __post_init__(self):
        assert len(self.key_cols) == len(self.key_slots), (
            f"{self.source_table}: key_cols and key_slots must align"
        )
        for slot in self.key_slots:
            assert slot in KEY_SLOTS, f"{self.source_table}: bad slot {slot}"
        if not self.backfill_order:
            self.backfill_order = self.key_cols


# =====================================================================
# 1) GRBR  -> Branches_Codes
# =====================================================================
GRBR = TableSpec(
    source_table="GRBR",
    zoho_form="Branches_Codes",
    zoho_report="Branches_Codes_Report",
    key_cols=("GRBRCP", "GRBRYR", "BN"),
    key_slots=("k_cp", "k_yr", "k_n1"),
    field_map=[
        ("GRBRCP", "GRBRCP",              "number"),
        ("GRBRYR", "GRBRYR",              "number"),
        ("BN",     "Branch_Code",         "number"),
        ("GRBR2",  "Branch_Arabic_Name",  "string"),
        ("GRBR3",  "Branch_English_Name", "string"),
    ],
)

# =====================================================================
# 2) GRCR  -> Currencies_Codes
# =====================================================================
GRCR = TableSpec(
    source_table="GRCR",
    zoho_form="Currencies_Codes",
    zoho_report="Currencies_Codes_Report",
    key_cols=("GRCRCP", "GRCRYR", "CN"),
    key_slots=("k_cp", "k_yr", "k_n1"),
    field_map=[
        ("GRCRCP", "GRCRCP",                       "number"),
        ("GRCRYR", "GRCRYR",                       "number"),
        ("CN",     "Currency_Code",                "number"),
        ("GRCR2",  "Currency_Arabic_Name",         "string"),
        ("GRCR3",  "Currency_English_Name",        "string"),
        ("GRCR7",  "Arabic_Integr_Description",    "string"),
        ("GRCR8",  "Arabic_Fraction_Description",  "string"),
        ("GRCR90", "English_Integr_Description",   "string"),
        ("GRCR92", "English_Fraction_Description", "string"),
        ("GRCR6",  "Currency_Rate",                "decimal"),
    ],
)

# =====================================================================
# 3) CL18S -> Directions_Codes  (Branch lookup)
# =====================================================================
CL18S = TableSpec(
    source_table="CL18S",
    zoho_form="Directions_Codes",
    zoho_report="Directions_Codes_Report",
    key_cols=("CL18SCP", "CL18SYR", "CL18S1", "CL18S2"),
    key_slots=("k_cp", "k_yr", "k_n1", "k_n2"),
    field_map=[
        ("CL18SCP", "CL18SCP",                "number"),
        ("CL18SYR", "CL18SYR",                "number"),
        ("CL18S1",  "Dir_Branch_Code",        "number"),
        ("CL18S2",  "Direction_Code",         "number"),
        ("CL18S3",  "Direction_Arabic_Name",  "string"),
        ("CL18S4",  "Direction_English_Name", "string"),
    ],
    lookups=[
        Lookup(
            zoho_field="Dir_Branch_Name",
            source_table="GRBR",
            slot_from_col=[("k_n1", "CL18S1")],
            inherit_cp_yr=True,
        ),
    ],
)

# =====================================================================
# 4) SK16S -> Item_Status_Carton
# =====================================================================
SK16S = TableSpec(
    source_table="SK16S",
    zoho_form="Item_Status_Carton",
    zoho_report="Item_Status_Carton_Report",
    key_cols=("SK16SCP", "SK16SYR", "SK16S1"),
    key_slots=("k_cp", "k_yr", "k_n1"),
    field_map=[
        ("SK16SCP", "SK16SCP",                  "number"),
        ("SK16SYR", "SK16SYR",                  "number"),
        ("SK16S1",  "Item_Status_Code",         "number"),
        ("SK16S2",  "Item_Status_Arabic_Name",  "string"),
        ("SK16S3",  "Item_Status_English_Name", "string"),
    ],
)

# =====================================================================
# 5) PS30S -> Items_Filters_Types  (no CP/YR per spec)
# =====================================================================
PS30S = TableSpec(
    source_table="PS30S",
    zoho_form="Items_Filters_Types",
    zoho_report="Items_Filters_Types_Report",
    key_cols=("PS30S1",),
    key_slots=("k_n1",),
    field_map=[
        ("PS30S1", "Filter_Type_Code",         "number"),
        ("PS30S4", "Filter_Type_Arabic_Name",  "string"),
        ("PS30S5", "Filter_Type_English_Name", "string"),
    ],
)

# =====================================================================
# 6) PS31S -> Items_Filters_Codes  (Filter Type lookup)
# =====================================================================
PS31S = TableSpec(
    source_table="PS31S",
    zoho_form="Items_Filters_Codes",
    zoho_report="Items_Filters_Codes_Report",
    key_cols=("PS31S1", "PS31S2"),
    key_slots=("k_n1", "k_n2"),
    field_map=[
        ("PS31S1", "Filter_Type_Code_T",   "number"),
        ("PS31S2", "Filter_Code",          "number"),
        ("PS31S4", "Filter_Arabic_Name",   "string"),
        ("PS31S5", "Filter_English_Name",  "string"),
    ],
    lookups=[
        Lookup(
            zoho_field="Filter_Type_Name_T",
            source_table="PS30S",
            slot_from_col=[("k_n1", "PS31S1")],
            inherit_cp_yr=False,
        ),
    ],
)

# =====================================================================
# 7) CL5S -> Payment_Terms
# =====================================================================
CL5S = TableSpec(
    source_table="CL5S",
    zoho_form="Payment_Terms",
    zoho_report="Payment_Terms_Report",
    key_cols=("CL5SCP", "CL5SYR", "CL5S1"),
    key_slots=("k_cp", "k_yr", "k_n1"),
    field_map=[
        ("CL5SCP", "CL5SCP",               "number"),
        ("CL5SYR", "CL5SYR",               "number"),
        ("CL5S1",  "Payment_Code",         "number"),
        ("CL5S2",  "Payment_Arabic_Name",  "string"),
        ("CL5S3",  "Payment_English_Name", "string"),
    ],
)

# =====================================================================
# 8) SK9S -> Recipients_Codes  (Branch + self-referential parent lookup)
# =====================================================================
SK9S = TableSpec(
    source_table="SK9S",
    zoho_form="Recipients_Codes",
    zoho_report="Recipients_Codes_Report",
    key_cols=("SK9SCP", "SK9SYR", "SK9S1", "SK9S2"),
    key_slots=("k_cp", "k_yr", "k_n1", "k_n2"),
    field_map=[
        ("SK9SCP", "SK9SCP",                "number"),
        ("SK9SYR", "SK9SYR",                "number"),
        ("SK9S1",  "Rec_Branch_Code",       "number"),
        ("SK9S2",  "Recipient_Code",        "number"),
        ("SK9S3",  "Recipient_Arabic_Name", "string"),
        ("SK9S4",  "Recipient_English_Name","string"),
        ("SK9S30", "Parent_Recipient_Code", "number"),
        ("SK9S39", "Notes",                 "string"),
    ],
    lookups=[
        Lookup(
            zoho_field="Rec_Branch_Name",
            source_table="GRBR",
            slot_from_col=[("k_n1", "SK9S1")],
            inherit_cp_yr=True,
        ),
        # Parent recipient: same SK9S table, branch+parent_recipient_code.
        # Spec filter "Rec_Branch_Code == Input.Rec_Branch_Code" is
        # satisfied because the lookup carries the branch in k_n1.
        Lookup(
            zoho_field="Parent_Recipient_Name",
            source_table="SK9S",
            slot_from_col=[("k_n1", "SK9S1"), ("k_n2", "SK9S30")],
            inherit_cp_yr=True,
        ),
    ],
)


# Ordered list — backfill must respect parent-before-child ordering so
# ZOHO_MAP is populated before lookups try to resolve.
ALL_SPECS: List[TableSpec] = [
    GRBR,    # parent of CL18S, SK9S
    GRCR,
    SK16S,
    PS30S,   # parent of PS31S
    CL5S,
    CL18S,
    PS31S,
    SK9S,    # self-referential parent lookup; safe because per-row resolve
]

BY_NAME = {s.source_table: s for s in ALL_SPECS}


def get(name: str) -> TableSpec:
    if name not in BY_NAME:
        raise KeyError(f"Unknown source_table: {name}")
    return BY_NAME[name]
