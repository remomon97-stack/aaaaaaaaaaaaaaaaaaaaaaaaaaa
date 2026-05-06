# Oracle to Zoho Creator Integration – Form Field Mapping

**Application:** Carton
**Oracle Schema:** TC2025 / TC
**Connection String / TNS:** dreamer-laptop:1521/orcl
**Direction:** Oracle (Source) → Zoho Creator (Destination)

---

## 1 – Purpose

Build a Web Service that integrates Oracle Database with Zoho Creator to read data from Oracle and insert or update it inside the Zoho Creator application automatically and periodically.

The integration will be implemented so that Oracle Database is the **Source** and Zoho Creator is the **Destination**.

---

## 2 – Technical Requirements

**Oracle:**
- Scheme: TC2025 / TC
- Connect String / TNS: dreamer-laptop:1521/orcl

**Zoho Creator:**
- Application Name: carton

---

## 3 – Form Field Mappings

### Form 1 · Branches Codes Screen

**Oracle Table:** `GRBRF` &nbsp;|&nbsp; **Zoho Form:** `Branches_Codes`
---
AS IN THIS FORM THE FIRST COLUMNS AS THEY ARE EACH GRBRCP,GRBRYR,BN ARE THE PRIMARY KEY.
---
| Description | Oracle Column | Oracle Type | Direction | Zoho Field Name | Zoho Type | Mandatory | No Duplicate Values | Notes |
|---|---|---|:---:|---|---|:---:|:---:|---|
| Company Code | `GRBRCP` | NUMBER (3) | → | `GRBRCP` | Number 3 | | | |
| Year | `GRBRYR` | NUMBER (4) | → | `GRBRYR` | Number 4 | | | |
| Branch Code | `BN` | NUMBER (3) | → | `Branch_Code` | Number 3 | ✔ | ✔ | |
| Branch Arabic Name | `GRBR2` | VARCHAR2 (20) | → | `Branch_Arabic_Name` | Single-Line 20 | ✔ | | |
| Branch English Name | `GRBR3` | VARCHAR2 (20) | → | `Branch_English_Name` | Single-Line 20 | ✔ | | |

---

### Form 2 · Currencies Codes Screen

**Oracle Table:** `GRCRF` &nbsp;|&nbsp; **Zoho Form:** `Currencies_Codes`
---
AS IN THIS FORM THE FIRST COLUMNS AS THEY ARE EACH *RCP,*RYR,CN ARE THE PRIMARY KEY.
---
| Description | Oracle Column | Oracle Type | Direction | Zoho Field Name | Zoho Type | Mandatory | No Duplicate Values | Notes |
|---|---|---|:---:|---|---|:---:|:---:|---|
| Company Code | `GRCRCP` | NUMBER (3) | → | `GRCRCP` | Number 3 | | | |
| Year | `GRCRYR` | NUMBER (4) | → | `GRCRYR` | Number 4 | | | |
| Currency Code | `CN` | NUMBER (3) | → | `Currency_Code` | Number 3 | ✔ | ✔ | |
| Currency Arabic Name | `GRCR2` | VARCHAR2 (20) | → | `Currency_Arabic_Name` | Single-Line 20 | ✔ | | |
| Currency English Name | `GRCR3` | VARCHAR2 (20) | → | `Currency_English_Name` | Single-Line 20 | ✔ | | |
| Arabic Integer Description | `GRCR7` | VARCHAR2 (10) | → | `Arabic_Integr_Description` | Single-Line 10 | | | |
| Arabic Fraction Description | `GRCR8` | VARCHAR2 (10) | → | `Arabic_Fraction_Description` | Single-Line 10 | | | |
| English Integer Description | `GRCR90` | VARCHAR2 (10) | → | `English_Integr_Description` | Single-Line 10 | | | |
| English Fraction Description | `GRCR92` | VARCHAR2 (10) | → | `English_Fraction_Description` | Single-Line 10 | | | |
| Exchange Rate | `GRCR6` | NUMBER (12,7) | → | `Currency_Rate` | Decimal 12.7 | ✔ | | |

---

### Form 3 · Customer Directions Codes Screen

**Oracle Table:** `CL18SF` &nbsp;|&nbsp; **Zoho Form:** `Directions_Codes`
---
the key in here the first three which are (CL18SCP,CL18SYR,CL18S1) as all of them are same values o each corresponded cp yr cn as from grbrf(GRBRcp,GRBRyr,bn)

as simple as this
---
CL18SCP=GRBRCP
---
CL18SYR=GRBRYR
---
CL18S1=BN
---
AS THIS MEANS THE CONCEPT FOREIGN KEY IS APPLIED IN HERE
---
as also this means that cl18s2 is the primary key
---

| Description | Oracle Column | Oracle Type | Direction | Zoho Field Name | Zoho Type | Mandatory | No Duplicate Values | Notes |
|---|---|---|:---:|---|---|:---:|:---:|---|
| Company Code | `CL18SCP` | NUMBER (3) | → | `CL18SCP` | Number 3 | | | |
| Year | `CL18SYR` | NUMBER (4) | → | `CL18SYR` | Number 4 | | | |
| Branch Code | `CL18S1` | NUMBER (3) | → | `Dir_Branch_Code` | Number 3 | | | |
| Branch Name (Lookup) | – | – | → | `Dir_Branch_Name` | Lookup | ✔ | | Carton → Branches_Codes → Branch_English_Name |
| Direction Code | `CL18S2` | NUMBER (4) | → | `Direction_Code` | Number 4 | | | |
| Direction Arabic Name | `CL18S3` | VARCHAR2 (20) | → | `Direction_Arabic_Name` | Single-Line 20 | ✔ | | |
| Direction English Name | `CL18S4` | VARCHAR2 (20) | → | `Direction_English_Name` | Single-Line 20 | ✔ | | |

---

### Form 4 · Item Status Codes Screen

**Oracle Table:** `SK16SF` &nbsp;|&nbsp; **Zoho Form:** `Item_Status_Carton`

---
AS IN THIS FORM THE FIRST COLUMNS AS THEY ARE EACH *SCP,*SYR,*S1 ARE THE PRIMARY KEY.
---
| Description | Oracle Column | Oracle Type | Direction | Zoho Field Name | Zoho Type | Mandatory | No Duplicate Values | Notes |
|---|---|---|:---:|---|---|:---:|:---:|---|
| Company Code | `SK16SCP` | NUMBER (3) | → | `SK16SCP` | Number 3 | | | |
| Year | `SK16SYR` | NUMBER (4) | → | `SK16SYR` | Number 4 | | | |
| Item Status Code | `SK16S1` | NUMBER (3) | → | `Item_Status_Code` | Number 3 | ✔ | ✔ | |
| Item Status Arabic Name | `SK16S2` | VARCHAR2 (40) | → | `Item_Status_Arabic_Name` | Single-Line 40 | ✔ | | |
| Item Status English Name | `SK16S3` | VARCHAR2 (40) | → | `Item_Status_English_Name` | Single-Line 40 | ✔ | | |

---

### Form 5 · Items Filter Types Screen

**Oracle Table:** `PS30SF` &nbsp;|&nbsp; **Zoho Form:** `Items_Filters_Types`

| Description | Oracle Column | Oracle Type | Direction | Zoho Field Name | Zoho Type | Mandatory | No Duplicate Values | Notes |
|---|---|---|:---:|---|---|:---:|:---:|---|
| Filter Type Code | `PS30S1` | NUMBER (4) | → | `Filter_Type_Code` | Number 4 | ✔ | ✔ | |
| Filter Type Arabic Name | `PS30S4` | VARCHAR2 (40) | → | `Filter_Type_Arabic_Name` | Single-Line 40 | ✔ | | |
| Filter Type English Name | `PS30S5` | VARCHAR2 (40) | → | `Filter_Type_English_Name` | Single-Line 40 | ✔ | | |

---

### Form 6 · Items Filter Codes Screen

**Oracle Table:** `PS31SF` &nbsp;|&nbsp; **Zoho Form:** `Items_Filters_Codes`

| Description | Oracle Column | Oracle Type | Direction | Zoho Field Name | Zoho Type | Mandatory | No Duplicate Values | Notes |
|---|---|---|:---:|---|---|:---:|:---:|---|
| Filter Type Code | `PS31S1` | NUMBER (4) | → | `Filter_Type_Code_T` | Number 4 | | | |
| Filter Type Name (Lookup) | – | – | → | `Filter_Type_Name_T` | Lookup | ✔ | | Carton → Items_Filters_Types → Filter_Type_English_Name |
| Filter Code | `PS31S2` | NUMBER (4) | → | `Filter_Code` | Number 4 | ✔ | | |
| Filter Arabic Name | `PS31S4` | VARCHAR2 (40) | → | `Filter_Arabic_Name` | Single-Line 40 | ✔ | | |
| Filter English Name | `PS31S5` | VARCHAR2 (40) | → | `Filter_English_Name` | Single-Line 40 | ✔ | | |

---

### Form 7 · Payment Terms Codes Screen

**Oracle Table:** `CL5SF` &nbsp;|&nbsp; **Zoho Form:** `Payment_Terms`

| Description | Oracle Column | Oracle Type | Direction | Zoho Field Name | Zoho Type | Mandatory | No Duplicate Values | Notes |
|---|---|---|:---:|---|---|:---:|:---:|---|
| Company Code | `CL5SCP` | NUMBER (3) | → | `CL5SCP` | Number 3 | | | |
| Year | `CL5SYR` | NUMBER (4) | → | `CL5SYR` | Number 4 | | | |
| Payment Term Code | `CL5S1` | NUMBER (3) | → | `Payment_Code` | Number 3 | ✔ | ✔ | |
| Payment Term Arabic Name | `CL5S2` | VARCHAR2 (40) | → | `Payment_Arabic_Name` | Single-Line 20 | ✔ | | |
| Payment Term English Name | `CL5S3` | VARCHAR2 (40) | → | `Payment_English_Name` | Single-Line 20 | ✔ | | |

---

### Form 8 · Counterpart / Recipients Codes Screen

**Oracle Table:** `SK9SF` &nbsp;|&nbsp; **Zoho Form:** `Recipients_Codes`

---
the key in here the first three which are (SK9SCP,SK9SYR,SK9S1) as all of them are same values o each corresponded cp yr cn as from grbrf(GRBRcp,GRBRyr,bn)

as simple as this
---
SK9SCP=GRBRCP
---
SK9SYR=GRBRYR
---
SK9S1=BN
---
AS THIS MEANS THE CONCEPT FOREIGN KEY IS APPLIED IN HERE ALSO
---
---
as also this means that SK9S2 is the primary key
---
| Description | Oracle Column | Oracle Type | Direction | Zoho Field Name | Zoho Type | Mandatory | No Duplicate Values | Notes |
|---|---|---|:---:|---|---|:---:|:---:|---|
| Company Code | `SK9SCP` | NUMBER (3) | → | `SK9SCP` | Number 3 | | | |
| Year | `SK9SYR` | NUMBER (4) | → | `SK9SYR` | Number 4 | | | |
| Branch Code | `SK9S1` | NUMBER (3) | → | `Rec_Branch_Code` | Number 3 | | | |
| Branch Name (Lookup) | – | – | → | `Rec_Branch_Name` | Lookup | ✔ | | Carton → Branches_Codes → Branch_English_Name |
| Recipient Code | `SK9S2` | NUMBER (8) | → | `Recipient_Code` | Number 8 | ✔ | | |
| Recipient Arabic Name | `SK9S3` | VARCHAR2 (20) | → | `Recipient_Arabic_Name` | Number 20 | ✔ | | |
| Recipient English Name | `SK9S4` | VARCHAR2 (20) | → | `Recipient_English_Name` | Number 20 | ✔ | | |
| Parent Recipient Code | `SK9S30` | NUMBER (8) | → | `Parent_Recipient_Code` | Number 8 | | | |
| Parent Recipient Name (Lookup) | – | – | → | `Parent_Recipient_Name` | Lookup | | | Carton → Recipients_Codes → Recipient_English_Name · Filter: Rec_Branch_Code == Input.Rec_Branch_Code |
| Notes | `SK9S39` | VARCHAR2 (1000) | → | `Notes` | Single-Line 255 | | | |

---

## Legend

| Symbol | Meaning |
|:---:|---|
| ✔ | Field is required / enforced |
| (blank) | Not required / not applicable |
| → | Data flows from Oracle to Zoho Creator |
| Lookup | Value resolved from a related Zoho form (no direct Oracle column) |
