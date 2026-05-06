# Plan: Complete the Zoho Creator GUI for the Oracle → Zoho Integration

## 1. Context

The user is building a Zoho Creator application called **Carton** that receives data pushed from an Oracle database by a Python service in [Unified/](Unified/). They report the Zoho GUI (a `.ds` Deluge Schema export) is **~50% complete**. The single existing artifact, [Zoho_GUI/Oracle_to_Zoho_Creator_Integration-production (1).ds](Zoho_GUI/Oracle_to_Zoho_Creator_Integration-production%20%281%29.ds), is **structurally** complete (8 forms, 8 reports, dashboard, blueprints, menu, share roles, customize blocks — 2 872 lines) but the **contract** with the read-only backend is **wrong**. That broken contract is the actual missing 50%.

**Hard constraints:**
- The backend in [Unified/](Unified/) is **read-only**. Source-of-truth contract lives in [Unified/mappings/tables.py](Unified/mappings/tables.py).
- I may only **read** files in `Unified/` (no edits, no deletes).
- "All coding and all testing code" must be embedded **inside this plan file**.

**Outcome:** a single replacement `.ds` file that, when imported into Zoho Creator, exposes form / report / field link names that match `tables.py` exactly, plus a Python verifier and an Oracle SQL fixture for end‑to‑end testing.

---

## 2. Backend Contract Recap (read-only source of truth)

From [Unified/mappings/tables.py](Unified/mappings/tables.py) and [Unified/zoho/client.py](Unified/zoho/client.py):

| Oracle | Zoho Form (link name) | Zoho Report (link name) | Field link names (in this exact case) |
|---|---|---|---|
| GRBR | `Branches_Codes` | `Branches_Codes_Report` | `GRBRCP`, `GRBRYR`, `Branch_Code`, `Branch_Arabic_Name`, `Branch_English_Name` |
| GRCR | `Currencies_Codes` | `Currencies_Codes_Report` | `GRCRCP`, `GRCRYR`, `Currency_Code`, `Currency_Arabic_Name`, `Currency_English_Name`, `Arabic_Integr_Description`, `Arabic_Fraction_Description`, `English_Integr_Description`, `English_Fraction_Description`, `Currency_Rate` |
| CL18S | `Directions_Codes` | `Directions_Codes_Report` | `CL18SCP`, `CL18SYR`, `Dir_Branch_Code`, `Dir_Branch_Name` (lookup → `Branches_Codes`), `Direction_Code`, `Direction_Arabic_Name`, `Direction_English_Name` |
| SK16S | `Item_Status_Carton` | `Item_Status_Carton_Report` | `SK16SCP`, `SK16SYR`, `Item_Status_Code`, `Item_Status_Arabic_Name`, `Item_Status_English_Name` |
| PS30S | `Items_Filters_Types` | `Items_Filters_Types_Report` | `Filter_Type_Code` *(must be **number**, not autonumber — backend pushes the Oracle value)*, `Filter_Type_Arabic_Name`, `Filter_Type_English_Name` |
| PS31S | `Items_Filters_Codes` | `Items_Filters_Codes_Report` | `Filter_Type_Code_T`, `Filter_Type_Name_T` (lookup → `Items_Filters_Types`), `Filter_Code`, `Filter_Arabic_Name`, `Filter_English_Name` |
| CL5S | `Payment_Terms` | `Payment_Terms_Report` | `CL5SCP`, `CL5SYR`, `Payment_Code`, `Payment_Arabic_Name`, `Payment_English_Name` |
| SK9S | `Recipients_Codes` | `Recipients_Codes_Report` | `SK9SCP`, `SK9SYR`, `Rec_Branch_Code`, `Rec_Branch_Name` (lookup → `Branches_Codes`), `Recipient_Code`, `Recipient_Arabic_Name`, `Recipient_English_Name`, `Parent_Recipient_Code`, `Parent_Recipient_Name` (lookup → `Recipients_Codes`, **self-ref**), `Notes` |

**Type → `.ds` mapping** ([Unified/mappings/tables.py:48-49](Unified/mappings/tables.py#L48-L49) + [Unified/worker/delivery.py:89-96](Unified/worker/delivery.py#L89-L96)):
- `kind = "number"` → `type = number`, `maxchar = 19`
- `kind = "string"` → `type = text` (single line)
- `kind = "decimal"` → `type = decimal`, `maxchar = 16`
- Lookup → `type = list`, `values = <ParentForm>.ID`, `displayformat = [<English_Name>]`

**REST endpoints** ([Unified/zoho/client.py:79-90](Unified/zoho/client.py#L79-L90)):
- INSERT: `POST {ZOHO_BASE_URL}/form/<form_link_name>`
- UPDATE: `PATCH {ZOHO_BASE_URL}/report/<report_link_name>/<record_id>`
- DELETE: `DELETE {ZOHO_BASE_URL}/report/<report_link_name>/<record_id>`

`ZOHO_BASE_URL = https://creator.zoho.com/api/v2/{ZOHO_OWNER}/{ZOHO_APP}` ([Unified/zoho/client.py:20-25](Unified/zoho/client.py#L20-L25)).

---

## 3. Why the Existing `.ds` is Only "50%": Concrete Contract Gaps

Verified by reading [Zoho_GUI/Oracle_to_Zoho_Creator_Integration-production (1).ds](Zoho_GUI/Oracle_to_Zoho_Creator_Integration-production%20%281%29.ds) lines 1‑805 directly and the rest via Explore agent.

| # | Gap | Effect |
|---|---|---|
| 1 | All 8 form link names lowercase (`branches_codes`, …) — backend hits `/form/Branches_Codes` | Every backend INSERT 404s |
| 2 | All 8 report link names lowercase form prefix (`branches_codes_Report`, …) | Every backend UPDATE / DELETE 404s |
| 3 | Every data field is lowercase (`branch_code`, `currency_rate`, `direction_arabic_name`, …) | Every payload key is rejected; rows insert with all-empty fields |
| 4 | **CP / YR composite-key fields are entirely missing** from every form: `GRBRCP`, `GRBRYR`, `GRCRCP`, `GRCRYR`, `CL18SCP`, `CL18SYR`, `SK16SCP`, `SK16SYR`, `CL5SCP`, `CL5SYR`, `SK9SCP`, `SK9SYR` | Backend payloads include these keys; Zoho rejects unknown fields, dropping rows or 4xxing |
| 5 | `Branches_Codes` has an extraneous orphan `branch_name` field (line 50) used nowhere by backend | Backend never sets it → always empty; clutters report |
| 6 | `Directions_Codes` field `branch_code` should be `Dir_Branch_Code` (per `tables.py:116`); lookup `branch_name` should be `Dir_Branch_Name` | Breaks lookup resolution |
| 7 | `Items_Filters_Types.filter_type_code` is `type = autonumber, start index = 1` (line 462-470) | Backend pushes Oracle `PS30S1` value; autonumber overrides it → key drift between Oracle and Zoho |
| 8 | `Items_Filters_Codes` is missing the standalone `Filter_Type_Code_T` field (only the lookup `filter_type_name_t` exists) | Backend posts `Filter_Type_Code_T` → field unknown |
| 9 | `Items_Filters_Codes` has an extraneous half-defined `SubForm` grid (line 412-419) referencing `items_filters_types.ID` with no inner fields | Schema-noise; may break import |
| 10 | `Recipients_Codes.parent_recipient_name` is `type = text` (line 655-661) | Should be a self-referential Lookup → `Recipients_Codes`. Backend posts a Zoho record ID into a text field, which Zoho will silently coerce to a string and the Lookup contract is broken |
| 11 | `Recipients_Codes.branch_code` should be `Rec_Branch_Code`; lookup `branch_name` should be `Rec_Branch_Name` (per `tables.py:220, 229`) | Breaks lookup resolution |
| 12 | Currency fields `arabic_integer_description` / `english_integer_description` should be `Arabic_Integr_Description` / `English_Integr_Description` — backend literally has the abbreviation `Integr` (no "e") in `tables.py:96, 98` | A "fix it to Integer" reflex breaks the contract |
| 13 | Dashboard ZML (line 809) hard-codes 11 lowercase form/field references (`thisapp.currencies_codes.currency_rate.avg`, `linkName = 'directions_codes_Report'`, `xfield = 'currency_arabic_name'`, etc.) | Dashboard widgets render empty after rename |
| 14 | Report `detailview` related-record datablocks (lines 1917, 2024, 2123) reference `related field = branch_name` / `filter_type_name_t` | Stale references → import failure or empty related panels |
| 15 | Workflow blueprint forms reference `form = branches_codes` / `form = recipients_codes` (lines 827, 1112) | Blueprint binding fails after form rename |
| 16 | Share / permissions block (lines 1377-1796) references modules and reports by lowercase names | Permission rules don't bind |
| 17 | Menu sections (lines 2577-2696) reference forms / reports by lowercase names | Menu items don't open after rename |
| 18 | Customize blocks (desktop + tablet, lines 2751-2851) reference `form xxx` lowercase | Layout settings don't apply |
| 19 | The `application "Oracle to Zoho Creator Integration"` declaration normalizes to a slug different from `carton` | Backend default `ZOHO_APP=carton` won't reach the imported app — operator must override the env var |

**Decisions baked into this plan** (driven by the Plan-agent critique):
- Keep the application's display name as `Oracle to Zoho Creator Integration`. Operator overrides `ZOHO_APP` env var to whatever Zoho normalises the link name to. (Avoids forcing a confusingly-named "carton" app; the env-var hook already exists.)
- Lookup `displayformat` uses the parent's English-name field (`Branch_English_Name`, `Filter_Type_English_Name`, `Recipient_English_Name`). Backend uses record IDs anyway, so the picker text is purely UX — readable beats numeric.
- Add `Item_Status_Carton` to the share blocks (existing .ds has a gap; no harm in fixing).
- Preserve `Notes` as single-line `text` (matches existing; backend doesn't care).
- Drop the orphan `branch_name` field on `Branches_Codes` and the half-broken `SubForm` grid on `Items_Filters_Codes`.
- Convert `parent_recipient_name` to a self-ref Lookup. Do **not** add a Zoho criteria filter on it — backend doesn't need it; the GUI gap is documented as a known UX limitation.

---

## 4. Strategy

**Single‑shot replacement** of the `.ds` file. Output goes to a new path so the original is preserved as a fallback:

- New: [Zoho_GUI/Carton.ds](Zoho_GUI/Carton.ds) — complete, contract-aligned, importable.
- Keep: [Zoho_GUI/Oracle_to_Zoho_Creator_Integration-production (1).ds](Zoho_GUI/Oracle_to_Zoho_Creator_Integration-production%20%281%29.ds) — the original, untouched, for reference / rollback.

The replacement is a **focused, lean** rewrite. It preserves the spirit of the original (dashboard, blueprints, all 8 forms+reports, menu, customize, share roles) but in a much more compact form (≈700 lines vs 2 872) by relying on Zoho Creator's auto-generated `quickview` / `detailview` layouts instead of inlining 700 lines of cosmetic layout markup. Net benefit: trivially auditable, contract-perfect.

**Two test deliverables**, also embedded in this plan, are written alongside:
- [Zoho_GUI/verify_ds.py](Zoho_GUI/verify_ds.py) — read-only Python that parses [Unified/mappings/tables.py](Unified/mappings/tables.py) and the new `.ds` and asserts every field / form / report link name matches.
- [Zoho_GUI/tests/sample_data.sql](Zoho_GUI/tests/sample_data.sql) — Oracle SQL fixture: parent-first inserts that exercise every form, every lookup, an UPDATE, a DELETE, an Arabic-text row, a NULL decimal, and a self-referential parent-recipient chain (root + child + dangling-parent edge case).

---

## 5. Files Affected

**Create (write):**
- [Zoho_GUI/Carton.ds](Zoho_GUI/Carton.ds)
- [Zoho_GUI/verify_ds.py](Zoho_GUI/verify_ds.py)
- [Zoho_GUI/tests/sample_data.sql](Zoho_GUI/tests/sample_data.sql)

**Read-only (referenced for contract):**
- [Unified/mappings/tables.py](Unified/mappings/tables.py)
- [Unified/zoho/client.py](Unified/zoho/client.py)
- [Unified/worker/delivery.py](Unified/worker/delivery.py)
- [Unified/sql/01_schema.sql](Unified/sql/01_schema.sql) and [02_triggers.sql](Unified/sql/02_triggers.sql)
- [Unified/env.example](Unified/env.example)

**Untouched:**
- The original `.ds` stays in place for rollback.
- Everything in `Unified/` (per the user's hard constraint).

---

## 6. Inline Deliverable A — `Zoho_GUI/Carton.ds`

The full new `.ds` file. Drop in to Zoho Creator via *Settings → Import → Import as a new application* (or *Replace existing application* into the existing `carton` app).

```deluge
/*
 * Author       : alpha1.abdullah771
 * Generated on : 07-May-2026
 * Version      : 2.0
 *
 * Contract source of truth: Unified/mappings/tables.py
 * Field / form / report link names MUST stay PascalCase exactly as below;
 * any rename must be mirrored in Unified/mappings/tables.py first.
 */
application "Oracle to Zoho Creator Integration"
{
    date format = "dd-MMM-yyyy"
    time zone  = "America/Los_Angeles"
    time format = "24-hr"

    forms
    {
        /* ===========================================================
         * 1) Branches_Codes  <-  GRBR
         * =========================================================== */
        form Branches_Codes
        {
            displayname = "Branches Codes"
            success message = "Branch saved."
            Section
            (
                type = section
                row = 1
                column = 0
                width = medium
            )
            GRBRCP
            (
                type = number
                displayname = "Company Code"
                maxchar = 19
                row = 1
                column = 1
                width = medium
            )
            GRBRYR
            (
                type = number
                displayname = "Year"
                maxchar = 19
                row = 1
                column = 1
                width = medium
            )
            Branch_Code
            (
                type = number
                displayname = "Branch Code"
                maxchar = 19
                row = 1
                column = 1
                width = medium
            )
            Branch_Arabic_Name
            (
                type = text
                displayname = "Branch Arabic Name"
                row = 1
                column = 1
                width = medium
            )
            Branch_English_Name
            (
                type = text
                displayname = "Branch English Name"
                row = 1
                column = 1
                width = medium
            )
            actions
            {
                on add
                {
                    submit ( type = submit  displayname = "Submit" )
                    reset  ( type = reset   displayname = "Reset"  )
                }
                on edit
                {
                    update ( type = submit  displayname = "Update" )
                    cancel ( type = cancel  displayname = "Cancel" )
                }
            }
            blueprint components
            {
                stages = {"Branch Record Created","Branch Record Active","Branch Record Inactive"}
            }
        }

        /* ===========================================================
         * 2) Currencies_Codes  <-  GRCR
         * NOTE the backend literally has Arabic_Integr_Description and
         * English_Integr_Description (no "e") — preserved verbatim.
         * =========================================================== */
        form Currencies_Codes
        {
            displayname = "Currencies Codes"
            success message = "Currency saved."
            Section
            (
                type = section
                row = 1
                column = 0
                width = medium
            )
            GRCRCP
            (
                type = number
                displayname = "Company Code"
                maxchar = 19
                row = 1
                column = 1
                width = medium
            )
            GRCRYR
            (
                type = number
                displayname = "Year"
                maxchar = 19
                row = 1
                column = 1
                width = medium
            )
            Currency_Code
            (
                type = number
                displayname = "Currency Code"
                maxchar = 19
                row = 1
                column = 1
                width = medium
            )
            Currency_Arabic_Name
            (
                type = text
                displayname = "Currency Arabic Name"
                row = 1
                column = 1
                width = medium
            )
            Currency_English_Name
            (
                type = text
                displayname = "Currency English Name"
                row = 1
                column = 1
                width = medium
            )
            Arabic_Integr_Description
            (
                type = text
                displayname = "Arabic Integer Description"
                row = 1
                column = 1
                width = medium
            )
            Arabic_Fraction_Description
            (
                type = text
                displayname = "Arabic Fraction Description"
                row = 1
                column = 1
                width = medium
            )
            English_Integr_Description
            (
                type = text
                displayname = "English Integer Description"
                row = 1
                column = 1
                width = medium
            )
            English_Fraction_Description
            (
                type = text
                displayname = "English Fraction Description"
                row = 1
                column = 1
                width = medium
            )
            Currency_Rate
            (
                type = decimal
                displayname = "Currency Rate"
                maxchar = 16
                row = 1
                column = 1
                width = medium
            )
            actions
            {
                on add
                {
                    submit ( type = submit  displayname = "Submit" )
                    reset  ( type = reset   displayname = "Reset"  )
                }
                on edit
                {
                    update ( type = submit  displayname = "Update" )
                    cancel ( type = cancel  displayname = "Cancel" )
                }
            }
        }

        /* ===========================================================
         * 3) Directions_Codes  <-  CL18S   (Branch lookup)
         * =========================================================== */
        form Directions_Codes
        {
            displayname = "Directions Codes"
            success message = "Direction saved."
            Section
            (
                type = section
                row = 1
                column = 0
                width = medium
            )
            CL18SCP
            (
                type = number
                displayname = "Company Code"
                maxchar = 19
                row = 1
                column = 1
                width = medium
            )
            CL18SYR
            (
                type = number
                displayname = "Year"
                maxchar = 19
                row = 1
                column = 1
                width = medium
            )
            Dir_Branch_Code
            (
                type = number
                displayname = "Branch Code"
                maxchar = 19
                row = 1
                column = 1
                width = medium
            )
            Dir_Branch_Name
            (
                type = list
                displayname = "Branch Name"
                values  = Branches_Codes.ID
                displayformat = [Branch_English_Name]
                allow new entries
                [
                    displayname = "Add New"
                ]
                sortorder = ascending
                height = 13px
                row = 1
                column = 1
                width = medium
            )
            Direction_Code
            (
                type = number
                displayname = "Direction Code"
                maxchar = 19
                row = 1
                column = 1
                width = medium
            )
            Direction_Arabic_Name
            (
                type = text
                displayname = "Direction Arabic Name"
                row = 1
                column = 1
                width = medium
            )
            Direction_English_Name
            (
                type = text
                displayname = "Direction English Name"
                row = 1
                column = 1
                width = medium
            )
            actions
            {
                on add
                {
                    submit ( type = submit  displayname = "Submit" )
                    reset  ( type = reset   displayname = "Reset"  )
                }
                on edit
                {
                    update ( type = submit  displayname = "Update" )
                    cancel ( type = cancel  displayname = "Cancel" )
                }
            }
        }

        /* ===========================================================
         * 4) Item_Status_Carton  <-  SK16S
         * =========================================================== */
        form Item_Status_Carton
        {
            displayname = "Item Status Carton"
            success message = "Item status saved."
            Section
            (
                type = section
                row = 1
                column = 0
                width = medium
            )
            SK16SCP
            (
                type = number
                displayname = "Company Code"
                maxchar = 19
                row = 1
                column = 1
                width = medium
            )
            SK16SYR
            (
                type = number
                displayname = "Year"
                maxchar = 19
                row = 1
                column = 1
                width = medium
            )
            Item_Status_Code
            (
                type = number
                displayname = "Item Status Code"
                maxchar = 19
                row = 1
                column = 1
                width = medium
            )
            Item_Status_Arabic_Name
            (
                type = text
                displayname = "Item Status Arabic Name"
                row = 1
                column = 1
                width = medium
            )
            Item_Status_English_Name
            (
                type = text
                displayname = "Item Status English Name"
                row = 1
                column = 1
                width = medium
            )
            actions
            {
                on add
                {
                    submit ( type = submit  displayname = "Submit" )
                    reset  ( type = reset   displayname = "Reset"  )
                }
                on edit
                {
                    update ( type = submit  displayname = "Update" )
                    cancel ( type = cancel  displayname = "Cancel" )
                }
            }
        }

        /* ===========================================================
         * 5) Items_Filters_Types  <-  PS30S    (no CP / YR)
         *    Filter_Type_Code MUST be number (NOT autonumber) —
         *    backend pushes the Oracle PS30S1 value.
         * =========================================================== */
        form Items_Filters_Types
        {
            displayname = "Items Filters Types"
            success message = "Filter type saved."
            Section
            (
                type = section
                row = 1
                column = 0
                width = medium
            )
            Filter_Type_Code
            (
                type = number
                displayname = "Filter Type Code"
                maxchar = 19
                row = 1
                column = 1
                width = medium
            )
            Filter_Type_Arabic_Name
            (
                type = text
                displayname = "Filter Type Arabic Name"
                row = 1
                column = 1
                width = medium
            )
            Filter_Type_English_Name
            (
                type = text
                displayname = "Filter Type English Name"
                row = 1
                column = 1
                width = medium
            )
            actions
            {
                on add
                {
                    submit ( type = submit  displayname = "Submit" )
                    reset  ( type = reset   displayname = "Reset"  )
                }
                on edit
                {
                    update ( type = submit  displayname = "Update" )
                    cancel ( type = cancel  displayname = "Cancel" )
                }
            }
        }

        /* ===========================================================
         * 6) Items_Filters_Codes  <-  PS31S    (Filter Type lookup)
         *    Standalone Filter_Type_Code_T (number) MUST exist next
         *    to the lookup Filter_Type_Name_T.
         * =========================================================== */
        form Items_Filters_Codes
        {
            displayname = "Items Filters Codes"
            success message = "Filter saved."
            Section
            (
                type = section
                row = 1
                column = 0
                width = medium
            )
            Filter_Type_Code_T
            (
                type = number
                displayname = "Filter Type Code"
                maxchar = 19
                row = 1
                column = 1
                width = medium
            )
            Filter_Type_Name_T
            (
                type = list
                displayname = "Filter Type Name"
                values  = Items_Filters_Types.ID
                displayformat = [Filter_Type_English_Name]
                allow new entries
                [
                    displayname = "Add New"
                ]
                sortorder = ascending
                height = 13px
                row = 1
                column = 1
                width = medium
            )
            Filter_Code
            (
                type = number
                displayname = "Filter Code"
                maxchar = 19
                row = 1
                column = 1
                width = medium
            )
            Filter_Arabic_Name
            (
                type = text
                displayname = "Filter Arabic Name"
                row = 1
                column = 1
                width = medium
            )
            Filter_English_Name
            (
                type = text
                displayname = "Filter English Name"
                row = 1
                column = 1
                width = medium
            )
            actions
            {
                on add
                {
                    submit ( type = submit  displayname = "Submit" )
                    reset  ( type = reset   displayname = "Reset"  )
                }
                on edit
                {
                    update ( type = submit  displayname = "Update" )
                    cancel ( type = cancel  displayname = "Cancel" )
                }
            }
        }

        /* ===========================================================
         * 7) Payment_Terms  <-  CL5S
         * =========================================================== */
        form Payment_Terms
        {
            displayname = "Payment Terms"
            success message = "Payment term saved."
            Section
            (
                type = section
                row = 1
                column = 0
                width = medium
            )
            CL5SCP
            (
                type = number
                displayname = "Company Code"
                maxchar = 19
                row = 1
                column = 1
                width = medium
            )
            CL5SYR
            (
                type = number
                displayname = "Year"
                maxchar = 19
                row = 1
                column = 1
                width = medium
            )
            Payment_Code
            (
                type = number
                displayname = "Payment Code"
                maxchar = 19
                row = 1
                column = 1
                width = medium
            )
            Payment_Arabic_Name
            (
                type = text
                displayname = "Payment Arabic Name"
                row = 1
                column = 1
                width = medium
            )
            Payment_English_Name
            (
                type = text
                displayname = "Payment English Name"
                row = 1
                column = 1
                width = medium
            )
            actions
            {
                on add
                {
                    submit ( type = submit  displayname = "Submit" )
                    reset  ( type = reset   displayname = "Reset"  )
                }
                on edit
                {
                    update ( type = submit  displayname = "Update" )
                    cancel ( type = cancel  displayname = "Cancel" )
                }
            }
        }

        /* ===========================================================
         * 8) Recipients_Codes  <-  SK9S    (Branch lookup + self-ref)
         *    Parent_Recipient_Name MUST be a self-ref Lookup, NOT text.
         * =========================================================== */
        form Recipients_Codes
        {
            displayname = "Recipients Codes"
            success message = "Recipient saved."
            Section
            (
                type = section
                row = 1
                column = 0
                width = medium
            )
            SK9SCP
            (
                type = number
                displayname = "Company Code"
                maxchar = 19
                row = 1
                column = 1
                width = medium
            )
            SK9SYR
            (
                type = number
                displayname = "Year"
                maxchar = 19
                row = 1
                column = 1
                width = medium
            )
            Rec_Branch_Code
            (
                type = number
                displayname = "Branch Code"
                maxchar = 19
                row = 1
                column = 1
                width = medium
            )
            Rec_Branch_Name
            (
                type = list
                displayname = "Branch Name"
                values  = Branches_Codes.ID
                displayformat = [Branch_English_Name]
                allow new entries
                [
                    displayname = "Add New"
                ]
                sortorder = ascending
                height = 13px
                row = 1
                column = 1
                width = medium
            )
            Recipient_Code
            (
                type = number
                displayname = "Recipient Code"
                maxchar = 19
                row = 1
                column = 1
                width = medium
            )
            Recipient_Arabic_Name
            (
                type = text
                displayname = "Recipient Arabic Name"
                row = 1
                column = 1
                width = medium
            )
            Recipient_English_Name
            (
                type = text
                displayname = "Recipient English Name"
                row = 1
                column = 1
                width = medium
            )
            Parent_Recipient_Code
            (
                type = number
                displayname = "Parent Recipient Code"
                maxchar = 19
                row = 1
                column = 1
                width = medium
            )
            Parent_Recipient_Name
            (
                type = list
                displayname = "Parent Recipient Name"
                values  = Recipients_Codes.ID
                displayformat = [Recipient_English_Name]
                allow new entries
                [
                    displayname = "Add New"
                ]
                sortorder = ascending
                height = 13px
                row = 1
                column = 1
                width = medium
            )
            Notes
            (
                type = text
                displayname = "Notes"
                row = 1
                column = 1
                width = medium
            )
            actions
            {
                on add
                {
                    submit ( type = submit  displayname = "Submit" )
                    reset  ( type = reset   displayname = "Reset"  )
                }
                on edit
                {
                    update ( type = submit  displayname = "Update" )
                    cancel ( type = cancel  displayname = "Cancel" )
                }
            }
            blueprint components
            {
                stages = {"Recipient Created","Recipient Active","Recipient Inactive"}
            }
        }
    }

    reports
    {
        list Branches_Codes_Report
        {
            displayName = "Branches Codes"
            show all rows from Branches_Codes
            (
                GRBRCP              as "Company Code"
                GRBRYR              as "Year"
                Branch_Code         as "Branch Code"
                Branch_Arabic_Name  as "Branch Arabic Name"
                Branch_English_Name as "Branch English Name"
            )
        }
        list Currencies_Codes_Report
        {
            displayName = "Currencies Codes"
            show all rows from Currencies_Codes
            (
                GRCRCP                       as "Company Code"
                GRCRYR                       as "Year"
                Currency_Code                as "Currency Code"
                Currency_Arabic_Name         as "Currency Arabic Name"
                Currency_English_Name        as "Currency English Name"
                Arabic_Integr_Description    as "Arabic Integer Description"
                Arabic_Fraction_Description  as "Arabic Fraction Description"
                English_Integr_Description   as "English Integer Description"
                English_Fraction_Description as "English Fraction Description"
                Currency_Rate                as "Currency Rate"
            )
        }
        list Directions_Codes_Report
        {
            displayName = "Directions Codes"
            show all rows from Directions_Codes
            (
                CL18SCP                as "Company Code"
                CL18SYR                as "Year"
                Dir_Branch_Code        as "Branch Code"
                Dir_Branch_Name        as "Branch Name"
                Direction_Code         as "Direction Code"
                Direction_Arabic_Name  as "Direction Arabic Name"
                Direction_English_Name as "Direction English Name"
            )
        }
        list Item_Status_Carton_Report
        {
            displayName = "Item Status Carton"
            show all rows from Item_Status_Carton
            (
                SK16SCP                  as "Company Code"
                SK16SYR                  as "Year"
                Item_Status_Code         as "Item Status Code"
                Item_Status_Arabic_Name  as "Item Status Arabic Name"
                Item_Status_English_Name as "Item Status English Name"
            )
        }
        list Items_Filters_Types_Report
        {
            displayName = "Items Filters Types"
            show all rows from Items_Filters_Types
            (
                Filter_Type_Code         as "Filter Type Code"
                Filter_Type_Arabic_Name  as "Filter Type Arabic Name"
                Filter_Type_English_Name as "Filter Type English Name"
            )
        }
        list Items_Filters_Codes_Report
        {
            displayName = "Items Filters Codes"
            show all rows from Items_Filters_Codes
            (
                Filter_Type_Code_T  as "Filter Type Code"
                Filter_Type_Name_T  as "Filter Type Name"
                Filter_Code         as "Filter Code"
                Filter_Arabic_Name  as "Filter Arabic Name"
                Filter_English_Name as "Filter English Name"
            )
        }
        list Payment_Terms_Report
        {
            displayName = "Payment Terms"
            show all rows from Payment_Terms
            (
                CL5SCP               as "Company Code"
                CL5SYR               as "Year"
                Payment_Code         as "Payment Code"
                Payment_Arabic_Name  as "Payment Arabic Name"
                Payment_English_Name as "Payment English Name"
            )
        }
        list Recipients_Codes_Report
        {
            displayName = "Recipients Codes"
            show all rows from Recipients_Codes
            (
                SK9SCP                 as "Company Code"
                SK9SYR                 as "Year"
                Rec_Branch_Code        as "Branch Code"
                Rec_Branch_Name        as "Branch Name"
                Recipient_Code         as "Recipient Code"
                Recipient_Arabic_Name  as "Recipient Arabic Name"
                Recipient_English_Name as "Recipient English Name"
                Parent_Recipient_Code  as "Parent Recipient Code"
                Parent_Recipient_Name  as "Parent Recipient Name"
                Notes                  as "Notes"
            )
        }
    }

    pages
    {
        page DashBoard
        {
            displayname = "Dashboard"
            Content="<zml><layout><row><column width='100%'><search elementName='Search' resultComponent='report' linkName='Directions_Codes_Report' target='new-window' criteriaString='Direction_Arabic_Name.contains(input.searchString)' appLinkName='thisapp' placeholder='Search Direction Arabic Name'><searchbar color='#000000' bgColor='#ffffff' fontSize='15px'/><searchbutton color='#ffffff' bgColor='theme' fontSize='15px'/></search></column></row><row><column width='25%'><panel elementName='AvgCurrencyRate'><pr><pc bgColor='#FFFFFF' padding='16px'><pr><pc><text value='Average Currency Rate' color='#909090' size='14px' type='Text'/></pc></pr><pr><pc><text value='thisapp.Currencies_Codes.Currency_Rate.avg' color='theme' size='28px' bold='true' type='Form Data' displayType='actual' decimalPlaces='4' thousandsSeperator='LOCALE' decimalSeperator='DOT'/></pc></pr></pc></pr></panel></column><column width='25%'><panel elementName='CountDirections'><pr><pc bgColor='#FFFFFF' padding='16px'><pr><pc><text value='Directions Codes' color='#909090' size='14px' type='Text'/></pc></pr><pr><pc><text value='thisapp.Directions_Codes.ID.count' color='theme' size='28px' bold='true' type='Form Data' displayType='actual' thousandsSeperator='LOCALE' decimalSeperator='DOT'/></pc></pr></pc></pr></panel></column><column width='25%'><panel elementName='CountRecipients'><pr><pc bgColor='#FFFFFF' padding='16px'><pr><pc><text value='Recipients Codes' color='#909090' size='14px' type='Text'/></pc></pr><pr><pc><text value='thisapp.Recipients_Codes.ID.count' color='theme' size='28px' bold='true' type='Form Data' displayType='actual' thousandsSeperator='LOCALE' decimalSeperator='DOT'/></pc></pr></pc></pr></panel></column><column width='25%'><panel elementName='CountFilters'><pr><pc bgColor='#FFFFFF' padding='16px'><pr><pc><text value='Items Filters Codes' color='#909090' size='14px' type='Text'/></pc></pr><pr><pc><text value='thisapp.Items_Filters_Codes.ID.count' color='theme' size='28px' bold='true' type='Form Data' displayType='actual' thousandsSeperator='LOCALE' decimalSeperator='DOT'/></pc></pr></pc></pr></panel></column></row><row><column width='100%'><chart elementName='RatesChart' title='Currency Rate by Currency' type='Bar' xtitle='Currency English Name' ytitle='Currency Rate' bgColor='rgb(255,255,255)' theme='theme' legendPos='none' heightType='auto' heightValue='320px' appLinkName='thisapp' formLinkName='Currencies_Codes' xfield='Currency_English_Name' yfields='value:Currency_Rate' groupBy='Currency_Code' DelugeCriteria='Currency_English_Name is not null &amp;&amp; Currency_English_Name != &quot;&quot;'/></column></row><row><column width='100%'><report elementName='DirReport' appLinkName='thisapp' linkName='Directions_Codes_Report' iszreport='false' zc_AddRec='true' zc_EditRec='true' zc_DelRec='true' zc_Search='true' heightType='auto' heightValue='600'/></column></row></layout></zml>"
        }
    }

    workflow
    {
        blueprint
        {
            branch_lifecycle as "Branch Lifecycle"
            {
                type = Blueprint
                form = Branches_Codes
                start { start stage = "Branch Record Created" }
                stages
                {
                    "Branch Record Created" { }
                    "Branch Record Active"  { }
                    "Branch Record Inactive" { }
                }
                transitions
                {
                    activate as "Activate Branch"
                    {
                        from = "Branch Record Created"
                        to   = "Branch Record Active"
                    }
                    deactivate as "Deactivate Branch"
                    {
                        from = "Branch Record Active"
                        to   = "Branch Record Inactive"
                    }
                    reactivate as "Reactivate Branch"
                    {
                        from = "Branch Record Inactive"
                        to   = "Branch Record Active"
                    }
                }
            }
            recipient_lifecycle as "Recipient Lifecycle"
            {
                type = Blueprint
                form = Recipients_Codes
                start { start stage = "Recipient Created" }
                stages
                {
                    "Recipient Created"  { }
                    "Recipient Active"   { }
                    "Recipient Inactive" { }
                }
                transitions
                {
                    activate as "Activate Recipient"
                    {
                        from = "Recipient Created"
                        to   = "Recipient Active"
                    }
                    deactivate as "Deactivate Recipient"
                    {
                        from = "Recipient Active"
                        to   = "Recipient Inactive"
                    }
                    reactivate as "Reactivate Recipient"
                    {
                        from = "Recipient Inactive"
                        to   = "Recipient Active"
                    }
                }
            }
        }
    }

    share_settings
    {
        Users_Permissions Read
        {
            Description = "Read access to all forms and reports."
            Permissions { Chat = true Predefined = true ApiAccess = true PIIAccess = true ePHIAccess = true }
        }
        Users_Permissions Write
        {
            Description = "Write access to all forms and reports."
            Permissions { Chat = true Predefined = true ApiAccess = true PIIAccess = true ePHIAccess = true }
        }
        Users_Permissions Administrator
        {
            Description = "Full administrator access."
            Permissions { Chat = true Predefined = true ApiAccess = true PIIAccess = true ePHIAccess = true }
        }
        Users_Permissions DataSyncAdministrator
        {
            Description = "Owns the Oracle->Zoho synchronization. Full CRUD on all 8 forms via API."
            Permissions { Chat = false Predefined = false ApiAccess = true PIIAccess = true ePHIAccess = true }
            ModulePermissions
            {
                Branches_Codes        { Create Viewall Modifyall Deleteall Import Export Tab  allFieldsVisible = true  ReportPermissions { Branches_Codes_Report        { View Edit Delete } } }
                Currencies_Codes      { Create Viewall Modifyall Deleteall Import Export Tab  allFieldsVisible = true  ReportPermissions { Currencies_Codes_Report      { View Edit Delete } } }
                Directions_Codes      { Create Viewall Modifyall Deleteall Import Export Tab  allFieldsVisible = true  ReportPermissions { Directions_Codes_Report      { View Edit Delete } } }
                Item_Status_Carton    { Create Viewall Modifyall Deleteall Import Export Tab  allFieldsVisible = true  ReportPermissions { Item_Status_Carton_Report    { View Edit Delete } } }
                Items_Filters_Types   { Create Viewall Modifyall Deleteall Import Export Tab  allFieldsVisible = true  ReportPermissions { Items_Filters_Types_Report   { View Edit Delete } } }
                Items_Filters_Codes   { Create Viewall Modifyall Deleteall Import Export Tab  allFieldsVisible = true  ReportPermissions { Items_Filters_Codes_Report   { View Edit Delete } } }
                Payment_Terms         { Create Viewall Modifyall Deleteall Import Export Tab  allFieldsVisible = true  ReportPermissions { Payment_Terms_Report         { View Edit Delete } } }
                Recipients_Codes      { Create Viewall Modifyall Deleteall Import Export Tab  allFieldsVisible = true  ReportPermissions { Recipients_Codes_Report      { View Edit Delete } } }
            }
        }
    }

    menu
    {
        Space as "Carton"
        {
            displayname = "Carton"
            icon = "objects-spaceship"
            Section_Dashboard as "Dashboard"
            {
                icon = "ui-1-dashboard-half"
                page DashBoard { icon = "ui-1-dashboard-half" }
            }
            Section_Branches as "Branches"
            {
                icon = "design-code"
                form   Branches_Codes        { icon = "ui-1-bold-add" }
                report Branches_Codes_Report { icon = "tech-2-l-check" }
            }
            Section_Currencies as "Currencies"
            {
                icon = "shopping-bitcoin"
                form   Currencies_Codes        { icon = "ui-1-bold-add" }
                report Currencies_Codes_Report { icon = "shopping-bitcoin" }
            }
            Section_Directions as "Directions"
            {
                icon = "tech-navigation"
                form   Directions_Codes        { icon = "ui-1-bold-add" }
                report Directions_Codes_Report { icon = "tech-2-l-check" }
            }
            Section_ItemStatus as "Item Status"
            {
                icon = "shopping-cart-simple-remove"
                form   Item_Status_Carton        { icon = "ui-1-bold-add" }
                report Item_Status_Carton_Report { icon = "shopping-cart-simple-in" }
            }
            Section_FilterTypes as "Filter Types"
            {
                icon = "shopping-cart-simple"
                form   Items_Filters_Types        { icon = "ui-1-bold-add" }
                report Items_Filters_Types_Report { icon = "shopping-cart-simple" }
            }
            Section_FilterCodes as "Filter Codes"
            {
                icon = "design-code"
                form   Items_Filters_Codes        { icon = "ui-1-bold-add" }
                report Items_Filters_Codes_Report { icon = "tech-2-l-check" }
            }
            Section_PaymentTerms as "Payment Terms"
            {
                icon = "shopping-receipt"
                form   Payment_Terms        { icon = "ui-1-bold-add" }
                report Payment_Terms_Report { icon = "shopping-cash-register" }
            }
            Section_Recipients as "Recipients"
            {
                icon = "design-code"
                form   Recipients_Codes        { icon = "ui-1-bold-add" }
                report Recipients_Codes_Report { icon = "tech-2-l-check" }
            }
            ZC_App_Preferences as "App Preferences"
            {
                icon = "design-app"
                localization { displayname = "Language Selection" icon = "education-language" }
                connection   { displayname = "Integrations"        icon = "tech-2-connection"  }
            }
        }
        preference
        {
            icon style = "solid"
            show = { space, section, component }
        }
    }

    customize
    {
        desktop
        {
            forms
            {
                form Branches_Codes      { label placement = auto }
                form Currencies_Codes    { label placement = auto }
                form Directions_Codes    { label placement = auto }
                form Item_Status_Carton  { label placement = auto }
                form Items_Filters_Codes { label placement = auto }
                form Items_Filters_Types { label placement = auto }
                form Payment_Terms       { label placement = auto }
                form Recipients_Codes    { label placement = auto }
            }
            customize
            {
                layout = slidingpane
                font   = "default"
                style  = "1"
                color options { color = darkgrey }
                logo { preference = "none" }
            }
        }
        tablet
        {
            forms
            {
                form Branches_Codes      { label placement = auto }
                form Currencies_Codes    { label placement = auto }
                form Directions_Codes    { label placement = auto }
                form Item_Status_Carton  { label placement = auto }
                form Items_Filters_Codes { label placement = auto }
                form Items_Filters_Types { label placement = auto }
                form Payment_Terms       { label placement = auto }
                form Recipients_Codes    { label placement = auto }
            }
            customize
            {
                layout = slidingpane
                font   = "default"
                style  = "1"
                color options { color = darkgrey }
                logo { preference = "none" }
            }
        }
    }

    translation
    {
        {"Language_Settings":{"LANGAGUE_WITH_LOGIN":"browser"}}
    }
}
```

---

## 7. Inline Deliverable B — `Zoho_GUI/verify_ds.py`

Read-only Python script that loads `Unified/mappings/tables.py` and parses `Carton.ds`, then asserts every form / field / report link name on each side matches. Exits non-zero with a diff if any discrepancy. Run with `python3 Zoho_GUI/verify_ds.py`.

```python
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
```

---

## 8. Inline Deliverable C — `Zoho_GUI/tests/sample_data.sql`

Oracle SQL fixture. Insert order respects FK chains (parents first) so the backend's `delivery.py` parent-auto-create path is exercised by the dangling-parent edge case (recipient #999) but the happy path doesn't need it. Run with `sqlplus user/pass@dsn @sample_data.sql` against the same TC2025 / TC schema the backend reads.

```sql
-- =====================================================================
-- sample_data.sql
-- ---------------------------------------------------------------------
-- Exercise every Oracle source table the Unified backend syncs to Zoho.
-- Loads in parent-first order. Triggers in Unified/sql/02_triggers.sql
-- enqueue SYNC_EVENTS rows; the worker drains them to Zoho Creator.
--
-- AFTER LOAD, verify with:
--     SELECT source_table, COUNT(*) FROM ZOHO_MAP GROUP BY source_table;
--     SELECT source_table, status, COUNT(*) FROM SYNC_EVENTS
--      GROUP BY source_table, status;
-- Expect zero DEAD rows. Every source row should appear in ZOHO_MAP.
-- =====================================================================

SET DEFINE OFF;

-- 1) GRBR  (Branches)  — two branches.
INSERT INTO GRBR (GRBRCP, GRBRYR, BN, GRBR2, GRBR3) VALUES
    (1, 2026, 1, 'الفرع الرئيسي', 'Head Office');
INSERT INTO GRBR (GRBRCP, GRBRYR, BN, GRBR2, GRBR3) VALUES
    (1, 2026, 2, 'فرع الجيزة',     'Giza Branch');

-- 2) GRCR  (Currencies)  — one with rate, one with NULL rate (edge case).
INSERT INTO GRCR (GRCRCP, GRCRYR, CN, GRCR2, GRCR3, GRCR7, GRCR8, GRCR90, GRCR92, GRCR6) VALUES
    (1, 2026, 818, 'جنيه مصري', 'Egyptian Pound', 'جنيه', 'قرش', 'Pound', 'Piaster', 1.0000000);
INSERT INTO GRCR (GRCRCP, GRCRYR, CN, GRCR2, GRCR3, GRCR7, GRCR8, GRCR90, GRCR92, GRCR6) VALUES
    (1, 2026, 840, 'دولار أمريكي', 'US Dollar',     'دولار', 'سنت', 'Dollar', 'Cent',     NULL);

-- 3) SK16S  (Item Status).
INSERT INTO SK16S (SK16SCP, SK16SYR, SK16S1, SK16S2, SK16S3) VALUES
    (1, 2026, 1, 'جاهز للشحن', 'Ready to Ship');

-- 4) PS30S  (Filter Types — no CP/YR).
INSERT INTO PS30S (PS30S1, PS30S4, PS30S5) VALUES
    (10, 'لون',  'Color');
INSERT INTO PS30S (PS30S1, PS30S4, PS30S5) VALUES
    (20, 'حجم',  'Size');

-- 5) CL5S  (Payment Terms).
INSERT INTO CL5S (CL5SCP, CL5SYR, CL5S1, CL5S2, CL5S3) VALUES
    (1, 2026, 1, 'نقدي',     'Cash');
INSERT INTO CL5S (CL5SCP, CL5SYR, CL5S1, CL5S2, CL5S3) VALUES
    (1, 2026, 2, 'آجل 30',   'Net 30');

-- 6) CL18S  (Directions, has Branch lookup -> GRBR(1,2026,1) and GRBR(1,2026,2)).
INSERT INTO CL18S (CL18SCP, CL18SYR, CL18S1, CL18S2, CL18S3, CL18S4) VALUES
    (1, 2026, 1, 100, 'صادر', 'Outbound');
INSERT INTO CL18S (CL18SCP, CL18SYR, CL18S1, CL18S2, CL18S3, CL18S4) VALUES
    (1, 2026, 2, 200, 'وارد', 'Inbound');

-- 7) PS31S  (Filter Codes, has Filter Type lookup -> PS30S(10) and PS30S(20)).
INSERT INTO PS31S (PS31S1, PS31S2, PS31S4, PS31S5) VALUES
    (10, 1, 'أحمر', 'Red');
INSERT INTO PS31S (PS31S1, PS31S2, PS31S4, PS31S5) VALUES
    (20, 1, 'صغير', 'Small');

-- 8) SK9S  (Recipients, has Branch lookup + self-ref Parent lookup).
-- Row 1: root recipient (parent NULL)
INSERT INTO SK9S (SK9SCP, SK9SYR, SK9S1, SK9S2, SK9S3, SK9S4, SK9S30, SK9S39) VALUES
    (1, 2026, 1, 100, 'الشركة الأم',     'Parent Co.',     NULL, 'Top-level root.');
-- Row 2: child of row 1
INSERT INTO SK9S (SK9SCP, SK9SYR, SK9S1, SK9S2, SK9S3, SK9S4, SK9S30, SK9S39) VALUES
    (1, 2026, 1, 200, 'فرع الشركة الأم', 'Subsidiary',     100, 'Reports to recipient 100.');
-- Row 3: dangling parent — references non-existent parent 999.
-- Backend's delivery.py auto-creates parents up to parent_max_depth (default 10)
-- by reading from Oracle. Since 999 doesn't exist, this row should land in
-- SYNC_EVENTS with status='DEAD'. Useful for exercising the dead-letter path.
INSERT INTO SK9S (SK9SCP, SK9SYR, SK9S1, SK9S2, SK9S3, SK9S4, SK9S30, SK9S39) VALUES
    (1, 2026, 1, 300, 'مستلم يتيم',      'Orphan Recipient', 999, 'Edge case.');

COMMIT;

-- ---------------------------------------------------------------------
-- Edge cases beyond the happy path:
--   (a) UPDATE Branch — exercises the PATCH path.
UPDATE GRBR SET GRBR3 = 'Head Office (Renamed)' WHERE GRBRCP = 1 AND GRBRYR = 2026 AND BN = 1;
COMMIT;

--   (b) DELETE the dangling-parent recipient row to exercise DELETE.
DELETE FROM SK9S WHERE SK9SCP = 1 AND SK9SYR = 2026 AND SK9S1 = 1 AND SK9S2 = 300;
COMMIT;

-- =====================================================================
-- Verification queries (run after the worker has had time to drain).
-- Expected output below each query is what success looks like.
-- =====================================================================

-- Q1. Per-table count in ZOHO_MAP. Expect 8 entries (all tables present).
--     GRBR=2  GRCR=2  SK16S=1  PS30S=2  CL5S=2  CL18S=2  PS31S=2  SK9S=2
SELECT source_table, COUNT(*) AS rows_in_zoho
  FROM ZOHO_MAP
 GROUP BY source_table
 ORDER BY source_table;

-- Q2. Pipeline state. Expect status='DONE' for everything except the
--     orphan recipient (status='DEAD') for SK9S.
SELECT source_table, status, COUNT(*)
  FROM SYNC_EVENTS
 GROUP BY source_table, status
 ORDER BY source_table, status;

-- Q3. Inspect the dead row, if any.
SELECT id, source_table, op, k_cp, k_yr, k_n1, k_n2, attempts,
       SUBSTR(last_error, 1, 200) AS err
  FROM SYNC_EVENTS
 WHERE status = 'DEAD'
 ORDER BY id;
```

---

## 9. End-to-End Verification Procedure

Sequenced steps to prove the new `.ds` actually integrates:

1. **Static contract check** (no Zoho needed):
   ```bash
   cd /home/pc/simp/Integration/Official
   python3 Zoho_GUI/verify_ds.py
   ```
   Expect `[OK] every spec in tables.py is satisfied by the .ds` and exit code 0.

2. **Import the `.ds` into Zoho Creator** *(manual, browser)*:
   - Log in as the account that owns env var `client_id` / `refresh_token` (per [Unified/env.example:1-4](Unified/env.example#L1-L4)).
   - Creator → Solutions → Import as a new application → upload [Zoho_GUI/Carton.ds](Zoho_GUI/Carton.ds).
   - Note the link name Zoho assigns — visible in the URL `creator.zoho.com/.../<APP-LINK>/...`. Likely `oracle_to_zoho_creator_integration`.

3. **Configure backend env**:
   ```bash
   cp Unified/env.example Unified/.env
   # then edit Unified/.env to set:
   # client_id=...
   # client_secret=...
   # refresh_token=...
   # oracle_dsn=tc2025/<password>@dreamer-laptop:1521/orcl
   #
   # then:
   export ZOHO_OWNER=<your_zoho_account_owner_link>      # e.g., alpha1.abdullah771
   export ZOHO_APP=<the link name from step 2>           # e.g., oracle_to_zoho_creator_integration
   ```

4. **Initialize Oracle side** (only if not already done):
   ```bash
   sqlplus tc2025/<pwd>@dreamer-laptop:1521/orcl @Unified/sql/01_schema.sql
   sqlplus tc2025/<pwd>@dreamer-laptop:1521/orcl @Unified/sql/02_triggers.sql
   sqlplus tc2025/<pwd>@dreamer-laptop:1521/orcl @Unified/sql/03_seed_checkpoints.sql
   ```

5. **Load fixtures**:
   ```bash
   sqlplus tc2025/<pwd>@dreamer-laptop:1521/orcl @Zoho_GUI/tests/sample_data.sql
   ```

6. **Drain to Zoho** (realtime mode picks up the new SYNC_EVENTS rows; backfill mode pushes everything from scratch):
   ```bash
   cd Unified
   python3 -m worker.runner --mode realtime
   # in another shell (optional, for the dashboard):
   python3 dashboard/app.py
   # then visit http://localhost:5000
   ```

7. **Confirm**:
   - In Zoho Creator UI, navigate to each form's report. Expect to see the rows from `sample_data.sql` populated correctly: Arabic + English names rendered, lookups resolved (Direction shows "Head Office" / "Giza Branch" in the Branch Name column, recipient 200 shows "Parent Co." in Parent Recipient Name).
   - Run the `Q1`, `Q2`, `Q3` SELECTs at the end of `sample_data.sql`. Q1 should show 13 rows total in ZOHO_MAP across the 8 tables. Q2 should be `DONE` for everything except the orphan SK9S row, which should be `DEAD`.

---

## 10. Risks, Caveats, Known Gaps

- **`Notes` (SK9S39)** is `text` (single-line, max 255 chars in Zoho default). Oracle column is `VARCHAR2(1000)`. Long Arabic notes will be truncated. Acceptable per existing design; flag if it surfaces.
- **NULL decimal handling.** Worker's `_convert(None, "decimal")` returns `""` ([Unified/worker/delivery.py:91](Unified/worker/delivery.py#L91)). Zoho rejects `""` for a decimal field with HTTP 4xx. The `GRCR` row with NULL `Currency_Rate` may land in `SYNC_EVENTS` as `DEAD`. This is a backend behavior — out of scope (backend is read-only) — but document it.
- **Self-ref lookup criteria.** The Zoho `Parent_Recipient_Name` Lookup has no UI criteria filter (the spec wanted "branch == input.branch"). Backend doesn't need this — it uses record IDs — but human users editing in the Zoho UI may pick an out-of-branch parent. Document, do not fix in `.ds`.
- **`application "carton"` rename was rejected.** The plan keeps the friendlier display name and uses `ZOHO_APP` to bridge. If the operator already has an app literally named `carton` and wants this to land there, do *Replace existing application* in Zoho's import dialog rather than *Import as new*.
- **Old `.ds` is preserved.** [Zoho_GUI/Oracle_to_Zoho_Creator_Integration-production (1).ds](Zoho_GUI/Oracle_to_Zoho_Creator_Integration-production%20%281%29.ds) stays. Delete it manually only after the new app is verified.

---

## 11. Critical Files (for execution reference)

- Write: [Zoho_GUI/Carton.ds](Zoho_GUI/Carton.ds) — new contract-aligned `.ds` (Section 6).
- Write: [Zoho_GUI/verify_ds.py](Zoho_GUI/verify_ds.py) — contract verifier (Section 7).
- Write: [Zoho_GUI/tests/sample_data.sql](Zoho_GUI/tests/sample_data.sql) — Oracle fixtures (Section 8). Will need `mkdir -p Zoho_GUI/tests` first.
- Read-only reference: [Unified/mappings/tables.py](Unified/mappings/tables.py), [Unified/zoho/client.py](Unified/zoho/client.py), [Unified/worker/delivery.py](Unified/worker/delivery.py), [Unified/env.example](Unified/env.example).
- Untouched: [Zoho_GUI/Oracle_to_Zoho_Creator_Integration-production (1).ds](Zoho_GUI/Oracle_to_Zoho_Creator_Integration-production%20%281%29.ds) — preserved for rollback.
