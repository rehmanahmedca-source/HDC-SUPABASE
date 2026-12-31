"""Purchase form Project/Stage — searchable list-style combo boxes.

The owner reported the New Purchase Project field was a plain
dropdown with no search. It (and its dependent Stage, in both the
New Purchase form and the Edit modal) now uses the shared
combo_select widget (core/combo.js): type to search, chevron opens
the whole list, the hidden select keeps posting project_id /
stage_id exactly as before, and Stage only offers the chosen
project's stages.
"""

from hdc.extensions import db
from hdc.models import MaterialV2, Project, PurchaseV2, Stage, Supplier
from tests.qa_support import IsolatedAppTest


class PurchaseProjectComboTest(IsolatedAppTest):
    def setUp(self):
        super().setUp()
        self.login()
        with self.app.app_context():
            sup = Supplier(name='Combo Supplier')
            mat = MaterialV2(name='Combo Cement', unit='BAG')
            proj = Project(name='Combo Site', project_code='COMBO-01')
            db.session.add_all([sup, mat, proj])
            db.session.flush()
            stg = Stage(project_id=proj.id, name='Combo Slab')
            db.session.add(stg)
            db.session.commit()
            self.sup_id, self.mat_id = sup.id, mat.id
            self.proj_id, self.stage_id = proj.id, stg.id

    def test_new_purchase_project_and_stage_are_searchable_combos(self):
        resp = self.client.get('/hdc/purchase-v2/purchases')
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        body = resp.get_data(as_text=True)
        # Visible searchable inputs wired to hidden selects (strict combo).
        self.assertIn('id="newPurProjectInput"', body)
        self.assertIn('data-hdc-combo="newPurProject"', body)
        self.assertIn('data-hdc-combo-strict="true"', body)
        # List-style: chevron toggle opens the full list.
        self.assertIn('data-hdc-combo-toggle="true"', body)
        # Hidden selects keep the posting contract (names unchanged).
        self.assertIn('id="newPurProject" name="project_id"', body)
        self.assertIn('id="newPurStage" name="stage_id"', body)
        # Project options carry the code so search finds them by code too.
        self.assertIn('Combo Site (COMBO-01)', body)
        # Stage is dependent on the chosen project, options tagged.
        self.assertIn('data-hdc-depends-on="newPurProject"', body)
        self.assertIn('data-hdc-depends-key="project-id"', body)
        self.assertIn(f'data-project-id="{self.proj_id}"', body)
        # Edit modal carries the same pickers.
        self.assertIn('id="editPurProjectInput"', body)
        self.assertIn('data-hdc-depends-on="editPurProject"', body)
        # The old hand-rolled stage filtering is gone.
        self.assertNotIn('filterPurStages', body)

    def test_planned_project_is_offered_completed_is_not(self):
        # Projects are created as 'planned'; an active-only picker left
        # them (and their already-offered stages) out, so the combo
        # opened on an empty list. Closed projects stay out.
        with self.app.app_context():
            planned = Project(name='Planned Site', project_code='PLAN-01',
                              status='planned')
            done = Project(name='Finished Site', project_code='DONE-01',
                           status='completed')
            db.session.add_all([planned, done])
            db.session.flush()
            planned_stage = Stage(project_id=planned.id, name='Planned Slab')
            db.session.add(planned_stage)
            db.session.commit()
            planned_id, planned_stage_id = planned.id, planned_stage.id
        resp = self.client.get('/hdc/purchase-v2/purchases')
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        body = resp.get_data(as_text=True)
        self.assertIn('Planned Site (PLAN-01)', body)
        self.assertNotIn('Finished Site', body)
        # Honest empty message for a strict picker + stamped widget script.
        self.assertIn('No match — keep typing to search.', body)
        self.assertIn('combo.js?v=', body)
        # And a purchase for the planned project saves through the form.
        self.form('/hdc/purchase-v2/purchases',
                  supplier_id=str(self.sup_id), payment_status='unpaid',
                  project_id=str(planned_id), stage_id=str(planned_stage_id),
                  **{'material_id[]': str(self.mat_id),
                     'quantity[]': '2', 'unit_price[]': '900'})
        with self.app.app_context():
            row = PurchaseV2.query.filter_by(unit_price=900).one()
            self.assertEqual(row.project_id, planned_id)
            self.assertEqual(row.stage_id, planned_stage_id)

    def test_purchase_posts_from_combo_selects(self):
        # Exactly what the hidden combo selects post on submit.
        self.form('/hdc/purchase-v2/purchases',
                  supplier_id=str(self.sup_id), payment_status='unpaid',
                  project_id=str(self.proj_id), stage_id=str(self.stage_id),
                  **{'material_id[]': str(self.mat_id),
                     'quantity[]': '3', 'unit_price[]': '700'})
        with self.app.app_context():
            row = PurchaseV2.query.filter_by(unit_price=700).one()
            self.assertEqual(row.project_id, self.proj_id)
            self.assertEqual(row.stage_id, self.stage_id)
