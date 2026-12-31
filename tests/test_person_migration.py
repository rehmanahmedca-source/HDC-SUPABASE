"""Fresh Start Phase 7 — migration & cutover machinery.

Pins:
- person ETL preview writes nothing and counts correctly
  (new persons, role merges by name, inactive handled, native
  Phase-2 persons never auto-merged);
- apply creates unified persons/roles with provenance; re-run is
  a no-op (idempotent via (table,id) source tags);
- legacy tables untouched by apply;
- cutover reconciliation report: groups, live money/stock totals,
  integrity checks, markdown rendering;
- HDC_LEGACY_READONLY switch: legacy writes 503, legacy reads and
  the new API keep working; off by default.
"""

import os

from hdc.extensions import db
from hdc.models import (
    MaterialV2, Person, PersonRole, Project, PurchaseV2, Stage,
    Subcontractor, Supplier, SupplierLedger, Worker,
)
from hdc.models.office import OfficeStaff
from hdc.services.cutover import build_cutover_report, render_markdown
from hdc.services.person_migration import apply_migration, plan_migration
from hdc.utils.dates import _pkt_today
from tests.qa_support import IsolatedAppTest


class PersonMigrationTest(IsolatedAppTest):
    def setUp(self):
        super().setUp()
        with self.app.app_context():
            w1 = Worker(name='Rafiq Ahmad', worker_code='W-P7-1',
                        role_type='Mason', base_daily_wage=2000.0,
                        active_status=True)
            w2 = Worker(name='Sajid Khan', worker_code='W-P7-2',
                        role_type='Helper', base_daily_wage=1500.0,
                        active_status=False)
            sub = Subcontractor(name='Rafiq Ahmad', phone='0300-1234567',
                                work_type='Plaster', active_status=None)
            staff = OfficeStaff(staff_code='STF-P7', name='Meena Bibi',
                                role_type='Accountant',
                                phone='0300-7654321',
                                monthly_salary=60000.0, active_status=True)
            # A natively-created Phase 2 person with the same name —
            # must NEVER be auto-merged by the migration.
            native = Person(name='Rafiq Ahmad')
            db.session.add_all([w1, w2, sub, staff, native])
            db.session.flush()
            db.session.add(PersonRole(person_id=native.id, role='party'))
            # Small stock/money fixture for the reconciliation report.
            sup = Supplier(name='Phase7 Supplier')
            mat = MaterialV2(name='Phase7 Cement', unit='Bags')
            proj = Project(name='Phase7 Site', project_code='P7-01')
            db.session.add_all([sup, mat, proj])
            db.session.flush()
            stg = Stage(project_id=proj.id, name='Slab')
            po = PurchaseV2(supplier_id=sup.id, material_id=mat.id,
                            project_id=proj.id, stage_id=stg.id,
                            quantity=10.0, unit_price=500.0,
                            total_amount=5000.0, payment_status='unpaid',
                            date=_pkt_today())
            db.session.add_all([stg, po])
            db.session.flush()
            db.session.add(SupplierLedger(
                supplier_id=sup.id, entry_type='debit', amount=5000.0,
                reference_type='purchase_v2', reference_id=po.id,
                note='Unpaid purchase'))
            db.session.commit()
            self.native_id = native.id

    # -- ETL ----------------------------------------------------------
    def test_plan_writes_nothing(self):
        with self.app.app_context():
            before = Person.query.count()
            summary, _actions = plan_migration()
            self.assertEqual(Person.query.count(), before)
        self.assertEqual(summary['persons_to_create'], 3)  # Rafiq, Sajid, Meena
        self.assertEqual(summary['roles_to_add'], 1)       # Rafiq subcontractor merge
        self.assertEqual(summary['already_migrated'], 0)
        self.assertEqual(summary['inactive_roles'], 1)     # Sajid
        self.assertEqual(len(summary['merges']), 1)
        self.assertEqual(summary['merges'][0]['role'], 'subcontractor')
        self.assertEqual(summary['sources']['hdc_worker']['examined'], 2)

    def test_apply_merges_and_is_idempotent(self):
        with self.app.app_context():
            apply_migration()

            rafiqs = Person.query.filter_by(name='Rafiq Ahmad').all()
            self.assertEqual(len(rafiqs), 2)  # migrated + native, unmerged
            migrated = [p for p in rafiqs if p.id != self.native_id][0]
            roles = {r.role: r for r in migrated.roles}
            self.assertEqual(set(roles), {'worker', 'subcontractor'})
            self.assertEqual(roles['worker'].source_legacy_table, 'hdc_worker')
            self.assertEqual(roles['subcontractor'].source_legacy_table,
                             'hdc_subcontractor')
            self.assertEqual(roles['worker'].trade, 'Mason')
            self.assertEqual(migrated.phone, '0300-1234567')  # filled from sub

            sajid = Person.query.filter_by(name='Sajid Khan').one()
            self.assertFalse(sajid.roles[0].is_active)  # inactive carried, not hidden

            meena = Person.query.filter_by(name='Meena Bibi').one()
            self.assertEqual(meena.roles[0].role, 'office_staff')
            self.assertTrue(meena.roles[0].is_active)

            native = db.session.get(Person, self.native_id)
            self.assertEqual({r.role for r in native.roles}, {'party'})

            # Legacy masters untouched.
            self.assertEqual(Worker.query.count(), 2)
            self.assertEqual(Subcontractor.query.count(), 1)

            # Second run: everything already migrated, nothing created.
            summary = apply_migration()
            self.assertEqual(summary['already_migrated'], 4)
            self.assertEqual(summary['persons_to_create'], 0)
            self.assertEqual(summary['roles_to_add'], 0)
            self.assertEqual(Person.query.filter_by(
                name='Rafiq Ahmad').count(), 2)

    # -- reconciliation report ------------------------------------------
    def test_cutover_report(self):
        with self.app.app_context():
            report = build_cutover_report()
        groups = {g['label']: dict(g['rows']) for g in report['groups']}
        self.assertEqual(groups['Masters']['Workers (legacy)'], 2)
        self.assertEqual(groups['Masters']['  of which inactive'], 1)
        self.assertEqual(groups['Stock (live rows)']
                         ['Purchased (Rs minor)'], 500000)
        self.assertEqual(groups['Money (live rows)']
                         ['Supplier net payable (Rs minor)'], 500000)
        self.assertEqual(groups['Integrity checks']
                         ['Duplicate idempotency keys (live)'], 0)

        markdown = render_markdown(report)
        self.assertIn('## Masters', markdown)
        self.assertIn('[ ]', markdown)

    # -- readonly switch --------------------------------------------------
    def test_legacy_readonly_guard(self):
        os.environ['HDC_LEGACY_READONLY'] = '1'
        try:
            resp = self.client.post(
                '/hdc/accounts/money-center/api/quick-post',
                json={}, headers={'X-CSRFToken': self.token})
            self.assertEqual(resp.status_code, 503)
            self.assertEqual(resp.get_json()['error']['code'],
                             'legacy_readonly')

            # Legacy reads keep working.
            resp = self.client.get('/v2/money')
            self.assertEqual(resp.status_code, 200)

            # New API writes still reach the view (400 validation,
            # not the guard's 503).
            resp = self.client.post(
                '/api/v1/money/entries', json={},
                headers={'X-CSRFToken': self.token})
            self.assertEqual(resp.status_code, 400)
        finally:
            os.environ.pop('HDC_LEGACY_READONLY', None)
