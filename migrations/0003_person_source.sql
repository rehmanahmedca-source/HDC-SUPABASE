-- 0003_person_source — Phase 7 person-migration provenance.
--
-- Records which legacy master row each PersonRole came from
-- (hdc_worker / hdc_subcontractor / hdc_office_staff) so the
-- Phase 7 ETL is idempotent and previewable: re-running matches on
-- (source_legacy_table, source_legacy_id) and skips what is already
-- migrated. NULL = created natively in the unified master
-- (Phase 2 flows), never migrated. Mirrors hdc/models/persons.py.
ALTER TABLE hdc_person_role
    ADD COLUMN IF NOT EXISTS source_legacy_table VARCHAR(30);

ALTER TABLE hdc_person_role
    ADD COLUMN IF NOT EXISTS source_legacy_id INTEGER;

CREATE UNIQUE INDEX IF NOT EXISTS uq_person_role_source
    ON hdc_person_role (source_legacy_table, source_legacy_id);
