-- =====================================================================
-- AFTER INSERT/UPDATE/DELETE row-level triggers for the 8 spec tables.
-- Each trigger writes ONE row into SYNC_EVENTS with the source table,
-- op (I/U/D), and the relevant composite-key columns mapped onto
-- (k_cp, k_yr, k_n1, k_n2). Status defaults to 'NEW'; the worker drains.
-- =====================================================================

-- 1) GRBR — Branches Codes (CP, YR, BN)
CREATE OR REPLACE TRIGGER trg_grbr_aiud
AFTER INSERT OR UPDATE OR DELETE ON GRBR
FOR EACH ROW
DECLARE
    v_op   VARCHAR2(1);
    v_cp   NUMBER(3);
    v_yr   NUMBER(4);
    v_n1   NUMBER(10);
BEGIN
    IF INSERTING THEN
        v_op := 'I'; v_cp := :NEW.GRBRCP; v_yr := :NEW.GRBRYR; v_n1 := :NEW.BN;
    ELSIF UPDATING THEN
        v_op := 'U'; v_cp := :NEW.GRBRCP; v_yr := :NEW.GRBRYR; v_n1 := :NEW.BN;
    ELSE
        v_op := 'D'; v_cp := :OLD.GRBRCP; v_yr := :OLD.GRBRYR; v_n1 := :OLD.BN;
    END IF;
    INSERT INTO SYNC_EVENTS (source_table, op, k_cp, k_yr, k_n1)
    VALUES ('GRBR', v_op, v_cp, v_yr, v_n1);
END;
/

-- 2) GRCR — Currencies Codes (CP, YR, CN)
CREATE OR REPLACE TRIGGER trg_grcr_aiud
AFTER INSERT OR UPDATE OR DELETE ON GRCR
FOR EACH ROW
DECLARE
    v_op   VARCHAR2(1);
    v_cp   NUMBER(3);
    v_yr   NUMBER(4);
    v_n1   NUMBER(10);
BEGIN
    IF INSERTING THEN
        v_op := 'I'; v_cp := :NEW.GRCRCP; v_yr := :NEW.GRCRYR; v_n1 := :NEW.CN;
    ELSIF UPDATING THEN
        v_op := 'U'; v_cp := :NEW.GRCRCP; v_yr := :NEW.GRCRYR; v_n1 := :NEW.CN;
    ELSE
        v_op := 'D'; v_cp := :OLD.GRCRCP; v_yr := :OLD.GRCRYR; v_n1 := :OLD.CN;
    END IF;
    INSERT INTO SYNC_EVENTS (source_table, op, k_cp, k_yr, k_n1)
    VALUES ('GRCR', v_op, v_cp, v_yr, v_n1);
END;
/

-- 3) CL18S — Customer Directions Codes (CP, YR, BranchCode, DirectionCode)
CREATE OR REPLACE TRIGGER trg_cl18s_aiud
AFTER INSERT OR UPDATE OR DELETE ON CL18S
FOR EACH ROW
DECLARE
    v_op   VARCHAR2(1);
    v_cp   NUMBER(3);
    v_yr   NUMBER(4);
    v_n1   NUMBER(10);
    v_n2   NUMBER(10);
BEGIN
    IF INSERTING THEN
        v_op := 'I'; v_cp := :NEW.CL18SCP; v_yr := :NEW.CL18SYR;
        v_n1 := :NEW.CL18S1; v_n2 := :NEW.CL18S2;
    ELSIF UPDATING THEN
        v_op := 'U'; v_cp := :NEW.CL18SCP; v_yr := :NEW.CL18SYR;
        v_n1 := :NEW.CL18S1; v_n2 := :NEW.CL18S2;
    ELSE
        v_op := 'D'; v_cp := :OLD.CL18SCP; v_yr := :OLD.CL18SYR;
        v_n1 := :OLD.CL18S1; v_n2 := :OLD.CL18S2;
    END IF;
    INSERT INTO SYNC_EVENTS (source_table, op, k_cp, k_yr, k_n1, k_n2)
    VALUES ('CL18S', v_op, v_cp, v_yr, v_n1, v_n2);
END;
/

-- 4) SK16S — Item Status Codes (CP, YR, ItemStatusCode)
CREATE OR REPLACE TRIGGER trg_sk16s_aiud
AFTER INSERT OR UPDATE OR DELETE ON SK16S
FOR EACH ROW
DECLARE
    v_op   VARCHAR2(1);
    v_cp   NUMBER(3);
    v_yr   NUMBER(4);
    v_n1   NUMBER(10);
BEGIN
    IF INSERTING THEN
        v_op := 'I'; v_cp := :NEW.SK16SCP; v_yr := :NEW.SK16SYR; v_n1 := :NEW.SK16S1;
    ELSIF UPDATING THEN
        v_op := 'U'; v_cp := :NEW.SK16SCP; v_yr := :NEW.SK16SYR; v_n1 := :NEW.SK16S1;
    ELSE
        v_op := 'D'; v_cp := :OLD.SK16SCP; v_yr := :OLD.SK16SYR; v_n1 := :OLD.SK16S1;
    END IF;
    INSERT INTO SYNC_EVENTS (source_table, op, k_cp, k_yr, k_n1)
    VALUES ('SK16S', v_op, v_cp, v_yr, v_n1);
END;
/

-- 5) PS30S — Items Filter Types (FilterTypeCode only — no CP/YR per spec)
CREATE OR REPLACE TRIGGER trg_ps30s_aiud
AFTER INSERT OR UPDATE OR DELETE ON PS30S
FOR EACH ROW
DECLARE
    v_op   VARCHAR2(1);
    v_n1   NUMBER(10);
BEGIN
    IF INSERTING THEN
        v_op := 'I'; v_n1 := :NEW.PS30S1;
    ELSIF UPDATING THEN
        v_op := 'U'; v_n1 := :NEW.PS30S1;
    ELSE
        v_op := 'D'; v_n1 := :OLD.PS30S1;
    END IF;
    INSERT INTO SYNC_EVENTS (source_table, op, k_n1)
    VALUES ('PS30S', v_op, v_n1);
END;
/

-- 6) PS31S — Items Filter Codes (FilterTypeCode, FilterCode — no CP/YR)
CREATE OR REPLACE TRIGGER trg_ps31s_aiud
AFTER INSERT OR UPDATE OR DELETE ON PS31S
FOR EACH ROW
DECLARE
    v_op   VARCHAR2(1);
    v_n1   NUMBER(10);
    v_n2   NUMBER(10);
BEGIN
    IF INSERTING THEN
        v_op := 'I'; v_n1 := :NEW.PS31S1; v_n2 := :NEW.PS31S2;
    ELSIF UPDATING THEN
        v_op := 'U'; v_n1 := :NEW.PS31S1; v_n2 := :NEW.PS31S2;
    ELSE
        v_op := 'D'; v_n1 := :OLD.PS31S1; v_n2 := :OLD.PS31S2;
    END IF;
    INSERT INTO SYNC_EVENTS (source_table, op, k_n1, k_n2)
    VALUES ('PS31S', v_op, v_n1, v_n2);
END;
/

-- 7) CL5S — Payment Terms (CP, YR, PaymentCode)
CREATE OR REPLACE TRIGGER trg_cl5s_aiud
AFTER INSERT OR UPDATE OR DELETE ON CL5S
FOR EACH ROW
DECLARE
    v_op   VARCHAR2(1);
    v_cp   NUMBER(3);
    v_yr   NUMBER(4);
    v_n1   NUMBER(10);
BEGIN
    IF INSERTING THEN
        v_op := 'I'; v_cp := :NEW.CL5SCP; v_yr := :NEW.CL5SYR; v_n1 := :NEW.CL5S1;
    ELSIF UPDATING THEN
        v_op := 'U'; v_cp := :NEW.CL5SCP; v_yr := :NEW.CL5SYR; v_n1 := :NEW.CL5S1;
    ELSE
        v_op := 'D'; v_cp := :OLD.CL5SCP; v_yr := :OLD.CL5SYR; v_n1 := :OLD.CL5S1;
    END IF;
    INSERT INTO SYNC_EVENTS (source_table, op, k_cp, k_yr, k_n1)
    VALUES ('CL5S', v_op, v_cp, v_yr, v_n1);
END;
/

-- 8) SK9S — Recipients Codes (CP, YR, BranchCode, RecipientCode)
CREATE OR REPLACE TRIGGER trg_sk9s_aiud
AFTER INSERT OR UPDATE OR DELETE ON SK9S
FOR EACH ROW
DECLARE
    v_op   VARCHAR2(1);
    v_cp   NUMBER(3);
    v_yr   NUMBER(4);
    v_n1   NUMBER(10);
    v_n2   NUMBER(10);
BEGIN
    IF INSERTING THEN
        v_op := 'I'; v_cp := :NEW.SK9SCP; v_yr := :NEW.SK9SYR;
        v_n1 := :NEW.SK9S1; v_n2 := :NEW.SK9S2;
    ELSIF UPDATING THEN
        v_op := 'U'; v_cp := :NEW.SK9SCP; v_yr := :NEW.SK9SYR;
        v_n1 := :NEW.SK9S1; v_n2 := :NEW.SK9S2;
    ELSE
        v_op := 'D'; v_cp := :OLD.SK9SCP; v_yr := :OLD.SK9SYR;
        v_n1 := :OLD.SK9S1; v_n2 := :OLD.SK9S2;
    END IF;
    INSERT INTO SYNC_EVENTS (source_table, op, k_cp, k_yr, k_n1, k_n2)
    VALUES ('SK9S', v_op, v_cp, v_yr, v_n1, v_n2);
END;
/
