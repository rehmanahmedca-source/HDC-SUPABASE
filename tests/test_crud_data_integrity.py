"""CRUD field preservation, immutable stock units and read-only audit coverage."""
import unittest

from sqlalchemy import create_engine, text

from qa_support import IsolatedAppTest
from hdc.extensions import db
from hdc.models.materials import MaterialV2, Supplier, PurchaseV2
from hdc.models.projects import Project, Stage
from hdc.models.workforce import Worker, WorkerRate
from scripts.audit_data_integrity import audit


class CrudDataIntegrityTests(IsolatedAppTest):
    def test_partial_supplier_update_preserves_phone_and_status(self):
        sid = self.api('/api/v2/purchase/suppliers', {'name': 'Original', 'phone': '03001234567'})['id']
        self.api(f'/api/v2/purchase/suppliers/{sid}', {'status': 'inactive'}, 'PUT')
        self.api(f'/api/v2/purchase/suppliers/{sid}', {'name': 'Renamed'}, 'PUT')
        with self.app.app_context():
            row = db.session.get(Supplier, sid)
            self.assertEqual(row.name, 'Renamed')
            self.assertEqual(row.phone, '03001234567')
            self.assertEqual(row.status, 'inactive')
        self.api(f'/api/v2/purchase/suppliers/{sid}', {'phone': ''}, 'PUT')
        with self.app.app_context():
            self.assertEqual(db.session.get(Supplier, sid).phone, '')

    def test_partial_material_update_and_repeat_create_preserve_fields(self):
        mid = self.api('/api/v2/purchase/materials',
                       {'name': 'Partial Item', 'unit': 'BAG', 'category_name': 'QA Group'})['id']
        self.api(f'/api/v2/purchase/materials/{mid}', {'status': 'inactive'}, 'PUT')
        self.api(f'/api/v2/purchase/materials/{mid}', {'name': 'Updated Item'}, 'PUT')
        repeated = self.api('/api/v2/purchase/materials', {'name': 'Updated Item'})
        self.assertEqual(repeated['category_name'], 'QA Group')
        self.form('/hdc/purchase-v2/materials', name='Updated Item')
        with self.app.app_context():
            row = db.session.get(MaterialV2, mid)
            self.assertEqual(row.unit, 'BAG')
            self.assertEqual(row.status, 'inactive')
            self.assertEqual(row.category.name, 'QA Group')

    def test_historical_stock_unit_changes_blocked_on_api_and_web(self):
        mid = self.api('/api/v2/purchase/materials', {'name': 'Stock Item', 'unit': 'BAG'})['id']
        sid = self.api('/api/v2/purchase/suppliers', {'name': 'Stock Supplier'})['id']
        with self.app.app_context():
            proj = Project(project_code='CRUD-P', name='CRUD purchase site')
            db.session.add(proj)
            db.session.flush()
            stg = Stage(name='CRUD purchase stage', project_id=proj.id)
            db.session.add(stg)
            db.session.commit()
            proj_id, stg_id = proj.id, stg.id
        pid = self.api('/api/v2/purchase/purchases',
                       {'material_id': mid, 'supplier_id': sid, 'project_id': proj_id,
                        'stage_id': stg_id, 'quantity': 2, 'unit_price': 100})['id']
        for void in (False, True):
            with self.app.app_context():
                db.session.get(PurchaseV2, pid).is_void = void
                db.session.commit()
            self.api(f'/api/v2/purchase/materials/{mid}', {'unit': 'KG'}, 'PUT', expected=400)
            self.api('/api/v2/purchase/materials', {'name': 'Stock Item', 'unit': 'KG'}, expected=400)
            self.form(f'/hdc/purchase-v2/materials/{mid}/edit', name='Stock Item', unit='KG')
            self.form('/hdc/purchase-v2/materials', name='Stock Item', unit='KG')
            with self.app.app_context():
                self.assertEqual(db.session.get(MaterialV2, mid).unit, 'BAG')
        self.api(f'/api/v2/purchase/materials/{mid}', {'name': 'Renamed Stock'}, 'PUT')

    def test_rate_form_uses_selected_type_and_keeps_decimals(self):
        self.form('/hdc/workers', worker_code='RATE-QA', name='Rate Worker', role_type='Mason',
                  wage_type='daily', daily_wage='850.75', hourly_rate='99.25')
        with self.app.app_context():
            wid = Worker.query.filter_by(worker_code='RATE-QA').one().id
        html = self.client.get(f'/hdc/workers/{wid}/rate').get_data(as_text=True)
        self.assertIn('value="850.75"', html)
        for fields in ({'new_rate': '-1', 'effective_from': '2026-11-28'},
                       {'new_rate': 'NaN', 'effective_from': '2026-11-28'},
                       {'new_rate': '100', 'effective_from': 'bad-date'},
                       {'new_rate': '100', 'effective_from': '2026-11-28', 'wage_type': 'bogus'}):
            self.form(f'/hdc/workers/{wid}/rate', **fields)
        with self.app.app_context():
            self.assertEqual(WorkerRate.query.filter_by(worker_id=wid).count(), 0)
            self.assertEqual(db.session.get(Worker, wid).base_daily_wage, 850.75)

    def test_fresh_database_integrity_audit_is_clean(self):
        with self.app.app_context():
            report = audit(db.session.connection())
            db.session.rollback()
        self.assertTrue(report['clean'], report['findings'])


class ReadOnlyIntegrityAuditTests(unittest.TestCase):
    """Audit fixtures in disposable PostgreSQL (never a local database file)."""

    def _engine(self):
        from qa_support import prepare_test_environment, reset_test_database
        reset_test_database()
        engine = create_engine(prepare_test_environment())
        self.addCleanup(engine.dispose)

        def _drop_fixture_tables():
            with engine.begin() as connection:
                connection.execute(text(
                    'DROP TABLE IF EXISTS hdc_account_txn, hdc_expense, '
                    'hdc_stage, hdc_project CASCADE'))
        self.addCleanup(_drop_fixture_tables)
        return engine

    def test_detects_active_posting_from_void_source(self):
        engine = self._engine()
        with engine.begin() as connection:
            connection.exec_driver_sql('''
                CREATE TABLE hdc_expense(id BIGINT PRIMARY KEY, is_void BOOLEAN);
                CREATE TABLE hdc_account_txn(id BIGINT PRIMARY KEY, source_type TEXT,
                    source_id BIGINT, is_void BOOLEAN);
                INSERT INTO hdc_expense VALUES(1, TRUE);
                INSERT INTO hdc_account_txn VALUES(1, 'expense', 1, FALSE), (2, 'expense', 1, TRUE);
            ''')
        with engine.connect() as connection:
            report = audit(connection)
        finding = report['findings'][0]
        self.assertEqual(finding['check'], 'active_transaction_void_source')
        self.assertEqual(finding['sample_ids'], [1])

    def test_detects_orphans_and_scope_mismatches_without_repairing(self):
        engine = self._engine()
        with engine.begin() as connection:
            connection.execute(text("SET LOCAL session_replication_role = 'replica'"))
            connection.exec_driver_sql('''
                CREATE TABLE hdc_project(id BIGINT PRIMARY KEY);
                CREATE TABLE hdc_stage(id BIGINT PRIMARY KEY,
                    project_id BIGINT REFERENCES hdc_project(id));
                CREATE TABLE hdc_expense(id BIGINT PRIMARY KEY,
                    project_id BIGINT REFERENCES hdc_project(id),
                    stage_id BIGINT REFERENCES hdc_stage(id));
                CREATE TABLE hdc_account_txn(id BIGINT PRIMARY KEY, source_type TEXT,
                    source_id BIGINT);
                INSERT INTO hdc_project VALUES(1), (2);
                INSERT INTO hdc_stage VALUES(1, 1);
                INSERT INTO hdc_expense VALUES(1, 2, 1), (2, 999, 1);
                INSERT INTO hdc_account_txn VALUES(1, 'expense', 999);
            ''')
        with engine.connect() as connection:
            readonly = connection.execution_options(postgresql_readonly=True)
            report = audit(readonly)
            count = readonly.execute(text('SELECT COUNT(*) FROM hdc_expense')).scalar()
        kinds = {f['check'] for f in report['findings']}
        self.assertFalse(report['clean'])
        self.assertEqual(kinds, {'foreign_key_orphan', 'stage_project_mismatch', 'missing_transaction_source'})
        self.assertEqual(count, 2)
