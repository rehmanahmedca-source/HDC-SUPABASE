"""Story engine (Phase 2) — one common reader for every Story page.

Phase 1 proved the format: plain sentences, grouped by date, oldest
first like a book. Phase 2 moves the logic behind one curtain so the
four story pages (Project, Supplier, Account, Party) can never drift
apart again:

* every event has the same shape — ``date, kind, badge, icon, title,
  detail, seq, ref, actor`` — ready for templates today and a JSON API
  later (see :func:`event_to_plain`);
* ordering/grouping/formatting live in exactly one place
  (:func:`prepare_events`);
* each entity has one fetcher here (:func:`project_story_events`,
  :func:`supplier_story_events`, :func:`account_story_events`,
  :func:`party_story_events`) and the routes are thin shells that fetch
  the entity, call the engine, and render.

This service is strictly read-only: it never writes, whatever the page
prompted from. Voided rows never become events.
"""

from datetime import date as _date
from datetime import datetime, timedelta

from flask import url_for
from sqlalchemy import func, or_

from hdc.extensions import db
from hdc.models.accounts import Account, AccountTransaction, Expense, OwnerPayment
from hdc.models.cashflow import CashFlowParty
from hdc.models.loans import Loan
from hdc.models.materials import (
    Delivery, MaterialV2, PurchaseV2, Supplier, SupplierLedger, UsageLogV2,
)
from hdc.models.projects import Project, Stage
from hdc.models.subcontract import SubcontractPayment, Subcontractor
from hdc.models.workforce import Worker
from hdc.services.parties import _txn_direction, party_name_key
from hdc.utils.dates import _pkt_today

__all__ = [
    'fmt_qty',
    'fmt_rs',
    'is_newest_first',
    'make_event',
    'prepare_events',
    'group_events',
    'event_to_plain',
    'project_story_events',
    'supplier_story_events',
    'account_story_events',
    'party_story_events',
]

#: Default within-day reading order when a fetcher does not pass ``seq``.
KIND_SEQ = {
    'purchase': 0,
    'loan taken': 0,
    'loan given': 0,
    'delivery': 1,
    'loan repaid': 1,
    'loan recovered': 1,
    'usage': 2,
    'write-off': 2,
    'loan': 2,
    'receipt': 3,
    'received': 3,
    'paid': 3,
    'expense': 4,
    'subcontract': 5,
    'in': 1,
    'out': 2,
    'transfer': 3,
    'transaction': 3,
    'payment': 3,
}


def fmt_qty(value):
    return f"{float(value or 0.0):,.2f}"


def fmt_rs(value):
    return f"Rs {float(value or 0.0):,.0f}"


def is_newest_first(raw):
    """True when the ``?order=`` value asks for latest-first reading."""
    return (raw or '').strip().lower() == 'new'


def _as_date(day):
    if day is None:
        return _pkt_today()
    if isinstance(day, datetime):
        return day.date()
    return day


def make_event(day, kind, badge, icon, title, detail='', seq=None, ref=0, actor=None):
    """Build one story event in the common shape.

    ``actor`` (the user who recorded it, where the source table keeps
    one) is appended to the detail line as ``· by <name>`` and also kept
    as its own field for future API consumers.
    """
    detail = (detail or '').strip()
    actor = (str(actor).strip() if actor else '')
    if actor:
        detail = f"{detail} · by {actor}" if detail else f"by {actor}"
    return {
        'date': _as_date(day),
        'kind': kind,
        'badge': badge,
        'icon': icon,
        'title': title,
        'detail': detail,
        'seq': KIND_SEQ.get(kind, 9) if seq is None else int(seq),
        'ref': int(ref or 0),
        'actor': actor,
    }


def prepare_events(events, newest_first=False):
    """Sort events into reading order and group them by date.

    Returns ``(ordered_events, grouped)`` where ``grouped`` is
    ``[(date, [events…]), …]`` preserving the chosen order (Jinja's
    ``groupby`` would re-sort dates ascending, so grouping lives here).
    """
    ordered = sorted(events, key=lambda e: (e['date'], e['seq'], e['ref']))
    if newest_first:
        ordered.reverse()
    grouped = []
    for event in ordered:
        if grouped and grouped[-1][0] == event['date']:
            grouped[-1][1].append(event)
        else:
            grouped.append((event['date'], [event]))
    return ordered, grouped


def group_events(events):
    """Group already-ordered events by consecutive date."""
    grouped = []
    for event in events:
        if grouped and grouped[-1][0] == event['date']:
            grouped[-1][1].append(event)
        else:
            grouped.append((event['date'], [event]))
    return grouped


def event_to_plain(event):
    """JSON-ready copy of an event (date as ISO text)."""
    plain = dict(event)
    day = plain.get('date')
    plain['date'] = day.isoformat() if hasattr(day, 'isoformat') else day
    return plain


# ---------------------------------------------------------------------------
# Fetchers — one per entity. Each returns (events, totals-dict).
# ---------------------------------------------------------------------------

def project_story_events(project_id):
    """Project story: ordered → received → used + project money.

    Supplier payments are deliberately excluded: they are booked per
    supplier, not per project, so attributing one would be a guess.
    """
    pid = int(project_id)
    stage_names = {int(s.id): (s.name or '') for s in
                   Stage.query.filter(Stage.project_id == pid).all()}
    subcontractor_names = {int(s.id): (s.name or '') for s in Subcontractor.query.all()}
    events = []

    purchased_total = 0.0
    for po in (PurchaseV2.query
               .filter(PurchaseV2.project_id == pid, PurchaseV2.is_void == False)
               .all()):
        purchased_total += float(po.total_amount or 0.0)
        mat_name = po.material.name if po.material else 'Item'
        mat_unit = (po.material.unit or '') if po.material else ''
        sup_name = po.supplier.name if po.supplier else ''
        detail = f"PO #{po.id}"
        if stage_names.get(int(po.stage_id or 0)):
            detail += f" · {stage_names[int(po.stage_id)]}"
        detail += f" · Rate {fmt_rs(po.unit_price)} · Total {fmt_rs(po.total_amount)}"
        if po.challan_no:
            detail += f" · Challan {po.challan_no}"
        events.append(make_event(
            po.date or po.created_at, 'purchase', 'bg-dark', 'fa-cart-shopping',
            f"Ordered {fmt_qty(po.quantity)} {mat_unit} {mat_name} from {sup_name}".strip(),
            detail, ref=po.id))

    delivered_total = 0.0
    for d in (Delivery.query
              .filter(Delivery.project_id == pid, Delivery.is_void == False)
              .all()):
        rate = float(d.purchase.unit_price or 0.0) if d.purchase else 0.0
        delivered_total += float(d.quantity or 0.0) * rate
        mat_name = d.material.name if d.material else 'Item'
        mat_unit = (d.material.unit or '') if d.material else ''
        sup_name = d.purchase.supplier.name if (d.purchase and d.purchase.supplier) else ''
        detail = f"PO #{d.purchase_id}"
        if stage_names.get(int(d.stage_id or 0)):
            detail += f" · {stage_names[int(d.stage_id)]}"
        if sup_name:
            detail += f" · from {sup_name}"
        if d.delivery_person:
            detail += f" · received by {d.delivery_person}"
        events.append(make_event(
            d.date or d.created_at, 'delivery', 'bg-primary', 'fa-truck-fast',
            f"Received {fmt_qty(d.quantity)} {mat_unit} {mat_name} at site",
            detail, ref=d.id))

    used_total = 0.0
    for u in (UsageLogV2.query
              .filter(UsageLogV2.project_id == pid, UsageLogV2.is_void == False)
              .all()):
        used_total += float(u.cost or 0.0)
        mat_name = u.material.name if u.material else 'Item'
        mat_unit = (u.material.unit or '') if u.material else ''
        detail = f"PO #{u.purchase_id}" if u.purchase_id else 'Material usage'
        if stage_names.get(int(u.stage_id or 0)):
            detail += f" · {stage_names[int(u.stage_id)]}"
        detail += f" · Cost {fmt_rs(u.cost)}"
        events.append(make_event(
            u.date or u.created_at, 'usage', 'bg-danger', 'fa-layer-group',
            f"Used {fmt_qty(u.quantity)} {mat_unit} {mat_name}", detail, ref=u.id))

    received_total = 0.0
    for pay in (OwnerPayment.query
                .filter(OwnerPayment.project_id == pid, OwnerPayment.is_void == False)
                .all()):
        received_total += float(pay.amount or 0.0)
        detail = (pay.remarks or '').strip() or 'Client / owner payment'
        events.append(make_event(
            pay.date or pay.activity_at, 'receipt', 'bg-success',
            'fa-hand-holding-dollar', f"Client paid {fmt_rs(pay.amount)}",
            detail, ref=pay.id))

    expense_total = 0.0
    for ex in (Expense.query
               .filter(Expense.project_id == pid, Expense.is_void == False)
               .all()):
        expense_total += float(ex.amount or 0.0)
        cat = ex.expense_category.name if ex.expense_category else 'Expense'
        detail = stage_names.get(int(ex.stage_id or 0), '') or 'Project expense'
        if ex.remarks:
            detail = f"{detail} · {ex.remarks}" if detail != 'Project expense' else ex.remarks
        events.append(make_event(
            ex.date or ex.created_at, 'expense', 'bg-warning text-dark',
            'fa-receipt', f"{cat} — {fmt_rs(ex.amount)}", detail, ref=ex.id))

    subcontract_total = 0.0
    for sp in (SubcontractPayment.query
               .filter(SubcontractPayment.project_id == pid,
                       SubcontractPayment.is_void == False)
               .all()):
        subcontract_total += float(sp.amount or 0.0)
        name = subcontractor_names.get(int(sp.subcontractor_id or 0), 'Subcontractor')
        detail = stage_names.get(int(sp.stage_id or 0), '') or 'Subcontractor payment'
        if (sp.entry_type or '').strip().lower() == 'settlement':
            detail += ' · settlement'
        events.append(make_event(
            sp.date or sp.created_at, 'subcontract', 'bg-secondary',
            'fa-people-roof', f"Paid {fmt_rs(sp.amount)} to {name}", detail, ref=sp.id))

    summary = {
        'purchased': purchased_total,
        'delivered': delivered_total,
        'used': used_total,
        'received': received_total,
        'expenses': expense_total,
        'subcontract': subcontract_total,
    }
    return events, summary


def supplier_story_events(supplier):
    """Supplier story: ordered → delivered → used → paid.

    Debit ledger rows are not listed separately: each mirrors a purchase
    order already told as an "Ordered" event.
    """
    project_names = {int(p.id): (p.name or '') for p in Project.query.all()}
    stage_names = {int(s.id): (s.name or '') for s in Stage.query.all()}
    events = []

    pos = (PurchaseV2.query
           .filter(PurchaseV2.supplier_id == supplier.id, PurchaseV2.is_void == False)
           .all())
    po_ids = [int(p.id) for p in pos]
    ordered_total = 0.0
    for po in pos:
        ordered_total += float(po.total_amount or 0.0)
        mat = po.material
        detail = f"PO #{po.id}"
        if project_names.get(int(po.project_id or 0)):
            detail += f" · {project_names[int(po.project_id)]}"
        if stage_names.get(int(po.stage_id or 0)):
            detail += f" · {stage_names[int(po.stage_id)]}"
        detail += f" · Rate {fmt_rs(po.unit_price)} · Total {fmt_rs(po.total_amount)}"
        events.append(make_event(
            po.date or po.created_at, 'purchase', 'bg-dark', 'fa-cart-shopping',
            f"Ordered {fmt_qty(po.quantity)} {(mat.unit if mat else '') or ''} {(mat.name if mat else 'Item')} from {supplier.name}".strip(),
            detail, ref=po.id))

    delivered_value = 0.0
    used_total = 0.0
    if po_ids:
        for d in (Delivery.query
                  .filter(Delivery.purchase_id.in_(po_ids), Delivery.is_void == False)
                  .all()):
            rate = float(d.purchase.unit_price or 0.0) if d.purchase else 0.0
            delivered_value += float(d.quantity or 0.0) * rate
            mat = d.material
            detail = f"PO #{d.purchase_id}"
            if project_names.get(int(d.project_id or 0)):
                detail += f" · to {project_names[int(d.project_id)]}"
            if stage_names.get(int(d.stage_id or 0)):
                detail += f" · {stage_names[int(d.stage_id)]}"
            events.append(make_event(
                d.date or d.created_at, 'delivery', 'bg-primary', 'fa-truck-fast',
                f"Delivered {fmt_qty(d.quantity)} {(mat.unit if mat else '') or ''} {(mat.name if mat else 'Item')} to site",
                detail, ref=d.id))

        for u in (UsageLogV2.query
                  .filter(UsageLogV2.purchase_id.in_(po_ids), UsageLogV2.is_void == False)
                  .all()):
            used_total += float(u.cost or 0.0)
            mat = u.material
            detail = f"PO #{u.purchase_id}"
            if project_names.get(int(u.project_id or 0)):
                detail += f" · {project_names[int(u.project_id)]}"
            if stage_names.get(int(u.stage_id or 0)):
                detail += f" · {stage_names[int(u.stage_id)]}"
            detail += f" · Cost {fmt_rs(u.cost)}"
            events.append(make_event(
                u.date or u.created_at, 'usage', 'bg-danger', 'fa-layer-group',
                f"Used {fmt_qty(u.quantity)} {(mat.unit if mat else '') or ''} {(mat.name if mat else 'Item')}",
                detail, ref=u.id))

    paid_total = 0.0
    for row in (SupplierLedger.query
                .filter(SupplierLedger.supplier_id == supplier.id,
                        SupplierLedger.entry_type == 'credit',
                        SupplierLedger.is_void == False)
                .all()):
        paid_total += float(row.amount or 0.0)
        ref_label = (row.reference_type or 'payment').strip().replace('_', ' ').title()
        detail = ref_label
        if row.note:
            detail += f" · {row.note}"
        events.append(make_event(
            row.created_at, 'payment', 'bg-success', 'fa-money-bill-wave',
            f"Paid {fmt_rs(row.amount)} to {supplier.name}", detail, ref=row.id))

    totals = {
        'ordered': ordered_total,
        'delivered': delivered_value,
        'used': used_total,
        'paid': paid_total,
    }
    return events, totals


def account_story_events(account):
    """Account story: money in/out of one account, in sequence."""
    project_names = {int(p.id): (p.name or '') for p in Project.query.all()}
    stage_names = {int(s.id): (s.name or '') for s in Stage.query.all()}
    events = []
    total_in = 0.0
    total_out = 0.0
    txns = (AccountTransaction.query
            .filter(AccountTransaction.is_void == False,
                    or_(AccountTransaction.from_account_id == account.id,
                        AccountTransaction.to_account_id == account.id))
            .order_by(AccountTransaction.date.asc(), AccountTransaction.created_at.asc(),
                      AccountTransaction.id.asc())
            .all())
    for txn in txns:
        amount = float(txn.amount or 0.0)
        is_in = int(txn.to_account_id or 0) == int(account.id) and int(txn.from_account_id or 0) != int(account.id)
        is_out = int(txn.from_account_id or 0) == int(account.id) and int(txn.to_account_id or 0) != int(account.id)
        if is_in:
            total_in += amount
            other = txn.from_account
            title = f"Received {fmt_rs(amount)}" + (f" from {other.name}" if other else '')
            kind, badge, icon = 'in', 'bg-success', 'fa-arrow-down'
        elif is_out:
            total_out += amount
            other = txn.to_account
            title = f"Paid {fmt_rs(amount)}" + (f" to {other.name}" if other else '')
            kind, badge, icon = 'out', 'bg-warning text-dark', 'fa-arrow-up'
        else:
            title = f"Transfer {fmt_rs(amount)}"
            kind, badge, icon = 'transfer', 'bg-secondary', 'fa-right-left'
        detail_parts = [(txn.type or '').replace('_', ' ').title()]
        if txn.party_name:
            detail_parts.append(str(txn.party_name))
        if project_names.get(int(txn.project_id or 0)):
            detail_parts.append(project_names[int(txn.project_id)])
        if stage_names.get(int(txn.stage_id or 0)):
            detail_parts.append(stage_names[int(txn.stage_id)])
        if txn.note:
            detail_parts.append(str(txn.note))
        day = txn.date or (txn.created_at.date() if txn.created_at else None) or _pkt_today()
        events.append(make_event(
            day, kind, badge, icon, title,
            ' · '.join(p for p in detail_parts if p), ref=txn.id))
    return events, {'in': total_in, 'out': total_out}


def party_story_events(party):
    """Person story: tagged money transactions + this party's loan movements.

    The transaction behind a loan movement is told once — as the loan
    event — and excluded from the plain transaction list.
    """
    key = party_name_key(party.name)
    loan_name_key = func.lower(func.trim(func.coalesce(Loan.party_name, '')))
    project_names = {int(p.id): (p.name or '') for p in Project.query.all()}
    events = []
    total_in = 0.0
    total_out = 0.0

    loan_txn_ids = set()
    loans = (Loan.query
             .filter(Loan.status != 'void',
                     or_(Loan.party_id == int(party.id), loan_name_key == key))
             .all())
    for loan in loans:
        is_taken = (loan.direction or '').strip().lower() == 'received'
        code = loan.loan_code or f'LN-{loan.id}'
        for m in (loan.movements or []):
            if getattr(m, 'is_void', False):
                continue
            if m.account_txn_id:
                loan_txn_ids.add(int(m.account_txn_id))
            amount = float(m.amount or 0.0)
            kind = (m.kind or '').strip().lower()
            actor = getattr(m, 'created_by', None)
            detail = code
            if float(m.interest_amount or 0.0) > 0:
                detail += f" · interest {fmt_rs(m.interest_amount)}"
            if kind == 'disbursement' and is_taken:
                total_in += amount
                events.append(make_event(
                    m.date, 'loan taken', 'bg-primary', 'fa-hand-holding-dollar',
                    f"Loan taken — received {fmt_rs(amount)} from {party.name}",
                    detail, ref=m.id, actor=actor))
            elif kind == 'disbursement':
                total_out += amount
                events.append(make_event(
                    m.date, 'loan given', 'bg-dark', 'fa-money-bill-transform',
                    f"Loan given — paid {fmt_rs(amount)} to {party.name}",
                    detail, ref=m.id, actor=actor))
            elif kind == 'repayment':
                total_out += amount
                events.append(make_event(
                    m.date, 'loan repaid', 'bg-warning text-dark', 'fa-rotate-left',
                    f"Loan repaid — paid {fmt_rs(amount)} to {party.name}",
                    detail, ref=m.id, actor=actor))
            elif kind == 'recovery':
                total_in += amount
                events.append(make_event(
                    m.date, 'loan recovered', 'bg-success', 'fa-rotate-right',
                    f"Loan recovered — received {fmt_rs(amount)} from {party.name}",
                    detail, ref=m.id, actor=actor))
            elif kind == 'writeoff':
                events.append(make_event(
                    m.date, 'write-off', 'bg-secondary', 'fa-ban',
                    f"Loan written off — {fmt_rs(amount)} ({code})",
                    detail, ref=m.id, actor=actor))
            else:
                events.append(make_event(
                    m.date, 'loan', 'bg-secondary', 'fa-handshake-angle',
                    f"Loan adjustment — {fmt_rs(amount)} ({code})",
                    detail, ref=m.id, actor=actor))

    owned_project_ids = [int(p.id) for p in Project.query.filter(
        or_(Project.client_party_id == int(party.id),
            func.lower(func.trim(func.coalesce(Project.client, ''))) == key)).all()]
    conds = [func.lower(func.trim(func.coalesce(AccountTransaction.party_name, ''))) == key]
    if owned_project_ids:
        conds.append(AccountTransaction.project_id.in_(owned_project_ids))
    txns = (AccountTransaction.query
            .filter(AccountTransaction.is_void == False, or_(*conds))  # noqa: E712
            .order_by(AccountTransaction.date.asc(), AccountTransaction.created_at.asc(),
                      AccountTransaction.id.asc())
            .all())
    for txn in txns:
        if int(txn.id or 0) in loan_txn_ids:
            continue
        amount = float(txn.amount or 0.0)
        direction = (_txn_direction(txn.type) or '').strip().lower()
        detail_parts = [(txn.type or '').replace('_', ' ').title()]
        if txn.from_account:
            detail_parts.append(f"from {txn.from_account.name}")
        if txn.to_account:
            detail_parts.append(f"to {txn.to_account.name}")
        if project_names.get(int(txn.project_id or 0)):
            detail_parts.append(project_names[int(txn.project_id)])
        if txn.note:
            detail_parts.append(str(txn.note))
        detail = ' · '.join(p for p in detail_parts if p)
        if direction == 'receive':
            total_in += amount
            events.append(make_event(
                txn.date or txn.created_at, 'received', 'bg-success', 'fa-arrow-down',
                f"Received {fmt_rs(amount)} from {party.name}", detail, ref=txn.id))
        elif direction == 'pay':
            total_out += amount
            events.append(make_event(
                txn.date or txn.created_at, 'paid', 'bg-warning text-dark', 'fa-arrow-up',
                f"Paid {fmt_rs(amount)} to {party.name}", detail, ref=txn.id))
        else:
            events.append(make_event(
                txn.date or txn.created_at, 'transaction', 'bg-secondary', 'fa-list',
                f"{fmt_rs(amount)} — {party.name}", detail, ref=txn.id))

    return events, {'in': total_in, 'out': total_out}


# ---------------------------------------------------------------------------
# Global search (Phase 3) — one box for PO #, names, amount and date.
# ---------------------------------------------------------------------------

_SEARCH_LIMIT = 15


def _like(query):
    escaped = (query or '').replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
    return f'%{escaped}%'


def _contains(column, query):
    return column.ilike(_like(query), escape='\\')


def _parse_amount(query):
    text = (query or '').strip().lower()
    for prefix in ('rs.', 'rs', 'pkr'):
        if text.startswith(prefix):
            text = text[len(prefix):].strip()
            break
    text = text.replace(',', '').strip()
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def _parse_search_date(query):
    text = (query or '').strip().lower()
    if text == 'today':
        return _pkt_today()
    if text == 'yesterday':
        return _pkt_today() - timedelta(days=1)
    try:
        return _date.fromisoformat(text)
    except ValueError:
        pass
    for fmt in ('%d/%m/%Y', '%d-%m-%Y'):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _group(label, icon, total, results):
    if not total:
        return None
    return {'label': label, 'icon': icon, 'total': int(total),
            'results': results, 'more': max(int(total) - len(results), 0)}


def search_records(query):
    """Search everything by PO #, name, amount or date (Phase 3).

    Returns ``{'query', 'amount', 'date', 'groups'}`` where each group is
    ``{label, icon, total, results:[{title, detail, url}], more}``.
    Voided purchase orders are included but labelled — search must never
    silently hide a record.
    """
    q = (query or '').strip()
    amount = _parse_amount(q)
    search_date = _parse_search_date(q)
    groups = []
    if not q:
        return {'query': q, 'amount': amount, 'date': search_date, 'groups': groups}

    # --- Purchase orders -----------------------------------------------------
    po_conds = [
        _contains(PurchaseV2.challan_no, q),
        _contains(MaterialV2.name, q),
        _contains(Supplier.name, q),
    ]
    if q.isdigit():
        po_conds.append(PurchaseV2.id == int(q))
    if amount is not None:
        po_conds.append(or_(PurchaseV2.total_amount == amount,
                            PurchaseV2.unit_price == amount))
    po_q = (PurchaseV2.query
            .outerjoin(MaterialV2, MaterialV2.id == PurchaseV2.material_id)
            .outerjoin(Supplier, Supplier.id == PurchaseV2.supplier_id)
            .filter(or_(*po_conds)))
    po_total = po_q.count()
    po_results = []
    for po in po_q.order_by(PurchaseV2.id.desc()).limit(_SEARCH_LIMIT).all():
        mat = po.material
        title = (f"PO #{po.id} — {fmt_qty(po.quantity)} "
                 f"{(mat.unit if mat else '') or ''} {(mat.name if mat else 'Item')}".strip())
        detail_bits = []
        if po.supplier:
            detail_bits.append(po.supplier.name)
        if po.date:
            detail_bits.append(po.date.strftime('%d %b %Y'))
        detail_bits.append(fmt_rs(po.total_amount))
        if po.challan_no:
            detail_bits.append(f"Challan {po.challan_no}")
        if po.is_void:
            detail_bits.append('Voided')
        po_results.append({'title': title, 'detail': ' · '.join(detail_bits),
                           'url': url_for('hdc_purchase_chain', purchase_id=po.id)})
    g = _group('Purchase Orders', 'fa-cart-shopping', po_total, po_results)
    if g:
        groups.append(g)

    # --- Projects -------------------------------------------------------------
    pr_q = Project.query.filter(or_(_contains(Project.name, q),
                                    _contains(Project.client, q),
                                    _contains(Project.project_code, q)))
    pr_results = [{'title': p.name or f'Project #{p.id}',
                   'detail': ' · '.join(x for x in [p.project_code or '', p.client or '', (p.status or '').title()] if x),
                   'url': url_for('hdc_project_detail', pid=p.id)}
                  for p in pr_q.order_by(Project.name.asc()).limit(_SEARCH_LIMIT).all()]
    g = _group('Projects', 'fa-project-diagram', pr_q.count(), pr_results)
    if g:
        groups.append(g)

    # --- Suppliers ------------------------------------------------------------
    sup_q = Supplier.query.filter(_contains(Supplier.name, q))
    sup_results = [{'title': s.name or f'Supplier #{s.id}',
                    'detail': ' · '.join(x for x in [(s.status or '').title(), 'Voided' if s.is_void else ''] if x),
                    'url': url_for('hdc_supplier_story', supplier_id=s.id)}
                   for s in sup_q.order_by(Supplier.name.asc()).limit(_SEARCH_LIMIT).all()]
    g = _group('Suppliers', 'fa-truck-loading', sup_q.count(), sup_results)
    if g:
        groups.append(g)

    # --- People / parties -------------------------------------------------------
    pa_q = CashFlowParty.query.filter(_contains(CashFlowParty.name, q))
    pa_results = [{'title': p.name or f'Party #{p.id}',
                   'detail': (p.party_type or '').replace('_', ' ').title(),
                   'url': url_for('hdc_party_story', party_id=p.id)}
                  for p in pa_q.order_by(CashFlowParty.name.asc()).limit(_SEARCH_LIMIT).all()]
    g = _group('People', 'fa-users', pa_q.count(), pa_results)
    if g:
        groups.append(g)

    # --- Workers ------------------------------------------------------------------
    wk_q = Worker.query.filter(_contains(Worker.name, q))
    wk_results = [{'title': w.name or f'Worker #{w.id}',
                   'detail': ('Active' if w.active_status else 'Inactive'),
                   'url': url_for('hdc_worker_ledger', wid=w.id)}
                  for w in wk_q.order_by(Worker.name.asc()).limit(_SEARCH_LIMIT).all()]
    g = _group('Workers', 'fa-helmet-safety', wk_q.count(), wk_results)
    if g:
        groups.append(g)

    # --- Subcontractors -------------------------------------------------------------
    sc_q = Subcontractor.query.filter(_contains(Subcontractor.name, q))
    sc_results = [{'title': s.name or f'Subcontractor #{s.id}',
                   'detail': s.work_type or '',
                   'url': url_for('hdc_subcontractor_ledger', sid=s.id)}
                  for s in sc_q.order_by(Subcontractor.name.asc()).limit(_SEARCH_LIMIT).all()]
    g = _group('Subcontractors', 'fa-hard-hat', sc_q.count(), sc_results)
    if g:
        groups.append(g)

    # --- Materials ---------------------------------------------------------------------
    mt_q = MaterialV2.query.filter(_contains(MaterialV2.name, q))
    mt_results = []
    for m in mt_q.order_by(MaterialV2.name.asc()).limit(_SEARCH_LIMIT).all():
        detail_bits = [m.unit or '']
        if getattr(m, 'category', None) is not None and m.category:
            detail_bits.append(m.category.name or '')
        if m.is_void:
            detail_bits.append('Voided')
        mt_results.append({'title': m.name or f'Material #{m.id}',
                           'detail': ' · '.join(x for x in detail_bits if x),
                           'url': url_for('hdc_purchase_v2_stock', material_id=m.id)})
    g = _group('Materials', 'fa-boxes-stacked', mt_q.count(), mt_results)
    if g:
        groups.append(g)

    # --- Money & dates -------------------------------------------------------------------
    money = []
    money_total = 0
    if amount is not None:
        at_q = AccountTransaction.query.filter(AccountTransaction.amount == amount)
        money_total += at_q.count()
        for txn in at_q.order_by(AccountTransaction.date.desc(), AccountTransaction.id.desc()).limit(8).all():
            acc_id = txn.to_account_id or txn.from_account_id
            money.append({'title': f"{(txn.type or '').replace('_', ' ').title()} — {fmt_rs(txn.amount)}",
                          'detail': ' · '.join(x for x in [
                              txn.date.strftime('%d %b %Y') if txn.date else '',
                              txn.party_name or '',
                              (txn.from_account.name if txn.from_account else ''),
                              (txn.to_account.name if txn.to_account else ''),
                              'Voided' if txn.is_void else ''] if x),
                          'url': url_for('hdc_account_story', account_id=acc_id) if acc_id else url_for('hdc_global_search', q=q)})
        sl_q = SupplierLedger.query.filter(SupplierLedger.amount == amount)
        money_total += sl_q.count()
        for row in sl_q.order_by(SupplierLedger.created_at.desc()).limit(8).all():
            verb = 'Paid' if str(row.entry_type).lower() == 'credit' else 'Billed'
            money.append({'title': f"{verb} {fmt_rs(row.amount)}",
                          'detail': ' · '.join(x for x in [row.supplier.name if row.supplier else '',
                                                            (row.reference_type or '').title(),
                                                            'Voided' if row.is_void else ''] if x),
                          'url': url_for('hdc_supplier_story', supplier_id=row.supplier_id)})
        us_q = UsageLogV2.query.filter(UsageLogV2.cost == amount)
        money_total += us_q.count()
        for u in us_q.order_by(UsageLogV2.date.desc()).limit(8).all():
            mat = u.material
            money.append({'title': f"Used {fmt_qty(u.quantity)} {(mat.unit if mat else '') or ''} {(mat.name if mat else 'Item')} — {fmt_rs(u.cost)}",
                          'detail': ' · '.join(x for x in [u.date.strftime('%d %b %Y') if u.date else '',
                                                            'Voided' if u.is_void else ''] if x),
                          'url': url_for('hdc_purchase_chain', purchase_id=u.purchase_id) if u.purchase_id else url_for('hdc_project_detail', pid=u.project_id)})
    if search_date is not None:
        po_dq = PurchaseV2.query.filter(PurchaseV2.date == search_date)
        money_total += po_dq.count()
        for po in po_dq.order_by(PurchaseV2.id.desc()).limit(8).all():
            mat = po.material
            money.append({'title': f"Ordered {fmt_qty(po.quantity)} {(mat.unit if mat else '') or ''} {(mat.name if mat else 'Item')} — PO #{po.id}",
                          'detail': ' · '.join(x for x in [po.supplier.name if po.supplier else '', fmt_rs(po.total_amount), 'Voided' if po.is_void else ''] if x),
                          'url': url_for('hdc_purchase_chain', purchase_id=po.id)})
        de_q = Delivery.query.filter(Delivery.date == search_date)
        money_total += de_q.count()
        for d in de_q.order_by(Delivery.id.desc()).limit(8).all():
            mat = d.material
            money.append({'title': f"Received {fmt_qty(d.quantity)} {(mat.unit if mat else '') or ''} {(mat.name if mat else 'Item')} — PO #{d.purchase_id}",
                          'detail': ' · '.join(x for x in ['Voided' if d.is_void else ''] if x),
                          'url': url_for('hdc_purchase_chain', purchase_id=d.purchase_id)})
        us_dq = UsageLogV2.query.filter(UsageLogV2.date == search_date)
        money_total += us_dq.count()
        for u in us_dq.order_by(UsageLogV2.id.desc()).limit(8).all():
            mat = u.material
            money.append({'title': f"Used {fmt_qty(u.quantity)} {(mat.unit if mat else '') or ''} {(mat.name if mat else 'Item')} — {fmt_rs(u.cost)}",
                          'detail': ' · '.join(x for x in ['Voided' if u.is_void else ''] if x),
                          'url': url_for('hdc_purchase_chain', purchase_id=u.purchase_id) if u.purchase_id else url_for('hdc_project_detail', pid=u.project_id)})
    if len(q) >= 3 and amount is None and search_date is None:
        at_q = AccountTransaction.query.filter(or_(_contains(AccountTransaction.note, q),
                                                   _contains(AccountTransaction.party_name, q)))
        money_total += at_q.count()
        for txn in at_q.order_by(AccountTransaction.date.desc(), AccountTransaction.id.desc()).limit(10).all():
            acc_id = txn.to_account_id or txn.from_account_id
            money.append({'title': f"{(txn.type or '').replace('_', ' ').title()} — {fmt_rs(txn.amount)}",
                          'detail': ' · '.join(x for x in [
                              txn.date.strftime('%d %b %Y') if txn.date else '',
                              txn.party_name or '', txn.note or '',
                              'Voided' if txn.is_void else ''] if x),
                          'url': url_for('hdc_account_story', account_id=acc_id) if acc_id else url_for('hdc_global_search', q=q)})
    g = _group('Money & Dates', 'fa-money-bill-wave', money_total, money)
    if g:
        groups.append(g)

    return {'query': q, 'amount': amount, 'date': search_date, 'groups': groups}
