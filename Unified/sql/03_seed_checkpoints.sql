-- =====================================================================
-- Seed BACKFILL_CHECKPOINT with one row per spec table (idempotent).
-- Backfill worker reads / advances last_* per chunk; finished_at = done.
-- =====================================================================

MERGE INTO BACKFILL_CHECKPOINT t
USING (
    SELECT 'GRBR'   AS s FROM dual UNION ALL
    SELECT 'GRCR'        FROM dual UNION ALL
    SELECT 'CL18S'       FROM dual UNION ALL
    SELECT 'SK16S'       FROM dual UNION ALL
    SELECT 'PS30S'       FROM dual UNION ALL
    SELECT 'PS31S'       FROM dual UNION ALL
    SELECT 'CL5S'        FROM dual UNION ALL
    SELECT 'SK9S'        FROM dual
) src
ON (t.source_table = src.s)
WHEN NOT MATCHED THEN INSERT (source_table) VALUES (src.s);

COMMIT;
