"""Fresh Start Phase 1 — /api/v1 foundations contract.

Pins the PRD §8.3 house style on the strangler door:
- one envelope {ok, data, meta, error{code,message}} everywhere;
- health is public and enveloped;
- signed-out API calls get a 401 envelope (never a login redirect);
- lists carry the Phase 5 honesty meta (total/showing_text);
- role presets: viewer reads, operator writes, staff-role users are
  viewers (403 + forbidden code on writes, nothing created);
- the /v2 shell + demo pages serve the component bundle;
- unknown supplier story is a JSON 404, not an error page.
"""

from hdc.extensions import db
from hdc.models import Supplier
from tests.qa_support import IsolatedAppTest, establish_test_session


class ApiV1FoundationTest(IsolatedAppTest):
    def setUp(self):
        super().setUp()
        with self.app.app_context():
            a = Supplier(name='Alpha Traders')
            b = Supplier(name='Beta Supplies')
            db.session.add_all([a, b])
            db.session.commit()
            self.alpha_id, self.beta_id = a.id, b.id

    def _anon_client(self):
        client = self.app.test_client()
        with client.session_transaction() as session:
            session.clear()
        return client

    def _client_for_role(self, username, role):
        from hdc.models.auth import HDCUser
        from hdc.services import supabase_auth
        with self.app.app_context():
            user = HDCUser(username=username, role=role)
            db.session.add(user)
            db.session.flush()
            supabase_auth.provision_user(user, 'ApiV1-Phase1#2026')
            db.session.commit()
            user_id = user.id
        client = self.app.test_client()
        with client.session_transaction() as session:
            session.clear()
        establish_test_session(client, user_id, csrf_token='api-v1-csrf')
        return client

    def test_health_is_public_and_enveloped(self):
        resp = self._anon_client().get('/api/v1/health')
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertTrue(payload['ok'])
        self.assertEqual(payload['data']['status'], 'ok')
        self.assertTrue(payload['data']['db'])
        self.assertIn('meta', payload)

    def test_signed_out_api_calls_get_envelope_401(self):
        resp = self._anon_client().get('/api/v1/suppliers')
        self.assertEqual(resp.status_code, 401)
        payload = resp.get_json()
        self.assertFalse(payload['ok'])
        self.assertEqual(payload['error']['code'], 'unauthorized')

    def test_suppliers_list_search_pagination_meta(self):
        payload = self.client.get('/api/v1/suppliers').get_json()
        self.assertTrue(payload['ok'])
        self.assertEqual(payload['meta']['total'], 2)
        self.assertEqual(payload['meta']['showing_text'], 'Showing 1–2 of 2')
        self.assertEqual([s['name'] for s in payload['data']],
                         ['Alpha Traders', 'Beta Supplies'])

        payload = self.client.get('/api/v1/suppliers',
                                  query_string={'q': 'alpha'}).get_json()
        self.assertEqual(payload['meta']['total'], 1)
        self.assertEqual(payload['data'][0]['id'], self.alpha_id)

        payload = self.client.get('/api/v1/suppliers', query_string={
            'per_page': 1, 'page': 2}).get_json()
        self.assertEqual(len(payload['data']), 1)
        self.assertEqual(payload['data'][0]['id'], self.beta_id)
        self.assertEqual(payload['meta']['pages'], 2)
        self.assertEqual(payload['meta']['showing_text'], 'Showing 2–2 of 2')

    def test_create_supplier_validation_conflict_and_csrf(self):
        headers = {'X-CSRFToken': self.token}
        resp = self.client.post('/api/v1/suppliers',
                                json={'name': 'Gamma Traders'}, headers=headers)
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.get_json()['data']['name'], 'Gamma Traders')

        resp = self.client.post('/api/v1/suppliers',
                                json={'name': 'gamma traders'}, headers=headers)
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.get_json()['error']['code'], 'conflict')

        resp = self.client.post('/api/v1/suppliers',
                                json={'name': '  '}, headers=headers)
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.get_json()['error']['code'], 'validation')

        # Without the CSRF header the app-wide guard refuses the write.
        resp = self.client.post('/api/v1/suppliers', json={'name': 'NoCsrf'})
        self.assertEqual(resp.status_code, 400)

    def test_role_presets_viewer_reads_operator_writes(self):
        viewer = self._client_for_role('v1-staff', 'staff')
        resp = viewer.get('/api/v1/suppliers')
        self.assertEqual(resp.status_code, 200)

        resp = viewer.post('/api/v1/suppliers', json={'name': 'Viewer Co'},
                           headers={'X-CSRFToken': 'api-v1-csrf'})
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.get_json()['error']['code'], 'forbidden')
        with self.app.app_context():
            self.assertEqual(
                Supplier.query.filter_by(name='Viewer Co').count(), 0)

        operator = self._client_for_role('v1-manager', 'manager')
        resp = operator.post('/api/v1/suppliers', json={'name': 'Manager Co'},
                             headers={'X-CSRFToken': 'api-v1-csrf'})
        self.assertEqual(resp.status_code, 201)

    def test_supplier_story_envelope_and_json_404(self):
        resp = self.client.get(f'/api/v1/suppliers/{self.alpha_id}/story')
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertTrue(payload['ok'])
        self.assertEqual(payload['data']['entity']['type'], 'supplier')
        self.assertIn('ordered', payload['data']['totals'])
        self.assertIsInstance(payload['data']['events'], list)
        self.assertEqual(payload['meta']['total'],
                         len(payload['data']['events']))

        resp = self.client.get('/api/v1/suppliers/999999/story')
        self.assertEqual(resp.status_code, 404)
        self.assertEqual(resp.get_json()['error']['code'], 'not_found')

    def test_v2_shell_and_demo_pages(self):
        resp = self.client.get('/v2')
        self.assertEqual(resp.status_code, 200)
        self.assertIn('id="v2-view"', resp.get_data(as_text=True))

        resp = self.client.get('/v2/demo')
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn('hdc/js/v2/api.js', body)
        self.assertIn('hdc/js/v2/components.js', body)
        self.assertIn('hdc/js/v2/app.js', body)

        resp = self._anon_client().get('/v2/demo')
        self.assertEqual(resp.status_code, 302)
