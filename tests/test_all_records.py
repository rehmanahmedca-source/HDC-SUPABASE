"""All Records: admin-only, filters work, totals skip voided rows."""
from datetime import date

from hdc.extensions import db
from hdc.models import Account, AccountTransaction, HDCUser
from hdc.services import all_records
from hdc.services.company_position import position
from tests.qa_support import IsolatedAppTest, establish_test_session


class AllRecordsTest(IsolatedAppTest):
    def setUp(self):
        super().setUp()
        with self.app.app_context():
            cash = Account.query.filter_by(name='Company Cash').first()
            other = Account(name='Steel Man', type='person')
            db.session.add(other)
            db.session.flush()
            for amount, src, dst, void, note in (
                    (100, other, cash, False, 'advance from client'),
                    (40, cash, other, False, '=cmd steel bill'),
                    (999, cash, other, True, 'deleted')):
                db.session.add(AccountTransaction(
                    date=date(2026, 1, 5), amount=amount, from_account_id=src.id,
                    to_account_id=dst.id, executed_by_account_id=cash.id,
                    category='expense', note=note, is_void=void))
            db.session.commit()

    def test_totals_and_search(self):
        with self.app.app_context():
            rows = all_records.collect('money')[0]
            totals = {label: value for label, value, _ in all_records.totals('money', rows)}
            self.assertEqual((totals['Money in'], totals['Money out']), (100, 40))
            self.assertEqual(len(all_records.collect('money', text='steel bill')[0]), 1)
            self.assertEqual(all_records.collect('money', date_from=date(2026, 2, 1))[0], [])

    def _client(self, role):
        with self.app.app_context():
            user = HDCUser.query.filter_by(username='admin').first()
            user.role = role
            db.session.commit()
            user_id = user.id
        client = self.app.test_client()
        establish_test_session(client, user_id)
        return client

    def test_page_and_safe_csv_for_admin(self):
        client = self._client('admin')
        for view in ('money', 'material', 'work'):
            self.assertEqual(client.get(f'/hdc/records?view={view}').status_code, 200)
        self.assertIn("'=cmd steel bill", client.get('/hdc/records.csv').get_data(as_text=True))

    def test_company_position_adds_up(self):
        with self.app.app_context():
            data = position()
            sums = data['sums']
            self.assertAlmostEqual(
                data['net'], sums['money'] + sums['collect'] + sums['material'] - sums['owe'])
        self.assertEqual(self._client('admin').get('/hdc/company').status_code, 200)

    def test_other_roles_are_refused(self):
        client = self._client('manager')
        for url in ('/hdc/records', '/hdc/records.csv', '/hdc/company'):
            self.assertIn(client.get(url).status_code, (302, 403))
