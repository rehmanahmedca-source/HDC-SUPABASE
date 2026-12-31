"""Phase 6 — Data Health page: preview-first Void/Restore repairs.

Fixtures recreate the Phase 0 G1 pattern exactly: a delivery voided
during cleanup while its usage stayed live, leaving a negative stock
scope. These tests pin that (1) the page previews both honest options
with exact balances, (2) restoring the delivery or voiding the excess
usage clears the scope — Void/Restore only, nothing deleted,
(3) guards block restoring a live delivery or one that would
over-deliver its PO, (4) stale-cost repricing works on demand, and
(5) non-admins cannot open the page or run repairs.
"""

from datetime import date, datetime

from hdc.extensions import db
from hdc.models import (
    Delivery,
    MaterialV2,
    Project,
    PurchaseV2,
    Stage,
    Supplier,
    UsageLogV2,
)
from tests.qa_support import IsolatedAppTest, establish_test_session


class DataHealthTest(IsolatedAppTest):
    def setUp(self):
        super().setUp()
        with self.app.app_context():
            sup = Supplier(name='Health Supplier')
            mat = MaterialV2(name='Health Cement', unit='Bags')
            proj = Project(name='Health Site', project_code='HEALTH-01')
            db.session.add_all([sup, mat, proj])
            db.session.flush()
            stg = Stage(project_id=proj.id, name='Slab')
            db.session.add(stg)
            db.session.flush()

            def po(qty, price, day):
                row = PurchaseV2(supplier_id=sup.id, material_id=mat.id,
                                 project_id=proj.id, stage_id=stg.id,
                                 quantity=qty, unit_price=price,
                                 total_amount=qty * price,
                                 payment_status='unpaid', date=day)
                db.session.add(row)
                db.session.flush()
                return row

            def delivery(p, qty, day, void=False):
                row = Delivery(purchase_id=p.id, material_id=mat.id,
                               project_id=proj.id, stage_id=stg.id,
                               quantity=qty, date=day, is_void=void,
                               void_reason='cleanup void' if void else None,
                               voided_at=datetime(2026, 11, 23, 10, 0) if void else None)
                db.session.add(row)
                db.session.flush()
                return row

            def usage(p, qty, cost, day):
                row = UsageLogV2(purchase_id=p.id, material_id=mat.id,
                                 project_id=proj.id, stage_id=stg.id,
                                 quantity=qty, cost=cost, date=day)
                db.session.add(row)
                db.session.flush()
                return row

            # PO1: delivered 6 (4 more voided), used 8 → deficit 2.
            po1 = po(10.0, 500.0, date(2026, 3, 1))
            self.d1 = delivery(po1, 6.0, date(2026, 3, 5))
            self.d2 = delivery(po1, 4.0, date(2026, 3, 6), void=True)
            self.u1 = usage(po1, 4.0, 2000.0, date(2026, 3, 10))
            self.u2 = usage(po1, 4.0, 2000.0, date(2026, 3, 11))

            # PO2: delivered 0 (1 voided), used 1 → deficit 1.
            po2 = po(10.0, 500.0, date(2026, 3, 2))
            self.d3 = delivery(po2, 1.0, date(2026, 3, 6), void=True)
            self.u4 = usage(po2, 1.0, 500.0, date(2026, 3, 12))

            # PO3: healthy scope but one stale usage cost (999 vs 1000).
            po3 = po(10.0, 500.0, date(2026, 3, 3))
            delivery(po3, 5.0, date(2026, 3, 7))
            self.u5 = usage(po3, 2.0, 999.0, date(2026, 3, 13))

            # PO4: fully delivered; its voided delivery must NOT restore.
            po4 = po(5.0, 100.0, date(2026, 3, 4))
            delivery(po4, 5.0, date(2026, 3, 8))
            self.d6 = delivery(po4, 3.0, date(2026, 3, 9), void=True)

            db.session.commit()
            self.d1_id, self.d2_id, self.d6_id = self.d1.id, self.d2.id, self.d6.id
            self.u2_id, self.u4_id, self.u5_id = self.u2.id, self.u4.id, self.u5.id
            self.po1_id, self.po2_id = po1.id, po2.id

    def _post(self, url):
        return self.client.post(url, data={'_csrf_token': self.token})

    def test_page_previews_both_options_with_exact_balances(self):
        from hdc.services.data_health import negative_stock_scopes
        with self.app.app_context():
            scopes = negative_stock_scopes()
            by_po = {s['purchase_id']: s for s in scopes}
            self.assertEqual(set(by_po), {self.po1_id, self.po2_id})
            s1 = by_po[self.po1_id]
            self.assertEqual((s1['delivered'], s1['used'], s1['deficit']),
                             (6.0, 8.0, 2.0))
            self.assertTrue(s1['restore_plan']['ok'])
            self.assertEqual(s1['restore_plan']['delivery_ids'], [self.d2_id])
            self.assertEqual(s1['restore_plan']['balance_after'], 2.0)
            # Void plan picks the newest usage first.
            self.assertEqual(s1['void_plan']['usage_ids'], [self.u2_id])
            self.assertEqual(s1['void_plan']['balance_after'], 2.0)

        resp = self.client.get('/hdc/data-health')
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn(f'PO #{self.po1_id}', body)
        self.assertIn('Option A — Restore voided deliveries', body)
        self.assertIn('Option B — Void the excess usages', body)
        self.assertIn(f'Delivery #{self.d2_id}', body)
        self.assertIn(f'Usage #{self.u2_id}', body)
        self.assertIn('Stale usage costs: 1', body)

    def test_restore_delivery_clears_the_scope(self):
        resp = self._post(f'/hdc/data-health/restore-delivery/{self.d2_id}')
        self.assertEqual(resp.status_code, 302)
        with self.app.app_context():
            row = Delivery.query.get(self.d2_id)
            self.assertFalse(row.is_void)
            self.assertIsNone(row.void_reason)
            from hdc.services.data_health import negative_stock_scopes
            remaining = {s['purchase_id'] for s in negative_stock_scopes()}
            self.assertNotIn(self.po1_id, remaining)
            self.assertIn(self.po2_id, remaining)

    def test_void_usage_clears_the_scope_and_is_traceable(self):
        resp = self._post(f'/hdc/data-health/void-usage/{self.u4_id}')
        self.assertEqual(resp.status_code, 302)
        with self.app.app_context():
            row = UsageLogV2.query.get(self.u4_id)
            self.assertTrue(row.is_void)
            self.assertIn('Data Health', row.void_reason)
            self.assertIsNotNone(row.voided_at)
            # The record still exists — void, never delete.
            self.assertIsNotNone(row)
            from hdc.services.data_health import negative_stock_scopes
            remaining = {s['purchase_id'] for s in negative_stock_scopes()}
            self.assertNotIn(self.po2_id, remaining)

    def test_repair_guards_block_bad_actions(self):
        # Restoring a live delivery: refused, nothing changes.
        resp = self._post(f'/hdc/data-health/restore-delivery/{self.d1_id}')
        self.assertEqual(resp.status_code, 302)
        # Restoring a delivery that would over-deliver its PO: refused.
        resp = self._post(f'/hdc/data-health/restore-delivery/{self.d6_id}')
        self.assertEqual(resp.status_code, 302)
        # Voiding an already-void usage: refused gracefully.
        resp = self._post(f'/hdc/data-health/void-usage/{self.u4_id}')
        self.assertEqual(resp.status_code, 302)
        resp = self._post(f'/hdc/data-health/void-usage/{self.u4_id}')
        self.assertEqual(resp.status_code, 302)
        with self.app.app_context():
            self.assertFalse(Delivery.query.get(self.d1_id).is_void)
            self.assertTrue(Delivery.query.get(self.d6_id).is_void)
            self.assertTrue(UsageLogV2.query.get(self.u4_id).is_void)

    def test_stale_cost_repair_on_demand(self):
        resp = self._post('/hdc/data-health/repair-costs')
        self.assertEqual(resp.status_code, 302)
        with self.app.app_context():
            self.assertEqual(UsageLogV2.query.get(self.u5_id).cost, 1000.0)
            from hdc.services.data_health import stale_usage_costs
            self.assertEqual(stale_usage_costs(), [])

    def test_non_admin_cannot_open_or_repair(self):
        from hdc.models.auth import HDCUser
        from hdc.services import supabase_auth
        with self.app.app_context():
            # Recompute ids inside this context (fixtures committed above).
            u4_id = self.u4_id
            staff = HDCUser(username='health-staff', role='staff')
            db.session.add(staff)
            db.session.flush()
            supabase_auth.provision_user(staff, 'Health-Staff#2026')
            db.session.commit()
            staff_id = staff.id

        staff_client = self.app.test_client()
        with staff_client.session_transaction() as session:
            session.clear()
        establish_test_session(staff_client, staff_id,
                               csrf_token='data-health-staff-csrf')
        resp = staff_client.get('/hdc/data-health')
        self.assertIn(resp.status_code, (302, 403))
        resp = staff_client.post(f'/hdc/data-health/void-usage/{u4_id}',
                                 data={'_csrf_token': 'data-health-staff-csrf'})
        self.assertIn(resp.status_code, (302, 403))
        with self.app.app_context():
            self.assertFalse(UsageLogV2.query.get(u4_id).is_void)
