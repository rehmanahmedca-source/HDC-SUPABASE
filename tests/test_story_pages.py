"""Phase 1 story pages: Supplier Story, Account Story, Person Story.

Each page reads one entity's history back as plain sentences in date
order (oldest first). These tests pin the reading sequence, the summary
badges, the loan de-duplication on the Person Story, and the Story
buttons on the pages operators already use.
"""

import unittest
from datetime import date, datetime

from hdc.extensions import db
from hdc.models import (
    Account,
    AccountTransaction,
    CashFlowParty,
    Delivery,
    Loan,
    LoanMovement,
    MaterialV2,
    Project,
    PurchaseV2,
    Stage,
    Supplier,
    SupplierLedger,
    UsageLogV2,
)
from tests.qa_support import IsolatedAppTest


class StoryPagesTest(IsolatedAppTest):
    def setUp(self):
        super().setUp()
        with self.app.app_context():
            sup = Supplier(name='Story Supplier')
            mat = MaterialV2(name='Story Steel', unit='KG')
            proj = Project(name='Story Site', project_code='STORY-01')
            cash = Account(name='Story Cash', type='cash')
            person_acc = Account(name='Story Person Acc', type='person')
            lender = CashFlowParty(name='Story Lender', party_type='lender')
            db.session.add_all([sup, mat, proj, cash, person_acc, lender])
            db.session.flush()
            stg = Stage(project_id=proj.id, name='Foundation')
            db.session.add(stg)
            db.session.flush()

            po = PurchaseV2(supplier_id=sup.id, material_id=mat.id,
                            project_id=proj.id, stage_id=stg.id,
                            quantity=10.0, unit_price=500.0, total_amount=5000.0,
                            payment_status='unpaid', date=date(2026, 3, 1))
            db.session.add(po)
            db.session.flush()
            db.session.add_all([
                Delivery(purchase_id=po.id, material_id=mat.id,
                         project_id=proj.id, stage_id=stg.id,
                         quantity=6.0, date=date(2026, 3, 5)),
                UsageLogV2(purchase_id=po.id, material_id=mat.id,
                           project_id=proj.id, stage_id=stg.id,
                           quantity=4.0, cost=2000.0, date=date(2026, 3, 10)),
                SupplierLedger(supplier_id=sup.id, entry_type='credit',
                               amount=3000.0, reference_type='payment',
                               note='Paid March',
                               created_at=datetime(2026, 3, 12, 10, 0)),
            ])
            db.session.flush()

            def txn(typ, frm, to, amount, day, note=None):
                row = AccountTransaction(
                    date=day, amount=amount, amount_minor=int(amount * 100),
                    type=typ, category='income' if typ == 'party_receipt' else 'expense',
                    from_account_id=frm.id, to_account_id=to.id,
                    executed_by_account_id=cash.id,
                    party_name='Story Lender', note=note)
                db.session.add(row)
                db.session.flush()
                return row

            # Loan disbursement posting (told once, as the loan event).
            loan_txn = txn('party_receipt', person_acc, cash, 100000.0,
                           date(2026, 3, 2), note='Loan disbursement')
            txn('party_receipt', person_acc, cash, 7000.0,
                date(2026, 3, 3), note='Plain receipt')
            txn('party_payment', cash, person_acc, 2000.0,
                date(2026, 3, 9), note='Plain payment')

            loan = Loan(loan_code='LN-STORY-1', direction='received',
                        party_id=lender.id, party_name='Story Lender',
                        party_type='lender', principal=100000.0,
                        principal_minor=10000000, start_date=date(2026, 3, 2),
                        status='open', account_id=cash.id)
            db.session.add(loan)
            db.session.flush()
            db.session.add(LoanMovement(
                loan_id=loan.id, kind='disbursement', date=date(2026, 3, 2),
                account_id=cash.id, amount=100000.0, amount_minor=10000000,
                principal_amount=100000.0, principal_amount_minor=10000000,
                interest_amount=0.0, account_txn_id=loan_txn.id,
                source_type='manual', is_void=False))
            db.session.commit()

            self.sup_id = sup.id
            self.cash_id = cash.id
            self.lender_id = lender.id
            self.po_id = po.id
            self.proj_id = proj.id

    def test_supplier_story_reads_in_sequence(self):
        resp = self.client.get(f'/hdc/purchase-v2/suppliers/{self.sup_id}/story')
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn('Ordered: Rs 5,000', body)
        self.assertIn('Paid: Rs 3,000', body)
        self.assertIn('To pay: Rs 2,000', body)
        i_ordered = body.index('Ordered 10.00 KG Story Steel')
        i_delivered = body.index('Delivered 6.00 KG Story Steel')
        i_used = body.index('Used 4.00 KG Story Steel')
        i_paid = body.index('Paid Rs 3,000 to Story Supplier')
        self.assertLess(i_ordered, i_delivered)
        self.assertLess(i_delivered, i_used)
        self.assertLess(i_used, i_paid)

        page = self.client.get(f'/hdc/purchase-v2/suppliers/{self.sup_id}')
        self.assertEqual(page.status_code, 200)
        self.assertIn(f'/hdc/purchase-v2/suppliers/{self.sup_id}/story',
                      page.get_data(as_text=True))

    def test_account_story_money_in_out(self):
        resp = self.client.get(f'/hdc/accounts/{self.cash_id}/story')
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn('Money in: Rs 107,000', body)
        self.assertIn('Money out: Rs 2,000', body)
        self.assertIn('Net in: Rs 105,000', body)
        self.assertIn('Received Rs 100,000 from Story Person Acc', body)
        self.assertIn('Paid Rs 2,000 to Story Person Acc', body)
        self.assertLess(body.index('Received Rs 100,000'),
                        body.index('Paid Rs 2,000'))

        page = self.client.get(f'/hdc/accounts/{self.cash_id}/ledger')
        self.assertEqual(page.status_code, 200)
        self.assertIn(f'/hdc/accounts/{self.cash_id}/story',
                      page.get_data(as_text=True))

    def test_party_story_loan_told_once(self):
        resp = self.client.get(f'/hdc/parties/{self.lender_id}/story')
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn('Received: Rs 107,000', body)
        self.assertIn('Paid: Rs 2,000', body)
        # The disbursement is told as the loan event, not twice.
        self.assertIn('Loan taken — received Rs 100,000 from Story Lender', body)
        self.assertNotIn('Received Rs 100,000 from Story Lender', body)
        self.assertIn('Received Rs 7,000 from Story Lender', body)
        self.assertIn('Paid Rs 2,000 to Story Lender', body)
        self.assertLess(body.index('Loan taken'),
                        body.index('Received Rs 7,000'))
        self.assertLess(body.index('Received Rs 7,000'),
                        body.index('Paid Rs 2,000'))

        page = self.client.get(f'/hdc/parties/{self.lender_id}')
        self.assertEqual(page.status_code, 200)
        self.assertIn(f'/hdc/parties/{self.lender_id}/story',
                      page.get_data(as_text=True))

    def test_global_search_finds_everything(self):
        def get(q):
            resp = self.client.get('/hdc/search', query_string={'q': q})
            self.assertEqual(resp.status_code, 200)
            return resp.get_data(as_text=True)

        # By PO number -> chain link.
        body = get(str(self.po_id))
        self.assertIn(f'/hdc/purchase-v2/purchases/{self.po_id}/chain', body)
        # By material and by supplier names.
        self.assertIn('Story Steel', get('Story Steel'))
        self.assertIn(f'/hdc/purchase-v2/suppliers/{self.sup_id}/story', get('Story Supplier'))
        # By person name -> Person Story.
        self.assertIn(f'/hdc/parties/{self.lender_id}/story', get('Story Lender'))
        # By exact amount -> money group finds the PO total.
        self.assertIn(f'PO #{self.po_id}', get('5000'))
        # By note text -> the plain receipt transaction.
        self.assertIn('Plain receipt', get('Plain receipt'))
        # By date -> that day's received delivery.
        self.assertIn('Received 6.00 KG Story Steel', get('2026-03-05'))
        # today/yesterday and nonsense never error.
        self.assertEqual(self.client.get('/hdc/search', query_string={'q': 'today'}).status_code, 200)
        self.assertIn('Nothing found', get('zzz-no-such-record'))
        # Empty search renders the page with recent POs.
        self.assertIn('Most recent purchase orders', get(''))
        # The topbar search box is on ordinary pages too.
        dash = self.client.get('/hdc/').get_data(as_text=True)
        self.assertIn('/hdc/search', dash)
        self.assertIn('name="q"', dash)

    def test_purchase_chain_includes_voided_labelled(self):
        with self.app.app_context():
            db.session.add(UsageLogV2(
                purchase_id=self.po_id,
                material_id=MaterialV2.query.filter_by(name='Story Steel').one().id,
                project_id=Project.query.filter_by(name='Story Site').one().id,
                stage_id=Stage.query.filter_by(name='Foundation').one().id,
                quantity=9.0, cost=4500.0, date=date(2026, 3, 2), is_void=True))
            db.session.commit()

        resp = self.client.get(f'/hdc/purchase-v2/purchases/{self.po_id}/chain')
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn('Ordered: Rs 5,000', body)
        self.assertIn('Used: 4.00 · Rs 2,000', body)  # live only (void excluded)
        i_ordered = body.index('Ordered 10.00 KG Story Steel')
        i_received = body.index('Received 6.00 KG Story Steel')
        i_used = body.index('Used 4.00 KG Story Steel')
        self.assertLess(i_ordered, i_received)
        self.assertLess(i_received, i_used)
        # The voided usage is still visible, labelled — never hidden.
        self.assertIn('Voided usage — Used 9.00 KG Story Steel', body)

        # The Purchases register carries the one-click chain button.
        page = self.client.get('/hdc/purchase-v2/purchases')
        self.assertEqual(page.status_code, 200)
        self.assertIn(f'/hdc/purchase-v2/purchases/{self.po_id}/chain',
                      page.get_data(as_text=True))

    def test_today_page_attention_lists(self):
        from datetime import timedelta

        from hdc.models.subcontract import Subcontractor
        from hdc.utils.dates import _pkt_today
        with self.app.app_context():
            # Supplier owes-ledger: billed 5,000 (the PO), paid only 3,000
            # in setUp -> Rs 2,000 to pay.
            db.session.add(SupplierLedger(
                supplier_id=self.sup_id, entry_type='debit', amount=5000.0,
                reference_type='purchase', reference_id=self.po_id,
                created_at=datetime(2026, 3, 1, 9, 0)))
            # An overdue loan (due yesterday, money still out). It needs
            # its disbursement movement, or outstanding computes to 0.
            overdue = Loan(
                loan_code='LN-STORY-OVERDUE', direction='received',
                party_id=self.lender_id, party_name='Story Lender',
                party_type='lender', principal=10000.0,
                principal_minor=1000000, start_date=_pkt_today() - timedelta(days=40),
                due_date=_pkt_today() - timedelta(days=1),
                status='open')
            db.session.add(overdue)
            db.session.flush()
            cash_acc = Account.query.filter_by(name='Story Cash').one()
            db.session.add(LoanMovement(
                loan_id=overdue.id, kind='disbursement',
                date=_pkt_today() - timedelta(days=40), account_id=cash_acc.id,
                amount=10000.0, amount_minor=1000000,
                principal_amount=10000.0, principal_amount_minor=1000000,
                interest_amount=0.0, source_type='manual', is_void=False))
            # Legacy subcontractor with the active flag unset (null).
            db.session.add_all([
                Subcontractor(name='NullFlag Subcontractor', active_status=None),
                Subcontractor(name='Hidden Subcontractor', active_status=False),
            ])
            db.session.commit()

        resp = self.client.get('/hdc/today')
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn('What happened today', body)
        self.assertIn('Needs your attention', body)
        # Pending delivery: ordered 10, received 6 -> 4 still to come.
        self.assertIn('still to come', body)
        self.assertIn('4.00 KG Story Steel', body)
        # Unused stock: delivered 6, used 4 -> 2 still unused.
        self.assertIn('still unused', body)
        # Supplier to pay Rs 2,000.
        self.assertIn('to pay Rs 2,000', body)
        # Overdue loan is flagged.
        self.assertIn('OVERDUE since', body)
        self.assertIn('LN-STORY-OVERDUE', body)

        # Null-flag subcontractor appears in pickers; explicit False does not.
        resp = self.client.get('/hdc/api/subcontractors')
        self.assertEqual(resp.status_code, 200)
        text = resp.get_data(as_text=True)
        self.assertIn('NullFlag Subcontractor', text)
        self.assertNotIn('Hidden Subcontractor', text)

    def test_listing_helpers_and_story_api(self):
        from hdc.services.listing import page_meta, paginate_list, parse_pagination
        page, per_page = parse_pagination({'page': '2', 'per_page': '10'})
        self.assertEqual((page, per_page), (2, 10))
        page, per_page = parse_pagination({'page': 'x', 'per_page': '99999'},
                                          default_per_page=25, max_per_page=100)
        self.assertEqual((page, per_page), (1, 100))
        sliced, meta = paginate_list(list(range(30)), page=2, per_page=10)
        self.assertEqual(sliced, list(range(10, 20)))
        self.assertEqual(meta['total'], 30)
        self.assertEqual(meta['showing_text'], 'Showing 11–20 of 30')
        self.assertEqual(page_meta(0, 1, 25)['showing_text'], 'Showing 0 of 0')

        # Project story API: same engine events, plain JSON, paged.
        resp = self.client.get(f'/hdc/api/story/project/{self.proj_id}')
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data['ok'])
        self.assertEqual(data['entity']['type'], 'project')
        self.assertEqual(data['meta']['total'], len(data['events']))
        self.assertTrue(data['events'][0]['title'].startswith('Ordered 10.00'))
        self.assertEqual(data['events'][0]['date'], '2026-03-01')
        self.assertEqual(data['totals']['purchased'], 5000.0)
        # Pagination: page 2 of 1-per-page is the delivery event.
        resp = self.client.get(f'/hdc/api/story/project/{self.proj_id}',
                               query_string={'per_page': 1, 'page': 2})
        data = resp.get_json()
        self.assertEqual(len(data['events']), 1)
        self.assertTrue(data['events'][0]['title'].startswith('Received 6.00'))
        self.assertEqual(data['meta']['pages'], data['meta']['total'])
        # Newest first flips.
        resp = self.client.get(f'/hdc/api/story/project/{self.proj_id}',
                               query_string={'order': 'new'})
        self.assertTrue(resp.get_json()['events'][0]['title'].startswith('Client paid')
                        or resp.get_json()['events'][0]['title'].startswith('Used'))
        # Supplier / account / party APIs share the shape.
        data = self.client.get(f'/hdc/api/story/supplier/{self.sup_id}').get_json()
        self.assertEqual(data['totals']['paid'], 3000.0)
        data = self.client.get(f'/hdc/api/story/account/{self.cash_id}').get_json()
        self.assertEqual(data['totals']['money_in'], 107000.0)
        data = self.client.get(f'/hdc/api/story/party/{self.lender_id}').get_json()
        self.assertEqual(data['totals']['received'], 107000.0)
        self.assertTrue(any(e['kind'] == 'loan taken' for e in data['events']))
        # Unknown entity -> JSON 404, not an HTML error page.
        resp = self.client.get('/hdc/api/story/project/999999')
        self.assertEqual(resp.status_code, 404)
        self.assertFalse(resp.get_json()['ok'])

    def test_materials_export_uses_real_purchases_when_legacy_empty(self):
        resp = self.client.get('/hdc/reports/export/materials')
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn('Story Steel', body)
        self.assertIn('Story Supplier', body)
        self.assertIn('Story Site', body)

    def test_subcontractor_options_search_and_meta(self):
        from hdc.models.subcontract import Subcontractor
        with self.app.app_context():
            db.session.add_all([
                Subcontractor(name='NullFlag Subcontractor', active_status=None),
                Subcontractor(name='Other Subcontractor', active_status=True),
            ])
            db.session.commit()
        resp = self.client.get('/hdc/api/subcontractors',
                               query_string={'q': 'NullFlag'})
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data['ok'])
        self.assertEqual(data['total'], 1)
        self.assertEqual(len(data['items']), 1)
        self.assertIn('NullFlag Subcontractor', data['items'][0]['name'])
        self.assertIn('Showing 1–1 of 1', data['showing_text'])

    def test_story_engine_shared_shape_and_order(self):
        # Phase 2: one engine behind all four story pages. Pin the shared
        # event shape, ordering/grouping, actor handling and plain form.
        from hdc.services.story import (
            event_to_plain, fmt_rs, make_event, prepare_events,
        )
        evts = [
            make_event(datetime(2026, 3, 5, 9, 0), 'delivery', 'bg-primary',
                       'fa-truck-fast', 'Received 6.00 KG Story Steel', 'PO #1'),
            make_event(date(2026, 3, 1), 'purchase', 'bg-dark',
                       'fa-cart-shopping', 'Ordered 10.00 KG Story Steel',
                       'PO #1', ref=7, actor='admin'),
        ]
        ordered, grouped = prepare_events(evts)
        self.assertEqual(ordered[0]['kind'], 'purchase')
        self.assertEqual(ordered[0]['date'], date(2026, 3, 1))
        self.assertTrue(ordered[0]['detail'].endswith('by admin'))
        self.assertEqual(len(grouped), 2)
        newest, _ = prepare_events(evts, newest_first=True)
        self.assertEqual(newest[0]['kind'], 'delivery')
        plain = event_to_plain(ordered[0])
        self.assertEqual(plain['date'], '2026-03-01')
        self.assertEqual(fmt_rs(1500), 'Rs 1,500')

    def test_supplier_story_latest_first_flips(self):
        resp = self.client.get(
            f'/hdc/purchase-v2/suppliers/{self.sup_id}/story?order=new')
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertLess(body.index('Paid Rs 3,000 to Story Supplier'),
                        body.index('Ordered 10.00 KG Story Steel'))


if __name__ == '__main__':
    unittest.main()
