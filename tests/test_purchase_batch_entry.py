"""Tests for multi-item (batch) entry on Purchase V2 Delivery and Usage registers."""

import unittest
from datetime import date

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
from hdc.services.purchase import (
    backfill_purchase_project_scopes,
    material_global_available,
    repair_stale_usage_costs,
    validate_delivery_reduction,
    validate_material_global_stock,
)
from tests.qa_support import IsolatedAppTest


class PurchaseBatchEntryTest(IsolatedAppTest):
    def setUp(self):
        super().setUp()
        self.login()
        with self.app.app_context():
            sup = Supplier(name='Batch Supplier')
            mat = MaterialV2(name='Batch Cement', unit='BAG')
            proj = Project(name='Batch Site', project_code='BATCH-01')
            db.session.add_all([sup, mat, proj])
            db.session.flush()
            stg = Stage(project_id=proj.id, name='Foundation')
            db.session.add(stg)
            db.session.flush()
            po = PurchaseV2(
                supplier_id=sup.id,
                material_id=mat.id,
                quantity=10.0,
                unit_price=500.0,
                total_amount=5000.0,
                payment_status='unpaid',
            )
            db.session.add(po)
            db.session.commit()
            self.sup_id = sup.id
            self.mat_id = mat.id
            self.proj_id = proj.id
            self.stage_id = stg.id
            self.po_id = po.id

    def test_delivery_multi_row_happy_path(self):
        resp = self.client.post(
            '/hdc/purchase-v2/delivered',
            data={
                '_csrf_token': self.token,
                'item_purchase_id[]': [str(self.po_id), str(self.po_id)],
                'item_project_id[]': [str(self.proj_id), str(self.proj_id)],
                'item_stage_id[]': [str(self.stage_id), str(self.stage_id)],
                'item_quantity[]': ['4', '3'],
                'item_date[]': ['2026-01-10', '2026-01-11'],
                'item_delivery_person[]': ['Ali', 'Bilal'],
                'item_notes[]': ['first', 'second'],
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn('2 deliveries recorded successfully.', body)
        with self.app.app_context():
            rows = Delivery.query.filter_by(is_void=False).order_by(Delivery.id).all()
            self.assertEqual(len(rows), 2)
            self.assertEqual([r.quantity for r in rows], [4.0, 3.0])

    def test_delivery_cumulative_over_limit_rolls_back_all(self):
        resp = self.client.post(
            '/hdc/purchase-v2/delivered',
            data={
                '_csrf_token': self.token,
                'item_purchase_id[]': [str(self.po_id), str(self.po_id)],
                'item_project_id[]': [str(self.proj_id), str(self.proj_id)],
                'item_stage_id[]': [str(self.stage_id), str(self.stage_id)],
                'item_quantity[]': ['6', '5'],
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn('Cannot deliver more than', body)
        with self.app.app_context():
            self.assertEqual(Delivery.query.filter_by(is_void=False).count(), 0)

    def test_delivery_scalar_backward_compat(self):
        resp = self.client.post(
            '/hdc/purchase-v2/delivered',
            data={
                '_csrf_token': self.token,
                'purchase_id': str(self.po_id),
                'project_id': str(self.proj_id),
                'stage_id': str(self.stage_id),
                'quantity': '5',
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertRegex(resp.get_data(as_text=True), r'Delivery #\d+ recorded\.')

    def test_usage_multi_row_happy_path_and_cumulative_limit(self):
        # Deliver 10 units first
        self.form(
            '/hdc/purchase-v2/delivered',
            purchase_id=str(self.po_id),
            project_id=str(self.proj_id),
            stage_id=str(self.stage_id),
            quantity='10',
        )
        # Cumulative 6 + 5 = 11 > 10 -> rejected, 0 usage rows
        resp_bad = self.client.post(
            '/hdc/purchase-v2/usage',
            data={
                '_csrf_token': self.token,
                'item_purchase_id[]': [str(self.po_id), str(self.po_id)],
                'item_material_id[]': [str(self.mat_id), str(self.mat_id)],
                'item_project_id[]': [str(self.proj_id), str(self.proj_id)],
                'item_stage_id[]': [str(self.stage_id), str(self.stage_id)],
                'item_quantity[]': ['6', '5'],
            },
            follow_redirects=True,
        )
        self.assertIn('exceeds available stock', resp_bad.get_data(as_text=True).lower())
        with self.app.app_context():
            self.assertEqual(UsageLogV2.query.filter_by(is_void=False).count(), 0)

        # Cumulative 6 + 4 = 10 -> accepted
        resp_ok = self.client.post(
            '/hdc/purchase-v2/usage',
            data={
                '_csrf_token': self.token,
                'item_purchase_id[]': [str(self.po_id), str(self.po_id)],
                'item_material_id[]': [str(self.mat_id), str(self.mat_id)],
                'item_project_id[]': [str(self.proj_id), str(self.proj_id)],
                'item_stage_id[]': [str(self.stage_id), str(self.stage_id)],
                'item_quantity[]': ['6', '4'],
            },
            follow_redirects=True,
        )
        self.assertIn('2 usage entries recorded successfully.', resp_ok.get_data(as_text=True))
        with self.app.app_context():
            rows = UsageLogV2.query.filter_by(is_void=False).order_by(UsageLogV2.id).all()
            self.assertEqual(len(rows), 2)
            self.assertEqual([r.cost for r in rows], [3000.0, 2000.0])

    def test_delivery_shared_header_with_multiple_material_items(self):
        resp = self.client.post(
            '/hdc/purchase-v2/delivered',
            data={
                '_csrf_token': self.token,
                'item_purchase_id[]': [str(self.po_id), str(self.po_id)],
                'item_quantity[]': ['2', '3'],
                'project_id': str(self.proj_id),
                'stage_id': str(self.stage_id),
                'date': '2026-01-12',
                'delivery_person': 'Driver A',
                'notes': 'shared note',
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn('2 deliveries recorded successfully.', resp.get_data(as_text=True))
        with self.app.app_context():
            rows = Delivery.query.filter_by(is_void=False).order_by(Delivery.id).all()
            self.assertEqual(len(rows), 2)
            self.assertEqual([r.project_id for r in rows], [self.proj_id, self.proj_id])
            self.assertEqual([r.delivery_person for r in rows], ['Driver A', 'Driver A'])

    def test_templates_render_add_item_controls(self):
        del_html = self.client.get('/hdc/purchase-v2/delivered').get_data(as_text=True)
        self.assertIn('id="addDeliveryItem"', del_html)
        self.assertIn('name="item_purchase_id[]"', del_html)
        self.assertIn('data-hdc-dialog-skip="true"', del_html)

        use_html = self.client.get('/hdc/purchase-v2/usage').get_data(as_text=True)
        self.assertIn('id="addUsageItem"', use_html)
        self.assertIn('name="item_purchase_id[]"', use_html)
        self.assertIn('data-hdc-dialog-skip="true"', use_html)


    # ── Global stock backstop (used must never exceed sent, all scopes) ────
    # Mirrors the reported integrity mismatch: a legacy usage of 7 sitting in
    # another scope while only 5 was ever delivered here (over by 2).

    def _plant_delivery(self, project_id, stage_id, quantity):
        with self.app.app_context():
            row = Delivery(purchase_id=self.po_id, material_id=self.mat_id,
                           project_id=project_id, stage_id=stage_id,
                           quantity=float(quantity), is_void=False)
            db.session.add(row)
            db.session.commit()
            return row.id

    def _plant_other_scope(self, legacy_usage_qty):
        """Second project/stage holding a legacy unlinked usage row."""
        with self.app.app_context():
            proj_b = Project(name='Legacy Site', project_code='LEGACY-01')
            db.session.add(proj_b)
            db.session.flush()
            stage_b = Stage(project_id=proj_b.id, name='Legacy Stage')
            db.session.add(stage_b)
            db.session.flush()
            db.session.add(UsageLogV2(
                purchase_id=None, material_id=self.mat_id,
                project_id=proj_b.id, stage_id=stage_b.id,
                quantity=float(legacy_usage_qty),
                cost=float(legacy_usage_qty) * 500.0, is_void=False))
            db.session.commit()
            return proj_b.id, stage_b.id

    def _usage_form(self, quantity):
        return self.client.post(
            '/hdc/purchase-v2/usage',
            data={
                '_csrf_token': self.token,
                'purchase_id': str(self.po_id),
                'material_id': str(self.mat_id),
                'project_id': str(self.proj_id),
                'stage_id': str(self.stage_id),
                'quantity': str(quantity),
                'date': '2026-01-15',
            },
            follow_redirects=True,
        )

    def test_usage_blocked_when_global_used_exceeds_sent_then_recovers(self):
        self._plant_delivery(self.proj_id, self.stage_id, 5)
        self._plant_other_scope(7)
        with self.app.app_context():
            self.assertEqual(material_global_available(self.mat_id), -2.0)
            with self.assertRaises(ValueError):
                validate_material_global_stock(self.mat_id, 1)
            before = UsageLogV2.query.filter_by(is_void=False).count()

        resp = self._usage_form(1)
        body = resp.get_data(as_text=True)
        self.assertIn('Usage exceeds total delivered stock for this material (sent 5.00, already used 7.00', body)
        self.assertIn('over-used by 2.00', body)
        with self.app.app_context():
            self.assertEqual(UsageLogV2.query.filter_by(is_void=False).count(), before)

        # Operator resolves the recorded mismatch by recording the missing
        # delivery (plus the units about to be used); booking works again.
        self._plant_delivery(self.proj_id, self.stage_id, 3)
        resp = self._usage_form(1)
        self.assertRegex(resp.get_data(as_text=True), r'Usage #\d+ recorded\.')
        with self.app.app_context():
            self.assertEqual(
                UsageLogV2.query.filter_by(is_void=False).count(), before + 1)

    def test_api_usage_blocked_by_global_mismatch(self):
        self._plant_delivery(self.proj_id, self.stage_id, 5)
        self._plant_other_scope(7)
        payload = self.api('/api/v2/purchase/usage', {
            'purchase_id': self.po_id,
            'material_id': self.mat_id,
            'project_id': self.proj_id,
            'stage_id': self.stage_id,
            'quantity': 1,
        }, expected=400)
        self.assertFalse(payload['ok'])
        self.assertIn('over-used by', payload['message'])

    def test_delivery_void_blocked_by_global_backstop(self):
        self._plant_delivery(self.proj_id, self.stage_id, 5)
        proj_b, stage_b = self._plant_other_scope(7)
        self._plant_delivery(proj_b, stage_b, 5)
        # Sent 10, used 7: voiding this 5-unit delivery passes the scope
        # check (nothing used here) but would leave sent 5 < used 7.
        with self.app.app_context():
            delivery_a = Delivery.query.filter_by(project_id=self.proj_id).one()
            with self.assertRaises(ValueError) as ctx:
                validate_delivery_reduction(delivery_a, 0)
            self.assertIn('total used of this material', str(ctx.exception))
            # A reduction that keeps totals intact (5 -> 3) is still allowed.
            validate_delivery_reduction(delivery_a, 3)

    def test_usage_edit_blocked_by_global_backstop(self):
        self._plant_delivery(self.proj_id, self.stage_id, 5)
        proj_b, stage_b = self._plant_other_scope(7)
        self._plant_delivery(proj_b, stage_b, 5)
        # Sent 10, legacy used 7: a genuine usage of 3 here is exactly the
        # remaining global stock, so booking it succeeds...
        resp = self._usage_form(3)
        self.assertRegex(resp.get_data(as_text=True), r'Usage #\d+ recorded\.')
        with self.app.app_context():
            usage_id = UsageLogV2.query.filter_by(
                project_id=self.proj_id, is_void=False).one().id
        # ...but editing it up to 4 would break the global invariant.
        resp = self.client.post(
            f'/hdc/purchase-v2/usage/{usage_id}/edit',
            data={
                '_csrf_token': self.token,
                'quantity': '4',
                'project_id': str(self.proj_id),
                'stage_id': str(self.stage_id),
                'date': '2026-01-16',
            },
            follow_redirects=True,
        )
        self.assertIn('Usage exceeds total delivered stock for this material (sent 10.00, already used 7.00)',
                      resp.get_data(as_text=True))
        with self.app.app_context():
            self.assertEqual(db.session.get(UsageLogV2, usage_id).quantity, 3.0)


    # ── Edit delivery: the full create form, prefilled ─────────────────────

    def _plant_delivery_row(self, quantity, project_id=None, stage_id='__default__', **kw):
        with self.app.app_context():
            row = Delivery(
                purchase_id=self.po_id, material_id=self.mat_id,
                project_id=project_id or self.proj_id,
                stage_id=self.stage_id if stage_id == '__default__' else stage_id,
                quantity=float(quantity), is_void=False, **kw)
            db.session.add(row)
            db.session.commit()
            return row.id

    def _second_scope(self):
        with self.app.app_context():
            proj = Project(name='Edit Site B', project_code='EDIT-B01')
            db.session.add(proj)
            db.session.flush()
            stage = Stage(project_id=proj.id, name='Edit Stage B')
            db.session.add(stage)
            db.session.commit()
            return proj.id, stage.id

    def _post_delivery_edit(self, delivery_id, **data):
        data.setdefault('_csrf_token', self.token)
        return self.client.post(
            f'/hdc/purchase-v2/delivered/{delivery_id}/edit',
            data=data, follow_redirects=True)

    def test_edit_opens_create_form_prefilled_not_mini_modal(self):
        did = self._plant_delivery_row(
            4, date=date(2026, 1, 10), delivery_person='Ali', notes='first slip')
        resp = self.client.get(f'/hdc/purchase-v2/delivered?edit_delivery_id={did}')
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        # Same Record Delivery form, now in edit mode and prefilled.
        self.assertIn(f'Edit Delivery #{did}', html)
        self.assertIn(f'action="/hdc/purchase-v2/delivered/{did}/edit"', html)
        self.assertIn('value="4.0"', html)
        self.assertIn('value="2026-01-10"', html)
        self.assertIn('value="Ali"', html)
        self.assertIn('value="first slip"', html)
        self.assertIn(f'<option value="{self.proj_id}" selected>', html)
        self.assertIn(f'data-project="{self.proj_id}" selected>', html)
        self.assertIn(f'<option value="{self.po_id}" selected>', html)
        self.assertIn(f'<option value="{self.mat_id}" selected>', html)
        self.assertIn('Update Delivery', html)
        # The old mini edit popup is gone.
        self.assertNotIn('id="delEditModal"', html)
        self.assertNotIn('openDelEditModal', html)

    def test_full_form_edit_updates_quantity_and_scope(self):
        did = self._plant_delivery_row(4, date=date(2026, 1, 10))
        proj_b, stage_b = self._second_scope()
        resp = self._post_delivery_edit(
            did,
            **{
                'item_purchase_id[]': [str(self.po_id)],
                'item_quantity[]': ['6'],
                'project_id': str(proj_b),
                'stage_id': str(stage_b),
                'date': '2026-01-12',
                'delivery_person': 'Bilal',
                'notes': 'moved slip',
            },
        )
        self.assertIn(f'Delivery #{did} updated.', resp.get_data(as_text=True))
        with self.app.app_context():
            row = db.session.get(Delivery, did)
            self.assertEqual(row.quantity, 6.0)
            self.assertEqual(row.project_id, proj_b)
            self.assertEqual(row.stage_id, stage_b)
            self.assertEqual(row.date, date(2026, 1, 12))
            self.assertEqual(row.delivery_person, 'Bilal')
            self.assertEqual(row.notes, 'moved slip')

    def test_full_form_edit_refusals_keep_row_unchanged(self):
        did = self._plant_delivery_row(8)
        with self.app.app_context():
            db.session.add(UsageLogV2(
                purchase_id=self.po_id, material_id=self.mat_id,
                project_id=self.proj_id, stage_id=self.stage_id,
                quantity=6.0, cost=3000.0, is_void=False))
            db.session.commit()
        proj_b, stage_b = self._second_scope()

        # Quantity beyond the PO's remaining stock is refused.
        resp = self._post_delivery_edit(
            did,
            **{
                'item_purchase_id[]': [str(self.po_id)],
                'item_quantity[]': ['11'],
                'project_id': str(self.proj_id),
                'stage_id': str(self.stage_id),
                'date': '2026-01-12',
            },
        )
        self.assertIn('Quantity exceeds remaining purchase qty (10.00).',
                      resp.get_data(as_text=True))

        # Moving the delivery out of a scope whose stock is already used
        # (6 of 8 used here) is refused by the delivery reduction guard.
        resp = self._post_delivery_edit(
            did,
            **{
                'item_purchase_id[]': [str(self.po_id)],
                'item_quantity[]': ['8'],
                'project_id': str(proj_b),
                'stage_id': str(stage_b),
                'date': '2026-01-12',
            },
        )
        self.assertIn('stock has already been used', resp.get_data(as_text=True))
        with self.app.app_context():
            row = db.session.get(Delivery, did)
            self.assertEqual(row.quantity, 8.0)
            self.assertEqual(row.project_id, self.proj_id)
            self.assertEqual(row.stage_id, self.stage_id)

    def test_transfer_delivery_cannot_open_edit_form(self):
        did = self._plant_delivery_row(
            3, delivery_person='Stock Transfer',
            notes='Transfer in TRF-PROBE: P1 -> P2')
        resp = self.client.get(f'/hdc/purchase-v2/delivered?edit_delivery_id={did}')
        self.assertIn('cannot be edited here', resp.get_data(as_text=True))
        resp = self._post_delivery_edit(
            did,
            **{
                'item_purchase_id[]': [str(self.po_id)],
                'item_quantity[]': ['2'],
                'project_id': str(self.proj_id),
                'stage_id': str(self.stage_id),
                'date': '2026-01-12',
            },
        )
        self.assertIn('cannot be edited here', resp.get_data(as_text=True))
        with self.app.app_context():
            self.assertEqual(db.session.get(Delivery, did).quantity, 3.0)

    def test_po_price_edit_reprices_all_linked_usages(self):
        # Booked at the old rate of 500: 4 used here (real form post) ...
        self.form(
            '/hdc/purchase-v2/delivered',
            purchase_id=str(self.po_id),
            project_id=str(self.proj_id),
            stage_id=str(self.stage_id),
            quantity='10',
        )
        self._usage_form(4)
        # ... 3 used at a second project (planted at the same old rate),
        # plus controls that must NOT be repriced: an unlinked (no-PO)
        # usage and a void usage.
        proj_b, stage_b = self._plant_other_scope(2)
        with self.app.app_context():
            db.session.add(UsageLogV2(
                purchase_id=self.po_id, material_id=self.mat_id,
                project_id=proj_b, stage_id=stage_b,
                quantity=3.0, cost=1500.0, is_void=False))
            db.session.add(UsageLogV2(
                purchase_id=self.po_id, material_id=self.mat_id,
                project_id=self.proj_id, stage_id=self.stage_id,
                quantity=2.0, cost=999.0, is_void=True))
            db.session.commit()

        # Edit the PO price 500 -> 600 through the web form.
        self.form(
            f'/hdc/purchase-v2/purchases/{self.po_id}/edit',
            supplier_id=str(self.sup_id),
            material_id=str(self.mat_id),
            unit_price='600',
            quantity='10',
            payment_status='unpaid',
        )
        with self.app.app_context():
            po = db.session.get(PurchaseV2, self.po_id)
            self.assertEqual(po.unit_price, 600.0)
            self.assertEqual(po.total_amount, 6000.0)
            live_linked = (UsageLogV2.query
                           .filter(UsageLogV2.purchase_id == self.po_id,
                                   UsageLogV2.is_void == False)  # noqa: E712
                           .order_by(UsageLogV2.id).all())
            self.assertEqual([r.cost for r in live_linked], [2400.0, 1800.0])
            # Unlinked and void rows are history/unrelated: untouched.
            unlinked = UsageLogV2.query.filter(UsageLogV2.purchase_id.is_(None)).one()
            self.assertEqual(unlinked.cost, 1000.0)
            voided = UsageLogV2.query.filter(UsageLogV2.is_void == True).one()  # noqa: E712
            self.assertEqual(voided.cost, 999.0)
            # Sections that read usage/Purchase totals now agree: site
            # stock in scope A is 10 delivered - 4 used = 6 at the new
            # weighted rate of 600.
            from hdc.services.project_costs import project_material_stock_value
            self.assertEqual(project_material_stock_value(self.proj_id), 3600.0)

    def test_api_po_price_put_reprices_usages_and_reports_delta(self):
        self._plant_delivery(self.proj_id, self.stage_id, 10)
        payload = self.api('/api/v2/purchase/usage', {
            'purchase_id': self.po_id,
            'material_id': self.mat_id,
            'project_id': self.proj_id,
            'stage_id': self.stage_id,
            'quantity': 5,
        })
        self.assertTrue(payload['ok'])
        with self.app.app_context():
            self.assertEqual(
                UsageLogV2.query.filter_by(is_void=False).one().cost, 2500.0)

        payload = self.api(
            f'/api/v2/purchase/purchases/{self.po_id}',
            {
                'supplier_id': self.sup_id,
                'material_id': self.mat_id,
                'unit_price': 700,
                'quantity': 10,
                'payment_status': 'unpaid',
            },
            method='PUT',
        )
        self.assertTrue(payload['ok'])
        self.assertEqual(payload['total_amount'], 7000.0)
        self.assertEqual(payload['usage_costs_updated'], 1)
        self.assertEqual(payload['usage_cost_delta'], 1000.0)
        with self.app.app_context():
            self.assertEqual(
                UsageLogV2.query.filter_by(is_void=False).one().cost, 3500.0)

    def test_repair_stale_usage_costs_fixes_pre_sync_rows(self):
        # Rows from before edit-time sync: the PO rate is already 600 but
        # live usages still carry the old 500-rate cost (the PO#152 case).
        with self.app.app_context():
            po = db.session.get(PurchaseV2, self.po_id)
            po.unit_price = 600.0
            po.total_amount = 6000.0
            db.session.add_all([
                UsageLogV2(purchase_id=self.po_id, material_id=self.mat_id,
                           project_id=self.proj_id, stage_id=self.stage_id,
                           quantity=4.0, cost=2000.0, is_void=False),
                UsageLogV2(purchase_id=self.po_id, material_id=self.mat_id,
                           project_id=self.proj_id, stage_id=self.stage_id,
                           quantity=3.0, cost=1500.0, is_void=False),
                UsageLogV2(purchase_id=self.po_id, material_id=self.mat_id,
                           project_id=self.proj_id, stage_id=self.stage_id,
                           quantity=1.0, cost=999.0, is_void=True),
                UsageLogV2(purchase_id=None, material_id=self.mat_id,
                           project_id=self.proj_id, stage_id=self.stage_id,
                           quantity=2.0, cost=1000.0, is_void=False),
            ])
            db.session.commit()

            updated, delta = repair_stale_usage_costs()
            db.session.commit()
            self.assertEqual(updated, 2)
            self.assertEqual(delta, 700.0)
            live = (UsageLogV2.query
                    .filter(UsageLogV2.purchase_id == self.po_id,
                            UsageLogV2.is_void == False)  # noqa: E712
                    .order_by(UsageLogV2.id).all())
            self.assertEqual([r.cost for r in live], [2400.0, 1800.0])
            # Idempotent: a second pass finds nothing to fix.
            self.assertEqual(repair_stale_usage_costs(), (0, 0.0))
            db.session.commit()
            # Void and unlinked rows are not related rows: untouched.
            self.assertEqual(
                UsageLogV2.query.filter(UsageLogV2.is_void == True).one().cost, 999.0)  # noqa: E712
            self.assertEqual(
                UsageLogV2.query.filter(UsageLogV2.purchase_id.is_(None)).one().cost, 1000.0)

            # The startup self-heal path fixes a freshly-staled row and
            # commits on its own (this is what runs on deploy).
            import hdc.extensions as hdc_ext
            live[0].cost = 2000.0
            db.session.commit()
            stale_id = live[0].id
            hdc_ext._USAGE_COST_REPAIR_DONE = False
            hdc_ext._repair_stale_usage_costs_once()
            db.session.expire_all()
            self.assertEqual(db.session.get(UsageLogV2, stale_id).cost, 2400.0)

    def test_purchases_list_filters_by_delivery_project_and_stage(self):
        # Second project/stage + two extra POs: one delivered only there,
        # one never delivered anywhere. PO A (setUp) is split across both.
        with self.app.app_context():
            proj_b = Project(name='Filter Site B', project_code='FLT-02')
            db.session.add(proj_b)
            db.session.flush()
            stage_b = Stage(project_id=proj_b.id, name='Filter Stage B')
            mat_b = MaterialV2(name='Filter Sand', unit='CFT')
            mat_c = MaterialV2(name='Filter Steel', unit='KG')
            db.session.add_all([stage_b, mat_b, mat_c])
            db.session.flush()
            po_b = PurchaseV2(supplier_id=self.sup_id, material_id=mat_b.id,
                              quantity=5.0, unit_price=100.0, total_amount=500.0,
                              payment_status='unpaid')
            po_c = PurchaseV2(supplier_id=self.sup_id, material_id=mat_c.id,
                              quantity=2.0, unit_price=50.0, total_amount=100.0,
                              payment_status='unpaid')
            db.session.add_all([po_b, po_c])
            db.session.flush()
            db.session.add_all([
                Delivery(purchase_id=self.po_id, material_id=self.mat_id,
                         project_id=self.proj_id, stage_id=self.stage_id, quantity=4.0),
                Delivery(purchase_id=self.po_id, material_id=self.mat_id,
                         project_id=proj_b.id, stage_id=stage_b.id, quantity=3.0),
                Delivery(purchase_id=po_b.id, material_id=mat_b.id,
                         project_id=proj_b.id, stage_id=stage_b.id, quantity=5.0),
            ])
            db.session.commit()
            ids = {
                'po_a': self.po_id, 'po_b': po_b.id, 'po_c': po_c.id,
                'proj_a': self.proj_id, 'stage_a': self.stage_id,
                'proj_b': proj_b.id, 'stage_b': stage_b.id,
            }

        def body(params):
            resp = self.client.get('/hdc/purchase-v2/purchases?' + params)
            self.assertEqual(resp.status_code, 200)
            return resp.get_data(as_text=True)

        def has_row(html, po_id):
            return f'#{po_id}<' in html

        # No filter: every PO renders; delivered-to scopes show on rows.
        all_body = body('')
        for key in ('po_a', 'po_b', 'po_c'):
            self.assertTrue(has_row(all_body, ids[key]), key)
        self.assertIn('Batch Site — Foundation', all_body)
        self.assertIn('Filter Site B — Filter Stage B', all_body)

        # Project A only: PO A (PO B never went there; PO C went nowhere).
        proj_a_body = body(f"project_id={ids['proj_a']}")
        self.assertTrue(has_row(proj_a_body, ids['po_a']))
        self.assertFalse(has_row(proj_a_body, ids['po_b']))
        self.assertFalse(has_row(proj_a_body, ids['po_c']))

        # Project B + its stage: split PO A and PO B, not undelivered PO C.
        proj_b_body = body(f"project_id={ids['proj_b']}&stage_id={ids['stage_b']}")
        self.assertTrue(has_row(proj_b_body, ids['po_a']))
        self.assertTrue(has_row(proj_b_body, ids['po_b']))
        self.assertFalse(has_row(proj_b_body, ids['po_c']))

        # Stage A alone (stage implies its project): only PO A.
        stage_a_body = body(f"stage_id={ids['stage_a']}")
        self.assertTrue(has_row(stage_a_body, ids['po_a']))
        self.assertFalse(has_row(stage_a_body, ids['po_b']))
        # Stage options carry their project for the dependent dropdown.
        self.assertIn('data-project-id=', stage_a_body)

    def test_purchase_creation_requires_project_and_stage(self):
        base = dict(supplier_id=str(self.sup_id), payment_status='unpaid',
                    material_id=str(self.mat_id), quantity='3', unit_price='700')
        # Without the scope the purchase must not be created at all.
        resp = self.client.post('/hdc/purchase-v2/purchases',
                                data=dict(base, _csrf_token=self.token),
                                follow_redirects=True)
        self.assertIn('Valid project is required for purchase.',
                      resp.get_data(as_text=True))
        with self.app.app_context():
            self.assertEqual(
                PurchaseV2.query.filter(PurchaseV2.unit_price == 700).count(), 0)
        # With project+stage it is created and bound to that scope.
        self.form('/hdc/purchase-v2/purchases',
                  **dict(base, project_id=str(self.proj_id),
                         stage_id=str(self.stage_id)))
        with self.app.app_context():
            row = PurchaseV2.query.filter_by(unit_price=700).one()
            self.assertEqual(row.project_id, self.proj_id)
            self.assertEqual(row.stage_id, self.stage_id)
            self.bound_po_id = row.id

        # A delivery against the bound PO must go to its scope.
        with self.app.app_context():
            proj_b = Project(name='Other Site', project_code='OTHER-01')
            db.session.add(proj_b)
            db.session.flush()
            stage_b = Stage(project_id=proj_b.id, name='Other Stage')
            db.session.add(stage_b)
            db.session.commit()
            other_proj, other_stage = proj_b.id, stage_b.id
        resp = self.client.post(
            '/hdc/purchase-v2/delivered',
            data={'_csrf_token': self.token, 'purchase_id': str(self.bound_po_id),
                  'project_id': str(other_proj), 'stage_id': str(other_stage),
                  'quantity': '1'},
            follow_redirects=True)
        self.assertIn('different project', resp.get_data(as_text=True))
        with self.app.app_context():
            self.assertEqual(
                Delivery.query.filter_by(purchase_id=self.bound_po_id).count(), 0)
        # Correct scope is accepted.
        resp = self.client.post(
            '/hdc/purchase-v2/delivered',
            data={'_csrf_token': self.token, 'purchase_id': str(self.bound_po_id),
                  'project_id': str(self.proj_id), 'stage_id': str(self.stage_id),
                  'quantity': '2'},
            follow_redirects=True)
        self.assertRegex(resp.get_data(as_text=True), r'Delivery #\d+ recorded\.')
        with self.app.app_context():
            self.assertEqual(
                Delivery.query.filter_by(purchase_id=self.bound_po_id).count(), 1)

    def test_backfill_binds_single_scope_purchases_only(self):
        with self.app.app_context():
            proj_b = Project(name='Backfill Site B', project_code='BF-02')
            db.session.add(proj_b)
            db.session.flush()
            stage_b = Stage(project_id=proj_b.id, name='Backfill Stage B')
            db.session.add(stage_b)
            db.session.flush()
            po_split = PurchaseV2(supplier_id=self.sup_id, material_id=self.mat_id,
                                  quantity=6.0, unit_price=100.0, total_amount=600.0,
                                  payment_status='unpaid')
            po_none = PurchaseV2(supplier_id=self.sup_id, material_id=self.mat_id,
                                 quantity=1.0, unit_price=100.0, total_amount=100.0,
                                 payment_status='unpaid')
            db.session.add_all([po_split, po_none])
            db.session.flush()
            db.session.add_all([
                Delivery(purchase_id=self.po_id, material_id=self.mat_id,
                         project_id=self.proj_id, stage_id=self.stage_id, quantity=4.0),
                Delivery(purchase_id=po_split.id, material_id=self.mat_id,
                         project_id=self.proj_id, stage_id=self.stage_id, quantity=3.0),
                Delivery(purchase_id=po_split.id, material_id=self.mat_id,
                         project_id=proj_b.id, stage_id=stage_b.id, quantity=3.0),
            ])
            db.session.commit()
            split_id, none_id = po_split.id, po_none.id

            bound = backfill_purchase_project_scopes()
            db.session.commit()
            self.assertGreaterEqual(bound, 1)
            single = db.session.get(PurchaseV2, self.po_id)
            self.assertEqual(single.project_id, self.proj_id)
            self.assertEqual(single.stage_id, self.stage_id)
            split = db.session.get(PurchaseV2, split_id)
            self.assertIsNone(split.project_id)
            self.assertIsNone(split.stage_id)
            none_po = db.session.get(PurchaseV2, none_id)
            self.assertIsNone(none_po.project_id)

    def test_purchases_filter_includes_bound_undelivered_po(self):
        with self.app.app_context():
            bound = PurchaseV2(supplier_id=self.sup_id, material_id=self.mat_id,
                               project_id=self.proj_id, stage_id=self.stage_id,
                               quantity=8.0, unit_price=250.0, total_amount=2000.0,
                               payment_status='unpaid')
            db.session.add(bound)
            db.session.commit()
            bound_id = bound.id
        body_a = self.client.get(
            f'/hdc/purchase-v2/purchases?project_id={self.proj_id}').get_data(as_text=True)
        self.assertIn(f'#{bound_id}<', body_a)
        body_b = self.client.get(
            f'/hdc/purchase-v2/purchases?project_id={self.proj_id + 1000}').get_data(as_text=True)
        self.assertNotIn(f'#{bound_id}<', body_b)

    def test_stock_view_reconciles_purchased_delivered_used_balance(self):
        with self.app.app_context():
            bound = PurchaseV2(supplier_id=self.sup_id, material_id=self.mat_id,
                               project_id=self.proj_id, stage_id=self.stage_id,
                               quantity=10.0, unit_price=500.0, total_amount=5000.0,
                               payment_status='unpaid')
            db.session.add(bound)
            db.session.flush()
            db.session.add(Delivery(purchase_id=bound.id, material_id=self.mat_id,
                                    project_id=self.proj_id, stage_id=self.stage_id,
                                    quantity=10.0))
            db.session.commit()
            bound_id = bound.id
        payload = self.api('/api/v2/purchase/usage', {
            'purchase_id': bound_id,
            'material_id': self.mat_id,
            'project_id': self.proj_id,
            'stage_id': self.stage_id,
            'quantity': 4,
        })
        self.assertTrue(payload['ok'])
        body = self.client.get(
            f'/hdc/purchase-v2/stock?project_id={self.proj_id}').get_data(as_text=True)
        self.assertIn('Purchased Rs', body)
        self.assertIn('Balance Rs', body)
        # Purchased 10 x 500 = 5,000; used 4 x 500 = 2,000; balance 3,000.
        self.assertIn('Rs 5,000', body)
        self.assertIn('Rs 2,000', body)
        self.assertIn('Rs 3,000', body)

    def test_supplier_project_statement_totals_and_expandable_entries(self):
        with self.app.app_context():
            sup_b = Supplier(name='Stmt Supplier B')
            mat = MaterialV2(name='Stmt Cement', unit='BAG')
            db.session.add_all([sup_b, mat])
            db.session.flush()
            po1 = PurchaseV2(supplier_id=self.sup_id, material_id=mat.id,
                             project_id=self.proj_id, stage_id=self.stage_id,
                             quantity=10.0, unit_price=500.0, total_amount=5000.0,
                             payment_status='unpaid', date=date(2026, 3, 1))
            po2 = PurchaseV2(supplier_id=sup_b.id, material_id=mat.id,
                             project_id=self.proj_id, stage_id=self.stage_id,
                             quantity=5.0, unit_price=600.0, total_amount=3000.0,
                             payment_status='unpaid', date=date(2026, 3, 2))
            db.session.add_all([po1, po2])
            db.session.flush()
            db.session.add_all([
                Delivery(purchase_id=po1.id, material_id=mat.id,
                         project_id=self.proj_id, stage_id=self.stage_id,
                         quantity=6.0, date=date(2026, 3, 5)),
                Delivery(purchase_id=po1.id, material_id=mat.id,
                         project_id=self.proj_id, stage_id=self.stage_id,
                         quantity=4.0, date=date(2026, 3, 12)),
                Delivery(purchase_id=po2.id, material_id=mat.id,
                         project_id=self.proj_id, stage_id=self.stage_id,
                         quantity=3.0, date=date(2026, 4, 5)),
                UsageLogV2(purchase_id=po1.id, material_id=mat.id,
                           project_id=self.proj_id, stage_id=self.stage_id,
                           quantity=4.0, cost=2000.0, date=date(2026, 3, 10)),
            ])
            db.session.commit()
            ids = {'sup_a': self.sup_id, 'sup_b': sup_b.id, 'mat': mat.id}

        def body(params):
            resp = self.client.get('/hdc/purchase-v2/supplier-project-statement?' + params)
            self.assertEqual(resp.status_code, 200)
            return resp.get_data(as_text=True)

        # Bare page renders (crawl safety) with no filters required.
        self.assertEqual(self.client.get(
            '/hdc/purchase-v2/supplier-project-statement').status_code, 200)

        # Supplier A + project + March: PO1 only (PO2 is another supplier).
        march = body(f"supplier_id={ids['sup_a']}&project_id={self.proj_id}"
                     "&date_from=2026-03-01&date_to=2026-03-31")
        self.assertIn('Stmt Cement', march)
        self.assertIn('Purchased: Rs 5,000', march)
        self.assertIn('Rs 2,000', march)   # used
        self.assertIn('Rs 3,000', march)   # balance
        self.assertIn('Fully delivered', march)
        self.assertIn('Partly used', march)
        # Expandable entry history: two deliveries + one usage, with dates.
        self.assertIn('2 deliveries · 1 usages', march)
        self.assertIn(f"stmt-entries-{ids['mat']}", march)
        self.assertIn('2026-03-05', march)
        self.assertIn('2026-03-12', march)
        self.assertIn('2026-03-10', march)
        # Supplier B's April delivery is outside this statement entirely.
        self.assertNotIn('2026-04-05', march)

        # April-only range for supplier A: nothing happened, item absent.
        # (The material name still appears in the Material filter dropdown,
        # so check only the statement table below that heading.)
        april = body(f"supplier_id={ids['sup_a']}&project_id={self.proj_id}"
                     "&date_from=2026-04-01&date_to=2026-04-30")
        april_table = april.split('Material Statement', 1)[-1]
        self.assertNotIn('Stmt Cement', april_table)
        self.assertIn('No material data', april_table)

        # Supplier B, no date range: PO2 partly delivered, unused.
        sup_b_body = body(f"supplier_id={ids['sup_b']}&project_id={self.proj_id}")
        self.assertIn('Purchased: Rs 3,000', sup_b_body)
        self.assertIn('Partly delivered', sup_b_body)
        self.assertIn('Unused', sup_b_body)
        self.assertIn('2026-04-05', sup_b_body)
        self.assertIn('Rs 1,800', sup_b_body)  # delivered 3 x 600 = balance

    def test_supplier_project_statement_material_and_quick_views(self):
        # Four items in four different situations, same supplier/project:
        # A partly used (balance left, delivery pending),
        # B purchased but never delivered,
        # C fully delivered and fully used,
        # D delivered but never used (delivery pending).
        with self.app.app_context():
            mats = {key: MaterialV2(name=f'QV {label}', unit='PCS')
                    for key, label in [('a', 'Alpha'), ('b', 'Bravo'),
                                       ('c', 'Charlie'), ('d', 'Delta')]}
            db.session.add_all(mats.values())
            db.session.flush()

            def po(mat, qty, rate, day):
                row = PurchaseV2(supplier_id=self.sup_id, material_id=mat.id,
                                 project_id=self.proj_id, stage_id=self.stage_id,
                                 quantity=qty, unit_price=rate,
                                 total_amount=qty * rate,
                                 payment_status='unpaid', date=date(2026, 5, day))
                db.session.add(row)
                db.session.flush()
                return row

            po_a = po(mats['a'], 10.0, 500.0, 1)   # del 6, used 4 -> bal 2
            po_b = po(mats['b'], 5.0, 600.0, 1)    # del 0         -> pending
            po_c = po(mats['c'], 8.0, 100.0, 1)    # del 8, used 8 -> done
            po_d = po(mats['d'], 5.0, 200.0, 1)    # del 3, used 0 -> bal 3
            db.session.add_all([
                Delivery(purchase_id=po_a.id, material_id=mats['a'].id,
                         project_id=self.proj_id, stage_id=self.stage_id,
                         quantity=6.0, date=date(2026, 5, 2)),
                Delivery(purchase_id=po_c.id, material_id=mats['c'].id,
                         project_id=self.proj_id, stage_id=self.stage_id,
                         quantity=8.0, date=date(2026, 5, 2)),
                Delivery(purchase_id=po_d.id, material_id=mats['d'].id,
                         project_id=self.proj_id, stage_id=self.stage_id,
                         quantity=3.0, date=date(2026, 5, 2)),
                UsageLogV2(purchase_id=po_a.id, material_id=mats['a'].id,
                           project_id=self.proj_id, stage_id=self.stage_id,
                           quantity=4.0, cost=2000.0, date=date(2026, 5, 3)),
                UsageLogV2(purchase_id=po_c.id, material_id=mats['c'].id,
                           project_id=self.proj_id, stage_id=self.stage_id,
                           quantity=8.0, cost=800.0, date=date(2026, 5, 3)),
            ])
            db.session.commit()
            ids = {k: v.id for k, v in mats.items()}
            base = f"supplier_id={self.sup_id}&project_id={self.proj_id}"

        def section(params):
            resp = self.client.get('/hdc/purchase-v2/supplier-project-statement?' + params)
            self.assertEqual(resp.status_code, 200)
            text = resp.get_data(as_text=True)
            # Material names also live in the filter dropdown; the table
            # and pills start after the "Material Statement" heading.
            return text, text.split('Material Statement', 1)[-1]

        # Pill counts over the full scope: all 4 purchased, 3 delivered,
        # 2 used, 2 unused (A + D), 3 pending (A + B + D).
        _, sec = section(base)
        for label, count in [('All Items (4)', None), ('Purchased (4)', None),
                             ('Delivered (3)', None), ('Used (2)', None),
                             ('Unused (2)', None), ('Pending Delivery (3)', None)]:
            self.assertIn(label, sec)

        cases = [
            ('purchased', {ids['a'], ids['b'], ids['c'], ids['d']}),
            ('delivered', {ids['a'], ids['c'], ids['d']}),
            ('used', {ids['a'], ids['c']}),
            ('unused', {ids['a'], ids['d']}),
            ('pending', {ids['a'], ids['b'], ids['d']}),
        ]
        names = {ids['a']: 'QV Alpha', ids['b']: 'QV Bravo',
                 ids['c']: 'QV Charlie', ids['d']: 'QV Delta'}
        for view, present in cases:
            _, sec = section(f"{base}&view={view}")
            for mid, name in names.items():
                if mid in present:
                    self.assertIn(name, sec, f'{view}: {name} should show')
                else:
                    self.assertNotIn(name, sec, f'{view}: {name} should hide')

        # Unused view: header totals match only the visible rows.
        # A balance 2 x 500 = 1,000; D balance 3 x 200 = 600 -> 1,600.
        full, _ = section(f"{base}&view=unused")
        self.assertIn('Balance: Rs 1,600', full)
        self.assertIn(f'supplier_id={self.sup_id}', full)
        self.assertIn('view=unused', full)

        # Material filter isolates one item, and combines with views.
        _, sec = section(f"{base}&material_id={ids['c']}")
        self.assertIn('QV Charlie', sec)
        for name in names.values():
            if name != 'QV Charlie':
                self.assertNotIn(name, sec)
        _, sec = section(f"{base}&material_id={ids['a']}&view=unused")
        self.assertIn('QV Alpha', sec)
        _, sec = section(f"{base}&material_id={ids['c']}&view=unused")
        self.assertNotIn('QV Charlie', sec)
        self.assertIn('No material data', sec)

        # Unknown view falls back to all items instead of erroring.
        _, sec = section(f"{base}&view=bogus")
        for name in names.values():
            self.assertIn(name, sec)

    def test_project_story_reads_in_sequence(self):
        from hdc.models.accounts import OwnerPayment
        with self.app.app_context():
            mat = MaterialV2(name='Story Cement', unit='BAG')
            db.session.add(mat)
            db.session.flush()
            po = PurchaseV2(supplier_id=self.sup_id, material_id=mat.id,
                            project_id=self.proj_id, stage_id=self.stage_id,
                            quantity=10.0, unit_price=500.0, total_amount=5000.0,
                            payment_status='unpaid', date=date(2026, 3, 1))
            db.session.add(po)
            db.session.flush()
            db.session.add_all([
                Delivery(purchase_id=po.id, material_id=mat.id,
                         project_id=self.proj_id, stage_id=self.stage_id,
                         quantity=6.0, date=date(2026, 3, 5)),
                UsageLogV2(purchase_id=po.id, material_id=mat.id,
                           project_id=self.proj_id, stage_id=self.stage_id,
                           quantity=4.0, cost=2000.0, date=date(2026, 3, 10)),
                UsageLogV2(purchase_id=po.id, material_id=mat.id,
                           project_id=self.proj_id, stage_id=self.stage_id,
                           quantity=9.0, cost=4500.0, date=date(2026, 3, 2),
                           is_void=True),
                OwnerPayment(project_id=self.proj_id, amount=100000.0,
                             date=date(2026, 3, 8), remarks='First instalment'),
            ])
            db.session.commit()

        resp = self.client.get(f'/hdc/projects/{self.proj_id}/story')
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn('01 March 2026', body)
        self.assertIn('Ordered: Rs 5,000', body)
        self.assertIn('Used: Rs 2,000', body)
        self.assertIn('Client paid: Rs 100,000', body)
        i_ordered = body.index('Ordered 10.00 BAG Story Cement')
        i_received = body.index('Received 6.00 BAG Story Cement')
        i_paid = body.index('Client paid Rs 100,000')
        i_used = body.index('Used 4.00 BAG Story Cement')
        self.assertLess(i_ordered, i_received)
        self.assertLess(i_received, i_paid)
        self.assertLess(i_paid, i_used)
        # Voided usage never enters the story.
        self.assertNotIn('Used 9.00 BAG Story Cement', body)

        # Newest-first flips the reading order.
        resp = self.client.get(f'/hdc/projects/{self.proj_id}/story?order=new')
        self.assertEqual(resp.status_code, 200)
        body_new = resp.get_data(as_text=True)
        self.assertLess(body_new.index('Used 4.00 BAG Story Cement'),
                        body_new.index('Ordered 10.00 BAG Story Cement'))

        # The project page carries the one-button way in.
        resp = self.client.get(f'/hdc/projects/{self.proj_id}')
        self.assertEqual(resp.status_code, 200)
        self.assertIn(f'/hdc/projects/{self.proj_id}/story',
                      resp.get_data(as_text=True))


if __name__ == '__main__':
    unittest.main()
