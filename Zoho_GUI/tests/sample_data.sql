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
