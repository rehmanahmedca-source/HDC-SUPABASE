"""Client QR Code Portal API (`/hdc/api/public/project/<token>`).

Regression coverage for the payload builders against the real model
fields: UsageLogV2 stores ``quantity`` (not ``qty``) and TimeEntry has no
``date`` column (the work day comes from ``check_in``).  Either mismatch
made the endpoint 500 — rendered by the Worker as "Temporarily
Unavailable" — as soon as materials/workforce sharing was on and the
project had usage or time-entry rows.
"""
import os
from datetime import date, datetime
from unittest.mock import patch

from qa_support import IsolatedAppTest
from hdc.extensions import db
from hdc.models.accounts import OwnerPayment
from hdc.models.materials import MaterialV2, UsageLogV2
from hdc.models.projects import Project, Stage
from hdc.models.workforce import Attendance, TimeEntry, Worker

TOKEN = 'portal-token-abcdefghij'
KEY = 'test-portal-key'


class ClientPortalTest(IsolatedAppTest):
    def setUp(self):
        super().setUp()
        with self.app.app_context():
            project = Project(
                project_code='PORTAL-1', name='Portal House', client='Client',
                total_constructed_sqft=1000, owner_rate_per_sqft=1000,
                share_token=TOKEN, share_enabled=True,
                share_show_materials=True, share_show_workforce=True)
            db.session.add(project)
            db.session.flush()
            stage = Stage(project_id=project.id, name='Foundation')
            db.session.add(stage)
            db.session.add(OwnerPayment(
                project_id=project.id, amount=250000, date=date(2026, 1, 5)))
            material = MaterialV2(name='Cement Bags', unit='Nos')
            db.session.add(material)
            db.session.flush()
            db.session.add(UsageLogV2(
                material_id=material.id, project_id=project.id,
                quantity=40, date=date(2026, 1, 6), is_void=False))
            worker = Worker(worker_code='W-PORTAL-1', name='Test Worker',
                            role_type='Mason')
            db.session.add(worker)
            db.session.flush()
            db.session.add(Attendance(
                project_id=project.id, worker_id=worker.id,
                date=date(2026, 1, 6)))
            db.session.add(TimeEntry(
                project_id=project.id, worker_id=worker.id,
                check_in=datetime(2026, 1, 7, 8, 0),
                check_out=datetime(2026, 1, 7, 17, 0), is_void=False))
            db.session.commit()
            self.project_id = project.id

    def _get(self, token=TOKEN, key=KEY, env_key=KEY):
        with patch.dict(os.environ, {'PORTAL_API_KEY': env_key}):
            return self.client.get(
                f'/hdc/api/public/project/{token}',
                headers={'X-Portal-Key': key} if key else {})

    def test_payload_includes_materials_and_workforce(self):
        resp = self._get()
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True)[:400])
        data = resp.get_json()
        self.assertEqual(data['project']['name'], 'Portal House')
        self.assertEqual(data['financials']['contract_total'], 1000000)
        self.assertEqual(data['financials']['paid_total'], 250000)
        self.assertEqual(len(data['payments']), 1)
        # UsageLogV2.quantity (not .qty) feeds the materials list.
        self.assertEqual(len(data['materials']), 1)
        self.assertEqual(data['materials'][0]['qty'], 40)
        self.assertEqual(data['materials'][0]['name'], 'Cement Bags')
        # Workforce: legacy Attendance day + TimeEntry day from check_in.
        by_date = {w['date']: w for w in data['workforce']}
        self.assertEqual(by_date['2026-01-06']['total'], 1)
        self.assertEqual(by_date['2026-01-06']['roles'], {'Mason': 1})
        self.assertEqual(by_date['2026-01-07']['total'], 1)
        self.assertEqual(by_date['2026-01-07']['roles'], {'Mason': 1})

    def test_missing_server_key_returns_503(self):
        self.assertEqual(self._get(env_key='').status_code, 503)

    def test_wrong_key_returns_401(self):
        self.assertEqual(self._get(key='not-the-key').status_code, 401)

    def test_unknown_token_returns_404(self):
        self.assertEqual(self._get(token='no-such-token-123456').status_code, 404)

    def test_disabled_sharing_returns_404(self):
        with self.app.app_context():
            project = db.session.get(Project, self.project_id)
            project.share_enabled = False
            db.session.commit()
        self.assertEqual(self._get().status_code, 404)

    def test_materials_and_workforce_hidden_when_toggles_off(self):
        with self.app.app_context():
            project = db.session.get(Project, self.project_id)
            project.share_show_materials = False
            project.share_show_workforce = False
            db.session.commit()
        resp = self._get()
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertIsNone(data['materials'])
        self.assertIsNone(data['workforce'])
