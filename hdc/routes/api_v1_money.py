"""Fresh Start /api/v1 Money (Phase 4): ONE door for all money movement.

Before: five doors (Money Center form, New Transaction page, cash-flow
register, Projects-page receipts, per-module payment pages), each with
its own settlement semantics to remember — the double-posting trap of
PRD W2. From here: one kind-first endpoint,

    POST /api/v1/money/entries
    {kind, amount_minor, account_id, ..., idempotency_key}

which *translates* the kind into the existing Record Money form and
posts through ``create_entry_from_form`` — the same engine (day lock,
balance guards, category rules, idempotent replay, loan/project/
settlement/worker mirrors in one transaction) the current pages use.
The v1 layer adds only: kind classification, entity resolution
(supplier/subcontractor/worker by id -> the exact names the engine's
settlement mirrors match on), minor-unit amounts, and a mandatory
idempotency key so a retry can never double-post.

Kinds: money_in, money_out, expense, transfer, supplier_payment,
subcontractor_payment, worker_payment, client_receipt,
loan_taken, loan_given, loan_repay, loan_recover.

Reads: accounts with balances, pending payables (settlement
suggestions), the journal (register entries), categories, parties,
and the payee option lists the door needs.
"""

from flask import request
from flask_login import current_user
from sqlalchemy import func, or_

from hdc.extensions import db
from hdc.models.accounts import Account
from hdc.models.cashflow import CashFlowEntry, CashFlowParty, CashFlowCategory
from hdc.models.materials import Supplier
from hdc.models.projects import Project
from hdc.models.subcontract import Subcontractor
from hdc.models.workforce import Worker
from hdc.services.accounts import _account_balance_map
from hdc.services.api_common import _require_read, _require_write, err, ok
from hdc.services.audit import log_action
from hdc.services.cashflow_register import _cf_category_is_worker_wage
from hdc.services.listing import contains, paginate_query, parse_pagination
from hdc.services.money_hub import get_pending_payables_detailed
from hdc.services.transaction_entry import create_entry_from_form
from hdc.utils.dates import _pkt_today

_KINDS = (
    'money_in', 'money_out', 'expense', 'transfer', 'supplier_payment',
    'subcontractor_payment', 'worker_payment', 'client_receipt',
    'loan_taken', 'loan_given', 'loan_repay', 'loan_recover',
)
_LOAN_KINDS = {
    'loan_taken': ('Loan Received', 'in'),
    'loan_given': ('Loan Given', 'out'),
    'loan_repay': ('Loan Repayment', 'out'),
    'loan_recover': ('Loan Recovery', 'in'),
}


def _minor(value):
    return int(round(float(value or 0.0) * 100))


def _amount_minor(payload):
    """(minor_units, error_message). amount_minor wins over amount."""
    if payload.get('amount_minor') is not None:
        try:
            minor = int(payload['amount_minor'])
        except (TypeError, ValueError):
            return None, 'amount_minor must be an integer.'
        if minor <= 0:
            return None, 'amount_minor must be greater than zero.'
        return minor, None
    try:
        rupees = float(payload.get('amount'))
    except (TypeError, ValueError):
        return None, 'amount (or amount_minor) is required.'
    if rupees <= 0:
        return None, 'amount must be greater than zero.'
    return int(round(rupees * 100)), None


def _get_or_400(model, pk, label):
    row = db.session.get(model, pk) if pk else None
    if row is None:
        return None, err('validation', f'{label} not found.', 400)
    return row, None


def _category_by_name(name):
    if not name:
        return None
    return (CashFlowCategory.query
            .filter(func.lower(CashFlowCategory.name)
                    == name.strip().lower())
            .first())


def _entry_dict(entry, category_names=None):
    minor = entry.amount_minor
    if minor is None:
        minor = _minor(entry.amount)
    category_name = None
    if category_names is not None:
        category_name = category_names.get(entry.category_id)
    if category_name is None and getattr(entry, 'category', None) is not None:
        category_name = entry.category.name
    return {
        'id': entry.id,
        'direction': entry.direction,
        'amount_minor': int(minor),
        'account_id': entry.account_id,
        'destination_account_id': entry.destination_account_id,
        'category_id': entry.category_id,
        'category_name': category_name,
        'party_id': entry.party_id,
        'party_name': entry.party_name,
        'party_type': entry.party_type,
        'project_id': entry.project_id,
        'stage_id': entry.stage_id,
        'date': entry.date_posted.date().isoformat() if entry.date_posted else None,
        'note': entry.note,
        'reference': entry.reference,
        'account_tx_id': entry.account_tx_id,
        'is_void': bool(entry.is_void),
        'idempotency_key': entry.idempotency_key,
    }


def register(app):

    # ------------------------------------------------------------------
    # Reads: accounts, pending, journal, pickers
    # ------------------------------------------------------------------
    @app.route('/api/v1/money/accounts')
    @_require_read
    def api_v1_money_accounts():
        balances = _account_balance_map()
        accounts = (Account.query
                    .filter(Account.is_void == False)  # noqa: E712
                    .order_by(Account.name.asc()).all())
        return ok([{
            'id': a.id, 'name': a.name, 'type': a.type,
            'balance_minor': _minor(balances.get(a.id, 0.0)),
        } for a in accounts])

    @app.route('/api/v1/money/pending')
    @_require_read
    def api_v1_money_pending():
        raw = get_pending_payables_detailed() or {}

        def _rows(key, extra_keys=()):
            out = []
            for r in raw.get(key) or []:
                row = {
                    'id': r.get('id') or r.get('project_id'),
                    'name': r.get('name') or r.get('project') or '',
                    'payable_minor': _minor(
                        r.get('pending') or r.get('payable')
                        or r.get('amount') or 0),
                    'total_minor': _minor(r.get('total') or 0),
                }
                for extra in extra_keys:
                    if r.get(extra) is not None:
                        row[extra] = r[extra]
                out.append(row)
            return out

        return ok({
            'suppliers': _rows('suppliers'),
            'subcontractors': _rows('subcontractors', ('project', 'stage')),
            'workers': _rows('workers'),
            'projects_receivable': _rows('projects_receivable'),
        })

    @app.route('/api/v1/money/entries')
    @_require_read
    def api_v1_money_entries():
        query = CashFlowEntry.query
        if request.args.get('include_void') not in ('1', 'true'):
            query = query.filter(CashFlowEntry.is_void == False)  # noqa: E712
        account_id = request.args.get('account_id', type=int)
        if account_id:
            query = query.filter(or_(CashFlowEntry.account_id == account_id,
                                     CashFlowEntry.destination_account_id == account_id))
        direction = (request.args.get('direction') or '').strip().lower()
        if direction:
            query = query.filter(CashFlowEntry.direction == direction)
        project_id = request.args.get('project_id', type=int)
        if project_id:
            query = query.filter(CashFlowEntry.project_id == project_id)
        q = (request.args.get('q') or '').strip()
        if q:
            query = query.filter(or_(contains(CashFlowEntry.party_name, q),
                                     contains(CashFlowEntry.note, q),
                                     contains(CashFlowEntry.reference, q)))
        query = query.order_by(CashFlowEntry.date_posted.desc(),
                               CashFlowEntry.id.desc())
        page, per_page = parse_pagination(request.args, default_per_page=25,
                                          max_per_page=100)
        items, meta = paginate_query(query, page=page, per_page=per_page)
        cat_ids = {e.category_id for e in items if e.category_id}
        category_names = {}
        if cat_ids:
            category_names = {c.id: c.name for c in
                              CashFlowCategory.query
                              .filter(CashFlowCategory.id.in_(cat_ids)).all()}
        return ok([_entry_dict(e, category_names) for e in items], meta=meta)

    @app.route('/api/v1/money/categories')
    @_require_read
    def api_v1_money_categories():
        cats = CashFlowCategory.query.order_by(CashFlowCategory.name.asc()).all()
        return ok([{
            'id': c.id, 'name': c.name, 'direction': c.direction,
            'loan_effect': (c.loan_effect or ''),
            'is_project_receipt': bool(getattr(c, 'is_project_receipt', False)),
        } for c in cats])

    @app.route('/api/v1/money/parties')
    @_require_read
    def api_v1_money_parties():
        parties = (CashFlowParty.query
                   .order_by(CashFlowParty.name.asc()).all())
        return ok([{'id': p.id, 'name': p.name, 'type': p.party_type}
                   for p in parties])

    @app.route('/api/v1/money/subcontractors')
    @_require_read
    def api_v1_money_subcontractors():
        subs = (Subcontractor.query
                .filter(Subcontractor.active_status.isnot(False))
                .order_by(Subcontractor.name.asc()).limit(500).all())
        return ok([{'id': s.id, 'name': s.name,
                    'payable_minor': _minor(s.payable_balance)}
                   for s in subs])

    @app.route('/api/v1/money/workers')
    @_require_read
    def api_v1_money_workers():
        workers = (Worker.query
                   .filter(Worker.active_status == True)  # noqa: E712
                   .order_by(Worker.name.asc()).limit(500).all())
        return ok([{'id': w.id, 'name': w.name, 'code': w.worker_code}
                   for w in workers])

    # ------------------------------------------------------------------
    # THE door
    # ------------------------------------------------------------------
    @app.route('/api/v1/money/entries', methods=['POST'])
    @_require_write
    def api_v1_create_money_entry():
        payload = request.get_json(silent=True) or {}
        kind = (payload.get('kind') or '').strip().lower()
        if kind not in _KINDS:
            return err('validation',
                       f'Unknown kind "{kind}". Allowed: {", ".join(_KINDS)}.',
                       400)

        idempotency_key = (payload.get('idempotency_key')
                           or request.headers.get('X-Idempotency-Key')
                           or '').strip()
        if not idempotency_key:
            return err('validation',
                       'idempotency_key is required (header '
                       'X-Idempotency-Key or body field) so a retry can '
                       'never double-post.', 400)

        minor, error = _amount_minor(payload)
        if error:
            return err('validation', error, 400)

        account_id = payload.get('account_id')
        account = db.session.get(Account, account_id) if account_id else None
        if account is None:
            return err('validation', 'account_id is required and must exist.', 400)

        form = {
            'amount': f'{minor / 100.0:.2f}',
            'account_id': account.id,
            'date': (str(payload.get('date') or '').strip()
                     or _pkt_today().isoformat()),
            'note': (str(payload.get('note') or '').strip() or None),
            'reference': (str(payload.get('reference') or '').strip() or None),
            'description': (str(payload.get('description') or '').strip() or None),
            'project_id': payload.get('project_id'),
            'stage_id': payload.get('stage_id'),
            'category_id': payload.get('category_id'),
            'category_name': (str(payload.get('category_name')
                                  or payload.get('category') or '').strip() or None),
            'party_id': payload.get('party_id'),
            'party_name': (str(payload.get('party_name') or '').strip() or None),
            'party_type': (str(payload.get('party_type') or '').strip() or None),
            '_idempotency_key': idempotency_key,
        }

        if kind in ('money_in', 'money_out', 'expense'):
            form['direction'] = 'in' if kind == 'money_in' else 'out'
            if kind != 'money_in' and not form['category_id'] \
                    and not form['category_name']:
                return err('validation',
                           'category is required for money_out/expense.', 400)
        elif kind == 'transfer':
            dest_id = payload.get('destination_account_id')
            dest = db.session.get(Account, dest_id) if dest_id else None
            if dest is None:
                return err('validation',
                           'destination_account_id is required and must exist.', 400)
            if dest.id == account.id:
                return err('validation',
                           'Destination must differ from the source account.', 400)
            form['direction'] = 'transfer'
            form['destination_account_id'] = dest.id
        elif kind == 'supplier_payment':
            supplier, failure = _get_or_400(Supplier, payload.get('supplier_id'),
                                            'Supplier')
            if failure:
                return failure
            if supplier.is_void:
                return err('validation', 'Supplier is voided.', 400)
            form['direction'] = 'out'
            form['party_type'] = 'supplier'
            form['party_name'] = supplier.name  # exact name = settlement match
            form['category_name'] = form['category_name'] or 'Supplier Payment'
        elif kind == 'subcontractor_payment':
            sub, failure = _get_or_400(Subcontractor,
                                       payload.get('subcontractor_id'),
                                       'Subcontractor')
            if failure:
                return failure
            form['direction'] = 'out'
            form['party_type'] = 'subcontractor'
            form['party_name'] = sub.name
            form['category_name'] = form['category_name'] or 'Subcontractor Payment'
        elif kind == 'worker_payment':
            worker, failure = _get_or_400(Worker, payload.get('worker_id'),
                                          'Worker')
            if failure:
                return failure
            wage_category = None
            for cat in CashFlowCategory.query.all():
                if _cf_category_is_worker_wage(cat):
                    wage_category = cat
                    break
            if wage_category is None:
                return err('validation',
                           'No Labour & Wages category is configured.', 400)
            form['direction'] = 'out'
            form['category_id'] = wage_category.id
            form['category_name'] = None
            form['worker_id'] = worker.id
            for field, minor_key in (('worker_tip', 'tip_minor'),
                                     ('worker_advance', 'advance_minor')):
                raw_minor = payload.get(minor_key)
                if raw_minor is not None:
                    try:
                        form[field] = f"{int(raw_minor) / 100.0:.2f}"
                    except (TypeError, ValueError):
                        return err('validation',
                                   f'{minor_key} must be an integer.', 400)
                elif payload.get(field.replace('worker_', '')) is not None:
                    form[field] = str(payload[field.replace('worker_', '')])
        elif kind == 'client_receipt':
            project, failure = _get_or_400(Project, payload.get('project_id'),
                                            'Project')
            if failure:
                return failure
            if not form['category_id'] and not form['category_name']:
                return err('validation',
                           'category_id (a category flagged is_project_receipt) '
                           'is required for client_receipt.', 400)
            category, failure = _get_or_400(
                CashFlowCategory, form['category_id'], 'Category')
            if failure:
                return failure
            if not getattr(category, 'is_project_receipt', False):
                return err('validation',
                           'client_receipt needs a category flagged '
                           'is_project_receipt (see /money/categories).',
                           400)
            form['direction'] = 'in'
            form['party_type'] = form['party_type'] or 'client'
            form['party_name'] = form['party_name'] or project.client \
                or project.name
            form['project_id'] = project.id
        elif kind in _LOAN_KINDS:
            cat_name, direction = _LOAN_KINDS[kind]
            category = _category_by_name(cat_name)
            if category is None:
                return err('validation',
                           f'Loan category "{cat_name}" is not configured; '
                           'set it up in the current app first.', 400)
            form['direction'] = direction
            form['category_id'] = category.id
            form['category_name'] = None
            if not form['party_id'] and not form['party_name']:
                return err('validation',
                           'Loans need a party: send party_id or party_name.', 400)

        try:
            entry, created = create_entry_from_form(form, actor=current_user)
        except ValueError as exc:
            db.session.rollback()
            return err('validation', str(exc), 400)
        except Exception as exc:  # engine refuses in its own words; never 500-page an API
            db.session.rollback()
            return err('engine_error',
                       f'The money engine refused this entry: {exc}', 500)

        log_action(current_user, 'create',
                   f'posted money entry #{entry.id} via /api/v1 '
                   f'(kind={kind}, {"created" if created else "idempotent replay"})',
                   'cash_flow_entry', entry.id)
        data = _entry_dict(entry)
        data['kind'] = kind
        data['created'] = bool(created)
        data['replayed'] = not bool(created)
        return ok(data, status=201 if created else 200)
