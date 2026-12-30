#!/usr/bin/env python3
"""Schema-drift self-heal for existing production databases.

Production returned HTTP 500 on the Cashflow Register with::

    psycopg.errors.UndefinedColumn: column
    hdc_cash_flow_entry.attachment_uri does not exist

The model had gained ``attachment_uri``/``attachment_name`` after the
production database was created, and nothing re-ran the additive schema
healing on existing databases (the runtime check returned as soon as the
``hdc_user`` table existed, and the lightweight bootstrap path only
hand-patched a few known columns).  Fresh installs worked; upgraded
databases 500'd page by page.

Locked in here:

* ``ensure_additive_schema_once`` restores dropped columns generically
  (not just the cashflow ones) and is a no-op the second time.
* A normal authenticated request to the register page self-heals the
  drift and returns 200 instead of raising UndefinedColumn.

Run with:
    HDC_BOOTSTRAP_ADMIN_PASSWORD='Admin@1234' \\
        python -m unittest tests.test_schema_heal -v
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
sys.path.insert(0, os.path.dirname(__file__))

os.environ.setdefault('HDC_ENV', 'test')
os.environ.setdefault('HDC_SECRET_KEY', 'unit-test-secret')
os.environ.setdefault('HDC_BOOTSTRAP_ADMIN_PASSWORD', 'Admin@1234')

from qa_support import create_test_app                                      # noqa: E402
from hdc.extensions import db                                      # noqa: E402
from hdc.core.postgres import (                                   # noqa: E402
    _ADDITIVE_HEALED_DATABASES, ensure_additive_schema_once,
)
from sqlalchemy import inspect as sa_inspect, text                # noqa: E402

ADMIN_PASSWORD = os.environ['HDC_BOOTSTRAP_ADMIN_PASSWORD']


class SchemaHealTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='hdc-heal-')
        self.app = create_test_app({'HDC_INSTANCE_DIR': self.tmp.name, 'TESTING': True})
        self.ctx = self.app.app_context()
        self.ctx.push()
        self.client = self.app.test_client()
        self._login()
        _ADDITIVE_HEALED_DATABASES.clear()

    def tearDown(self):
        _ADDITIVE_HEALED_DATABASES.clear()
        db.session.remove()
        db.engine.dispose()
        self.ctx.pop()
        self.tmp.cleanup()

    def _login(self):
        self.client.get('/hdc/login')
        with self.client.session_transaction() as session:
            token = session['_csrf_token']
        resp = self.client.post('/hdc/login', data={
            'username': 'admin', 'password': ADMIN_PASSWORD, '_csrf_token': token})
        self.assertEqual(resp.status_code, 302)

    # ── helpers ──────────────────────────────────────────────────────────────

    def _columns(self, table):
        return {c['name'] for c in sa_inspect(db.engine).get_columns(table)}

    def _drop_column(self, table, column):
        with db.engine.begin() as conn:
            conn.execute(text(f'ALTER TABLE {table} DROP COLUMN {column}'))
        db.session.expire_all()
        self.assertNotIn(column, self._columns(table))
        _ADDITIVE_HEALED_DATABASES.clear()

    # ── tests ────────────────────────────────────────────────────────────────

    def test_heal_restores_dropped_columns_generically(self):
        self._drop_column('hdc_cash_flow_entry', 'attachment_uri')
        self._drop_column('hdc_cash_flow_entry', 'attachment_name')
        self._drop_column('hdc_supplier', 'phone')

        self.assertTrue(ensure_additive_schema_once())

        self.assertIn('attachment_uri', self._columns('hdc_cash_flow_entry'))
        self.assertIn('attachment_name', self._columns('hdc_cash_flow_entry'))
        self.assertIn('phone', self._columns('hdc_supplier'))

        # Once per process per database: the second call is a no-op.
        self.assertFalse(ensure_additive_schema_once())

    def test_register_page_self_heals_instead_of_500(self):
        """The exact production failure: UndefinedColumn on the register."""
        self._drop_column('hdc_cash_flow_entry', 'attachment_uri')
        self._drop_column('hdc_cash_flow_entry', 'attachment_name')

        resp = self.client.get('/hdc/accounts/cashflow/register')
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True)[:300])
        self.assertIn('attachment_uri', self._columns('hdc_cash_flow_entry'))
        self.assertIn('attachment_name', self._columns('hdc_cash_flow_entry'))

    def test_heal_on_complete_schema_is_harmless(self):
        self.assertTrue(ensure_additive_schema_once())
        self.assertFalse(ensure_additive_schema_once())
        resp = self.client.get('/hdc/accounts/cashflow/register')
        self.assertEqual(resp.status_code, 200)


if __name__ == '__main__':
    unittest.main()
