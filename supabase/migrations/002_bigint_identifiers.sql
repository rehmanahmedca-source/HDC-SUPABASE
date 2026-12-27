-- Widen legacy 32-bit record IDs and references to PostgreSQL BIGINT.
-- Safe to run repeatedly; foreign keys are restored in the same transaction.
BEGIN;
DO $hdc$
DECLARE
    constraint_row record;
    column_row record;
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public' AND data_type = 'integer'
          AND (column_name = 'id' OR right(column_name, 3) = '_id')
    ) THEN
        RETURN;
    END IF;

    CREATE TEMP TABLE hdc_fk_backup ON COMMIT DROP AS
    SELECT con.conrelid AS table_oid, con.conname AS constraint_name,
           pg_get_constraintdef(con.oid) AS definition
    FROM pg_constraint AS con
    JOIN pg_namespace AS namespace ON namespace.oid = con.connamespace
    WHERE con.contype = 'f' AND namespace.nspname = 'public';

    FOR constraint_row IN SELECT * FROM hdc_fk_backup LOOP
        EXECUTE format('ALTER TABLE %s DROP CONSTRAINT %I',
                       constraint_row.table_oid::regclass,
                       constraint_row.constraint_name);
    END LOOP;

    FOR column_row IN
        SELECT table_name, column_name FROM information_schema.columns
        WHERE table_schema = 'public' AND data_type = 'integer'
          AND (column_name = 'id' OR right(column_name, 3) = '_id')
    LOOP
        EXECUTE format('ALTER TABLE public.%I ALTER COLUMN %I TYPE BIGINT',
                       column_row.table_name, column_row.column_name);
    END LOOP;

    FOR constraint_row IN SELECT * FROM hdc_fk_backup LOOP
        EXECUTE format('ALTER TABLE %s ADD CONSTRAINT %I %s',
                       constraint_row.table_oid::regclass,
                       constraint_row.constraint_name, constraint_row.definition);
    END LOOP;
END
$hdc$;
COMMIT;
