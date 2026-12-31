"""Fresh Start Phase 2 — Masters: persons, project wizard, materials.

Acceptance pinned here (PRD §10 Phase 2): a person is created once
with roles and serves every later flow; a project + stages + team
are created in ONE call (and a bad team member creates nothing);
materials carry category as a find-or-create tag; supplier
lifecycle is edit/void/restore; viewers read but cannot write.
"""

from hdc.extensions import db
from hdc.models import Supplier
from tests.qa_support import IsolatedAppTest, establish_test_session


class ApiV1MastersTest(IsolatedAppTest):
    def setUp(self):
        super().setUp()
        with self.app.app_context():
            sup = Supplier(name='Legacy Supplier Co')
            db.session.add(sup)
            db.session.commit()
            self.sup_id = sup.id

    # -- helpers ------------------------------------------------------
    def _post(self, url, payload=None, client=None, token=None):
        return (client or self.client).post(
            url, json=payload or {},
            headers={'X-CSRFToken': token or self.token})

    def _make_person(self, name, roles, **extra):
        payload = {'name': name, 'roles': roles}
        payload.update(extra)
        resp = self._post('/api/v1/persons', payload)
        self.assertEqual(resp.status_code, 201, resp.get_data(as_text=True))
        return resp.get_json()['data']

    def _client_for_role(self, username, role):
        from hdc.models.auth import HDCUser
        from hdc.services import supabase_auth
        with self.app.app_context():
            user = HDCUser(username=username, role=role)
            db.session.add(user)
            db.session.flush()
            supabase_auth.provision_user(user, 'ApiV1-Phase2#2026')
            db.session.commit()
            user_id = user.id
        client = self.app.test_client()
        with client.session_transaction() as session:
            session.clear()
        establish_test_session(client, user_id, csrf_token='api-v1-csrf')
        return client

    # -- persons --------------------------------------------------------
    def test_person_create_with_roles_and_validation(self):
        person = self._make_person('Ali Worker', [
            {'role': 'worker', 'trade': 'Mason'}, 'party'])
        self.assertEqual(person['name'], 'Ali Worker')
        self.assertEqual([r['role'] for r in person['roles']],
                         ['party', 'worker'])  # ordered by role
        worker = [r for r in person['roles'] if r['role'] == 'worker'][0]
        self.assertEqual(worker['trade'], 'Mason')
        self.assertFalse(person['is_void'])

        resp = self._post('/api/v1/persons',
                          {'name': 'Bad Role', 'roles': [{'role': 'wizard'}]})
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.get_json()['error']['code'], 'validation')

        resp = self._post('/api/v1/persons', {'name': '  '})
        self.assertEqual(resp.status_code, 400)

        resp = self._post('/api/v1/persons',
                          {'name': 'Dupe Role',
                           'roles': ['worker', {'role': 'worker'}]})
        self.assertEqual(resp.status_code, 400)

    def test_person_list_role_filter_void_restore(self):
        sub = self._make_person('Subby Contractor',
                                [{'role': 'subcontractor'}])
        wrk = self._make_person('Worky Labour', [{'role': 'worker'}])

        payload = self.client.get(
            '/api/v1/persons',
            query_string={'role': 'subcontractor'}).get_json()
        self.assertEqual(payload['meta']['total'], 1)
        self.assertEqual(payload['data'][0]['id'], sub['id'])

        payload = self.client.get(
            '/api/v1/persons', query_string={'q': 'worky'}).get_json()
        self.assertEqual([p['id'] for p in payload['data']], [wrk['id']])

        resp = self._post(f"/api/v1/persons/{sub['id']}/void")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.get_json()['data']['is_void'])

        payload = self.client.get(
            '/api/v1/persons',
            query_string={'role': 'subcontractor'}).get_json()
        self.assertEqual(payload['meta']['total'], 0)

        payload = self.client.get(
            '/api/v1/persons',
            query_string={'role': 'subcontractor',
                          'include_void': '1'}).get_json()
        self.assertEqual(payload['meta']['total'], 1)

        # Direct link still works for a voided person (nothing hidden).
        resp = self.client.get(f"/api/v1/persons/{sub['id']}")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.get_json()['data']['is_void'])

        resp = self._post(f"/api/v1/persons/{sub['id']}/void")
        self.assertEqual(resp.status_code, 409)

        resp = self._post(f"/api/v1/persons/{sub['id']}/restore")
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.get_json()['data']['is_void'])

        resp = self._post(f"/api/v1/persons/{sub['id']}/restore")
        self.assertEqual(resp.status_code, 409)

    def test_person_patch_replaces_roles(self):
        person = self._make_person('Patch Me', [{'role': 'worker'}])
        resp = self.client.patch(
            f"/api/v1/persons/{person['id']}", json={
                'name': 'Patched Name',
                'roles': [{'role': 'supplier', 'rate': 1500}]},
            headers={'X-CSRFToken': self.token})
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()['data']
        self.assertEqual(data['name'], 'Patched Name')
        self.assertEqual(len(data['roles']), 1)
        self.assertEqual(data['roles'][0]['role'], 'supplier')
        self.assertEqual(data['roles'][0]['rate_minor'], 150000)

        resp = self.client.patch('/api/v1/persons/999999',
                                 json={'name': 'Ghost'},
                                 headers={'X-CSRFToken': self.token})
        self.assertEqual(resp.status_code, 404)

    def test_viewer_cannot_write_persons(self):
        viewer = self._client_for_role('v1-staff2', 'staff')
        resp = viewer.get('/api/v1/persons')
        self.assertEqual(resp.status_code, 200)
        resp = self._post('/api/v1/persons',
                          {'name': 'Viewer Made', 'roles': ['worker']},
                          client=viewer, token='api-v1-csrf')
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.get_json()['error']['code'], 'forbidden')

    # -- project wizard ---------------------------------------------------
    def test_project_wizard_one_sitting(self):
        lead = self._make_person('Site Lead', [{'role': 'worker'}])
        resp = self._post('/api/v1/projects', {
            'name': 'Wizard Site',
            'stages': ['Foundation', {'name': 'Slab'}],
            'team': [{'person_id': lead['id'],
                      'role_on_project': 'Turnkey incharge'}],
        })
        self.assertEqual(resp.status_code, 201, resp.get_data(as_text=True))
        data = resp.get_json()['data']
        self.assertEqual(data['code'], 'WIZARDSITE')  # auto-generated
        self.assertEqual([s['name'] for s in data['stages']],
                         ['Foundation', 'Slab'])
        self.assertEqual(data['team'][0]['name'], 'Site Lead')
        self.assertEqual(data['team'][0]['role_on_project'],
                         'Turnkey incharge')
        self.assertEqual(data['team'][0]['roles'], ['worker'])

        payload = self.client.get(
            '/api/v1/projects', query_string={'q': 'Wizard'}).get_json()
        self.assertEqual(payload['meta']['total'], 1)
        self.assertEqual(payload['data'][0]['stages_count'], 2)
        self.assertEqual(payload['data'][0]['team_count'], 1)

        detail = self.client.get(f"/api/v1/projects/{data['id']}").get_json()
        self.assertEqual(detail['data']['name'], 'Wizard Site')

    def test_project_wizard_validation_atomic_and_code_conflict(self):
        resp = self._post('/api/v1/projects', {'name': '  '})
        self.assertEqual(resp.status_code, 400)

        resp = self._post('/api/v1/projects',
                          {'name': 'Bad Stages', 'stages': ['Ok', '']})
        self.assertEqual(resp.status_code, 400)

        before = self.client.get('/api/v1/projects').get_json()['meta']['total']
        resp = self._post('/api/v1/projects', {
            'name': 'Ghost Team Site', 'stages': ['Foundation'],
            'team': [{'person_id': 999999}]})
        self.assertEqual(resp.status_code, 400)
        after = self.client.get('/api/v1/projects').get_json()['meta']['total']
        self.assertEqual(after, before)  # nothing was created

        resp = self._post('/api/v1/projects',
                          {'name': 'Coded One', 'code': 'WIZ-1'})
        self.assertEqual(resp.status_code, 201)
        resp = self._post('/api/v1/projects',
                          {'name': 'Coded Two', 'code': 'wiz-1'})
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.get_json()['error']['code'], 'conflict')

    def test_add_stage_and_assign_team(self):
        resp = self._post('/api/v1/projects', {'name': 'Grow Site'})
        project_id = resp.get_json()['data']['id']

        resp = self._post(f'/api/v1/projects/{project_id}/stages',
                          {'name': 'Roof'})
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.get_json()['data']['name'], 'Roof')

        resp = self._post(f'/api/v1/projects/{project_id}/stages', {'name': ''})
        self.assertEqual(resp.status_code, 400)

        person = self._make_person('Joiner', [{'role': 'worker'}])
        resp = self._post(f'/api/v1/projects/{project_id}/team',
                          {'person_id': person['id'],
                           'role_on_project': 'Carpenter'})
        self.assertEqual(resp.status_code, 201)

        resp = self._post(f'/api/v1/projects/{project_id}/team',
                          {'person_id': person['id']})
        self.assertEqual(resp.status_code, 409)

        resp = self._post(f'/api/v1/projects/{project_id}/team',
                          {'person_id': 999999})
        self.assertEqual(resp.status_code, 400)

        resp = self.client.get('/api/v1/projects/999999')
        self.assertEqual(resp.status_code, 404)
        self.assertEqual(resp.get_json()['error']['code'], 'not_found')

    # -- materials ---------------------------------------------------------
    def test_materials_category_tag_and_duplicate_guard(self):
        resp = self._post('/api/v1/materials', {
            'name': 'Portland Cement', 'unit': 'Bags',
            'category_name': 'Cement'})
        self.assertEqual(resp.status_code, 201, resp.get_data(as_text=True))
        self.assertEqual(resp.get_json()['data']['category']['name'], 'Cement')

        resp = self._post('/api/v1/materials', {
            'name': 'DG Cement', 'unit': 'Bags', 'category_name': 'cement'})
        self.assertEqual(resp.status_code, 201)

        cats = self.client.get('/api/v1/materials/categories').get_json()
        cement = [c for c in cats['data'] if c['name'].lower() == 'cement']
        self.assertEqual(len(cement), 1)  # same tag reused, not duplicated
        payload = self.client.get(
            '/api/v1/materials',
            query_string={'category': 'cement'}).get_json()
        self.assertEqual(
            {m['category']['id'] for m in payload['data']},
            {cement[0]['id']})

        payload = self.client.get(
            '/api/v1/materials', query_string={'category': 'CEMENT'}).get_json()
        self.assertEqual(payload['meta']['total'], 2)

        resp = self._post('/api/v1/materials', {'name': 'portland cement'})
        self.assertEqual(resp.status_code, 409)

        resp = self._post('/api/v1/materials',
                          {'name': 'Mystery', 'category_id': 999999})
        self.assertEqual(resp.status_code, 400)

    # -- supplier lifecycle --------------------------------------------------
    def test_supplier_detail_patch_void_restore(self):
        resp = self.client.get(f'/api/v1/suppliers/{self.sup_id}')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()['data']['name'],
                         'Legacy Supplier Co')

        resp = self.client.patch(
            f'/api/v1/suppliers/{self.sup_id}',
            json={'name': 'Renamed Traders', 'phone': '042-111'},
            headers={'X-CSRFToken': self.token})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()['data']['name'], 'Renamed Traders')
        self.assertEqual(resp.get_json()['data']['phone'], '042-111')

        self._post('/api/v1/suppliers', {'name': 'Other Co'})
        resp = self.client.patch(
            f'/api/v1/suppliers/{self.sup_id}',
            json={'name': 'other co'}, headers={'X-CSRFToken': self.token})
        self.assertEqual(resp.status_code, 409)

        resp = self._post(f'/api/v1/suppliers/{self.sup_id}/void')
        self.assertEqual(resp.status_code, 200)
        payload = self.client.get(
            '/api/v1/suppliers', query_string={'q': 'Renamed'}).get_json()
        self.assertEqual(payload['meta']['total'], 0)

        resp = self._post(f'/api/v1/suppliers/{self.sup_id}/void')
        self.assertEqual(resp.status_code, 409)

        resp = self._post(f'/api/v1/suppliers/{self.sup_id}/restore')
        self.assertEqual(resp.status_code, 200)
        resp = self._post(f'/api/v1/suppliers/{self.sup_id}/restore')
        self.assertEqual(resp.status_code, 409)

    # -- pages ---------------------------------------------------------------
    def test_v2_masters_pages(self):
        for path in ('/v2/people', '/v2/projects', '/v2/materials'):
            resp = self.client.get(path)
            self.assertEqual(resp.status_code, 200, path)
            self.assertIn('id="v2-view"', resp.get_data(as_text=True))
