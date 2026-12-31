"""A new project always starts Active; status is an Edit-time choice.

Owner's rule (fewer data-entry mistakes): the Add Project form
offers no status at all, and the server forces Active even if a
status is posted — exactly like the API, estimation and
quick-create paths already did. Changing status (paused /
stopped / completed, and back to active) happens later via Edit,
whose preselection must never silently reset a stopped project.
"""

from hdc.extensions import db
from hdc.models.projects import Project
from tests.qa_support import IsolatedAppTest

ADD_URL = '/hdc/projects/add'


class ProjectCreateActiveTest(IsolatedAppTest):
    def setUp(self):
        super().setUp()
        self.login()

    def _add(self, name, **extra):
        self.form(ADD_URL, project_code='', name=name, client='Owner',
                  **extra)
        with self.app.app_context():
            row = Project.query.filter_by(name=name).one()
            return int(row.id)

    def test_add_form_offers_no_status_choice(self):
        resp = self.client.get(ADD_URL)
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        body = resp.get_data(as_text=True)
        self.assertNotIn('name="status"', body)
        self.assertIn('New projects always start Active', body)

    def test_created_project_is_active_even_if_status_posted(self):
        pid = self._add('Born Active Site', status='planned')
        with self.app.app_context():
            row = db.session.get(Project, pid)
            self.assertEqual((row.status or '').lower(), 'active')

    def test_edit_form_stops_reactivates_and_preselects(self):
        pid = self._add('Lifecycle Site')
        # Stop it via Edit…
        self.form(f'/hdc/projects/{pid}/edit', status='stopped')
        with self.app.app_context():
            self.assertEqual(
                (db.session.get(Project, pid).status or '').lower(),
                'stopped')
        # …the Edit form preselects Stopped (no silent reset)…
        resp = self.client.get(f'/hdc/projects/{pid}/edit')
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        self.assertIn('value="stopped" selected', resp.get_data(as_text=True))
        # …and it can be reactivated the same way.
        self.form(f'/hdc/projects/{pid}/edit', status='active')
        with self.app.app_context():
            self.assertEqual(
                (db.session.get(Project, pid).status or '').lower(),
                'active')
