-- Optional backfills for a database upgraded from an older HDC SQLite release.
-- Run after schema.sql. Each statement is idempotent; review before applying.
BEGIN;

UPDATE hdc_owner_payment SET activity_at = COALESCE(activity_at, created_at, CAST(date AS timestamp) + INTERVAL '12 hours');
UPDATE hdc_subcontract_payment SET activity_at = COALESCE(activity_at, created_at, CAST(date AS timestamp) + INTERVAL '12 hours');
UPDATE hdc_subcontract_payment SET entry_type = COALESCE(NULLIF(entry_type, ''), 'payment');
UPDATE hdc_labour_ledger SET activity_at = COALESCE(activity_at, created_at, CAST(date AS timestamp) + INTERVAL '12 hours');
UPDATE hdc_expense SET activity_at = COALESCE(activity_at, created_at, CAST(date AS timestamp) + INTERVAL '12 hours');
UPDATE hdc_purchase SET activity_at = COALESCE(activity_at, created_at, CAST(date AS timestamp) + INTERVAL '12 hours');
UPDATE hdc_purchase SET entry_type = COALESCE(NULLIF(entry_type, ''), 'purchase');
UPDATE hdc_material_usage SET activity_at = COALESCE(activity_at, created_at, CAST(used_at AS timestamp) + INTERVAL '12 hours');
UPDATE hdc_attendance SET activity_at = COALESCE(activity_at, created_at, CAST(date AS timestamp) + INTERVAL '12 hours');
UPDATE hdc_time_entry SET activity_at = COALESCE(activity_at, check_in, created_at);
UPDATE hdc_time_entry SET is_void = COALESCE(is_void, FALSE);
UPDATE hdc_labour_ledger SET is_void = COALESCE(is_void, FALSE);
UPDATE hdc_subcontractor SET work_done_percentage = COALESCE(work_done_percentage, 0);
UPDATE hdc_subcontractor SET subcontractor_code = COALESCE(NULLIF(subcontractor_code, ''), 'SUB-' || LPAD(id::text, 4, '0'));
UPDATE hdc_stage SET execution_mode = COALESCE(NULLIF(execution_mode, ''), 'company');
UPDATE hdc_subcontract_attendance SET activity_at = COALESCE(activity_at, created_at, CAST(date AS timestamp) + INTERVAL '12 hours');
UPDATE hdc_subcontract_labour_attendance SET activity_at = COALESCE(activity_at, created_at, CAST(date AS timestamp) + INTERVAL '12 hours');
UPDATE hdc_subcontract_labour_attendance SET updated_at = COALESCE(updated_at, activity_at, created_at, CAST(date AS timestamp) + INTERVAL '12 hours');
UPDATE hdc_subcontract_labour_attendance SET total_labour_paid = COALESCE(total_labour_paid, 0);
UPDATE hdc_subcontract_labour_attendance SET wage_rate = COALESCE(wage_rate, 0);
UPDATE hdc_subcontract_labour_attendance SET labour_count = COALESCE(labour_count, 0);
UPDATE hdc_subcontract_labour_attendance SET attendance_status = COALESCE(NULLIF(attendance_status, ''), CASE WHEN COALESCE(labour_count, 0) > 0 THEN 'Present' ELSE 'Absent' END);
UPDATE hdc_subcontract_labour_attendance SET working_hours = COALESCE(working_hours, 0);
UPDATE hdc_subcontract_labour_attendance SET overtime_hours = COALESCE(overtime_hours, 0);
UPDATE hdc_subcontract_labour_payment SET activity_at = COALESCE(activity_at, created_at, CAST(date AS timestamp) + INTERVAL '12 hours');
UPDATE hdc_tool_rental_payment SET is_void = COALESCE(is_void, FALSE);
UPDATE hdc_tool_rental SET total_discount = COALESCE(total_discount, 0);
UPDATE hdc_tool_rental_payment SET discount = COALESCE(discount, 0);

COMMIT;
