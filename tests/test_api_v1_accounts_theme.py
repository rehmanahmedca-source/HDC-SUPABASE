"""Accounts the owner makes himself + app-wide theme presets.

Pins:
- POST /api/v1/money/accounts creates Cash-in-Hand / Bank accounts
  with an allotted classification (category/subcategory/type +
  channel) through the legacy _create_account validation; invalid
  combinations and duplicate names refused with nothing created;
- PATCH rename/reclassify (incl. name clash 409); Void/Restore
  symmetry with include_void listing;
- GET /money/account-categories serves the classification tree;
- /v2/accounts renders; theme wiring present in both shells
  (shared hdc_theme storage: legacy base picker + preset CSS,
  v2 pre-paint script + picker).
"""

from pathlib import Path

from tests.qa_support import IsolatedAppTest

ROOT = Path(__file__).resolve().parents[1]


class ApiV1AccountsThemeTest(IsolatedAppTest):
    def _post(self, url, payload):
        return self.client.post(url, json=payload,
                                headers={'X-CSRFToken': self.token})

    def _patch(self, url, payload):
        return self.client.patch(url, json=payload,
                                 headers={'X-CSRFToken': self.token})

    def _cash_payload(self, **kw):
        payload = {
            'name': 'Cash in Hand — Site',
            'category': 'Assets', 'subcategory': 'Cash',
            'account_class_type': 'Main Cash',
            'opening_balance_minor': 500000,
        }
        payload.update(kw)
        return payload

    # -- create -------------------------------------------------------
    def test_create_cash_account_with_category(self):
        resp = self._post('/api/v1/money/accounts', self._cash_payload())
        self.assertEqual(resp.status_code, 201, resp.get_data(as_text=True))
        data = resp.get_json()['data']
        self.assertEqual(data['type'], 'cash')
        self.assertEqual(data['category'], 'Assets')
        self.assertEqual(data['subcategory'], 'Cash')
        self.assertEqual(data['account_class_type'], 'Main Cash')
        self.assertEqual(data['channel'], 'cash')
        self.assertEqual(data['balance_minor'], 500000)

        listing = self.client.get('/api/v1/money/accounts').get_json()['data']
        mine = [a for a in listing if a['id'] == data['id']]
        self.assertEqual(len(mine), 1)

    def test_bank_account_requires_bank_details(self):
        payload = {
            'name': 'Meezan Current', 'category': 'Assets',
            'subcategory': 'Bank', 'account_class_type': 'Operating Bank',
        }
        resp = self._post('/api/v1/money/accounts', payload)
        self.assertEqual(resp.status_code, 400)

        payload.update(bank_name='Meezan Bank',
                       account_number='PK12MEZN000123456789')
        resp = self._post('/api/v1/money/accounts', payload)
        self.assertEqual(resp.status_code, 201, resp.get_data(as_text=True))
        data = resp.get_json()['data']
        self.assertEqual(data['type'], 'bank')
        self.assertEqual(data['channel'], 'bank')
        self.assertEqual(data['bank_name'], 'Meezan Bank')
        self.assertEqual(data['account_number_last4'], '6789')
        self.assertNotIn('123456789', str(data))

    def test_invalid_classification_and_duplicate_refused(self):
        bad = self._cash_payload(account_class_type='Operating Bank')
        resp = self._post('/api/v1/money/accounts', bad)
        self.assertEqual(resp.status_code, 400)
        listing = self.client.get('/api/v1/money/accounts').get_json()['data']
        self.assertEqual(
            [a for a in listing if a['name'].startswith('Cash in Hand')], [])

        ok = self._post('/api/v1/money/accounts', self._cash_payload())
        self.assertEqual(ok.status_code, 201)
        dup = self._post('/api/v1/money/accounts', self._cash_payload())
        self.assertEqual(dup.status_code, 400)

    def test_categories_endpoint(self):
        resp = self.client.get('/api/v1/money/account-categories')
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()['data']
        self.assertIn('Cash', data['tree']['Assets']['subcategories'])
        self.assertIn('Bank', data['tree']['Assets']['subcategories'])
        self.assertIn('bank', data['channels'])
        self.assertIn('cash', data['channels'])

    # -- update / void ----------------------------------------------------
    def test_patch_and_void_restore(self):
        created = self._post(
            '/api/v1/money/accounts', self._cash_payload()).get_json()['data']
        other = self._post(
            '/api/v1/money/accounts',
            self._cash_payload(name='Petty Cash Box')).get_json()['data']

        # Rename clash → 409.
        resp = self._patch(f"/api/v1/money/accounts/{other['id']}",
                           {'name': 'Cash in Hand — Site'})
        self.assertEqual(resp.status_code, 409)

        # Rename + reclassify works.
        resp = self._patch(f"/api/v1/money/accounts/{created['id']}", {
            'name': 'Site Cash Drawer', 'category': 'Assets',
            'subcategory': 'Cash', 'account_class_type': 'Petty Cash',
        })
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        self.assertEqual(resp.get_json()['data']['name'], 'Site Cash Drawer')

        # Void hides from the default list, shows with include_void.
        resp = self._post(f"/api/v1/money/accounts/{created['id']}/void", {})
        self.assertEqual(resp.status_code, 200)
        listing = self.client.get('/api/v1/money/accounts').get_json()['data']
        self.assertNotIn(created['id'], [a['id'] for a in listing])
        listing = self.client.get(
            '/api/v1/money/accounts?include_void=1').get_json()['data']
        voided = [a for a in listing if a['id'] == created['id']][0]
        self.assertTrue(voided['is_void'])

        # Double-void → 409; restore → back; double-restore → 409.
        resp = self._post(f"/api/v1/money/accounts/{created['id']}/void", {})
        self.assertEqual(resp.status_code, 409)
        resp = self._post(
            f"/api/v1/money/accounts/{created['id']}/restore", {})
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.get_json()['data']['is_void'])
        resp = self._post(
            f"/api/v1/money/accounts/{created['id']}/restore", {})
        self.assertEqual(resp.status_code, 409)

    # -- pages + theme wiring ---------------------------------------------
    def test_accounts_page_and_theme_wiring(self):
        resp = self.client.get('/v2/accounts')
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn('v2-theme-select', body)
        self.assertIn("localStorage.getItem('hdc_theme')", body)

        base = (ROOT / 'templates/hdc/shared/base.html').read_text()
        self.assertIn('id="themeSelect"', base)
        self.assertIn('value="ocean"', base)
        self.assertIn('value="forest"', base)

        css = (ROOT / 'static/hdc/css/hdc.css').read_text()
        self.assertIn('[data-theme="ocean"]', css)
        self.assertIn('[data-theme="forest"]', css)

        theme_js = (ROOT / 'static/hdc/js/core/theme.js').read_text()
        self.assertIn("'ocean'", theme_js)
        self.assertIn("'forest'", theme_js)
