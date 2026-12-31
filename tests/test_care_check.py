"""Fresh Start Phase 8 — care checks + startup-heal retirement switch.

Pins:
- stale-usage counter mirrors the heal's predicate exactly (live
  usage on live PO only; stored 999 vs expected 1,000 detected,
  fresh and voided rows ignored);
- HDC_SKIP_STARTUP_REPAIRS=1 makes the startup heal a no-op;
  unset, it re-prices as before (default behaviour unchanged);
- care summary verdicts + heal-retirement readiness flag.
"""

import os

from hdc.extensions import db
from hdc.models import (
    MaterialV2, Project, PurchaseV2, Stage, Supplier, UsageLogV2,
)
from hdc.services.care import care_summary, stale_usage_costs
from hdc.utils.dates import _pkt_today
from tests.qa_support import IsolatedAppTest


class CareCheckTest(IsolatedAppTest):
    def setUp(self):
        super().setUp()
        today = _pkt_today()
        with self.app.app_context():
            sup = Supplier(name='Phase8 Supplier')
            mat = MaterialV2(name='Phase8 Cement', unit='Bags')
            proj = Project(name='Phase8 Site', project_code='P8-01')
            db.session.add_all([sup, mat, proj])
            db.session.flush()
            stg = Stage(project_id=proj.id, name='Slab')
            po = PurchaseV2(supplier_id=sup.id, material_id=mat.id,
                            project_id=proj.id, stage_id=stg.id,
                            quantity=10.0, unit_price=500.0,
                            total_amount=5000.0, payment_status='unpaid',
                            date=today)
            void_po = PurchaseV2(supplier_id=sup.id, material_id=mat.id,
                                 project_id=proj.id, stage_id=stg.id,
                                 quantity=5.0, unit_price=500.0,
                                 total_amount=2500.0,
                                 payment_status='unpaid', date=today,
                                 is_void=True)
            db.session.add_all([stg, po, void_po])
            db.session.flush()
            db.session.add_all([
                # Stale: 2 x 500 = 1,000 expected, stored 999.
                UsageLogV2(purchase_id=po.id, material_id=mat.id,
                           project_id=proj.id, stage_id=stg.id,
                           quantity=2.0, cost=999.0, date=today),
                # Fresh: matches its PO rate exactly.
                UsageLogV2(purchase_id=po.id, material_id=mat.id,
                           project_id=proj.id, stage_id=stg.id,
                           quantity=1.0, cost=500.0, date=today),
                # Voided stale row: history, never counted or repaired.
                UsageLogV2(purchase_id=po.id, material_id=mat.id,
                           project_id=proj.id, stage_id=stg.id,
                           quantity=3.0, cost=1.0, date=today,
                           is_void=True),
                # On a void PO: skipped by the heal, so not counted.
                UsageLogV2(purchase_id=void_po.id, material_id=mat.id,
                           project_id=proj.id, stage_id=stg.id,
                           quantity=1.0, cost=1.0, date=today),
            ])
            db.session.commit()
            self.po_id = po.id
            self.stale_usage_id = db.session.query(UsageLogV2.id).filter(
                UsageLogV2.cost == 999.0).one()[0]

    def _reset_heal(self):
        import hdc.extensions as ext
        ext._USAGE_COST_REPAIR_DONE = False

    def test_stale_counter_matches_heal_predicate(self):
        with self.app.app_context():
            total, rows = stale_usage_costs()
        self.assertEqual(total, 1)
        self.assertEqual(rows[0]['usage_id'], self.stale_usage_id)
        self.assertEqual(rows[0]['stored_minor'], 99900)
        self.assertEqual(rows[0]['expected_minor'], 100000)

    def test_skip_switch_and_default_repair(self):
        from hdc.extensions import _repair_stale_usage_costs_once

        with self.app.app_context():
            # Switch ON: startup heal must not rewrite the row.
            os.environ['HDC_SKIP_STARTUP_REPAIRS'] = '1'
            try:
                self._reset_heal()
                _repair_stale_usage_costs_once()
            finally:
                os.environ.pop('HDC_SKIP_STARTUP_REPAIRS', None)
            row = db.session.get(UsageLogV2, self.stale_usage_id)
            self.assertEqual(row.cost, 999.0)

            # Switch OFF (default): heal re-prices as it always has.
            self._reset_heal()
            _repair_stale_usage_costs_once()
            db.session.expire_all()
            row = db.session.get(UsageLogV2, self.stale_usage_id)
            self.assertEqual(row.cost, 1000.0)
            total, _rows = stale_usage_costs()
            self.assertEqual(total, 0)

    def test_care_summary_verdicts(self):
        with self.app.app_context():
            summary = care_summary()
        self.assertFalse(summary['heal_retirement_ready'])
        checks = {label: status for label, _v, status in summary['checks']}
        self.assertEqual(
            checks['Stale usage costs (startup heal would re-price)'],
            'attention')
        self.assertEqual(
            checks['Duplicate idempotency keys (live)'], 'ok')
