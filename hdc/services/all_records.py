"""All Records: one read-only, filterable list across the app.

Nothing here writes.  Three separate views are kept so a single purchase is
never added up twice with the payment for it:

* money    - the accounts ledger (every rupee that moved between accounts)
* material - purchase orders, deliveries and site usage
* work     - worker and office-staff ledger entries
"""
from sqlalchemy.orm import joinedload

from hdc.models.accounts import AccountTransaction
from hdc.models.materials import Delivery, PurchaseV2, UsageLogV2
from hdc.models.office import OfficeStaffLedger
from hdc.models.projects import Project, Stage
from hdc.models.workforce import LabourLedger
from hdc.services.actors import actor_map

OWN_TYPES = {'company', 'cash', 'bank'}
VIEWS = (('money', 'Money'), ('material', 'Material'), ('work', 'Work & wages'))


def _row(obj, **values):
    row = dict(date=obj.date, kind='', project_id=None, stage_id=None, who='',
               details='', qty=None, unit='', amount=0.0, flow='', by='', obj=obj,
               ref=obj.id)
    row.update(values)
    return row


def _text(value):
    return str(value or '').replace('_', ' ').strip()


def _scope(query, model, date_from, date_to):
    query = query.filter(model.is_void == False)  # noqa: E712
    if date_from:
        query = query.filter(model.date >= date_from)
    if date_to:
        query = query.filter(model.date <= date_to)
    return query


def _money(date_from, date_to):
    query = AccountTransaction.query.options(
        joinedload(AccountTransaction.from_account),
        joinedload(AccountTransaction.to_account))
    rows = []
    for t in _scope(query, AccountTransaction, date_from, date_to).all():
        src, dst = t.from_account, t.to_account
        own_src = bool(src) and (src.type or '').lower() in OWN_TYPES
        own_dst = bool(dst) and (dst.type or '').lower() in OWN_TYPES
        flow = ('transfer' if own_src and own_dst else
                'out' if own_src else 'in' if own_dst else 'other')
        who = ' \u2192 '.join(x for x in (src.name if src else '', dst.name if dst else '') if x)
        if t.party_name and t.party_name not in who:
            who = f'{who} ({t.party_name})'
        rows.append(_row(t, kind=_text(t.type).title(), project_id=t.project_id,
                         stage_id=t.stage_id, who=who, details=t.note or '',
                         amount=float(t.amount or 0), flow=flow))
    return rows


def _material(date_from, date_to):
    rows = []
    q = PurchaseV2.query.options(joinedload(PurchaseV2.supplier), joinedload(PurchaseV2.material))
    for p in _scope(q, PurchaseV2, date_from, date_to).all():
        rows.append(_row(p, kind='Bought', project_id=p.project_id, stage_id=p.stage_id,
                         who=p.supplier.name if p.supplier else '',
                         details=p.material.name if p.material else '',
                         qty=float(p.quantity or 0), unit=p.material.unit if p.material else '',
                         amount=float(p.total_amount or 0), flow='bought'))
    q = Delivery.query.options(joinedload(Delivery.material),
                               joinedload(Delivery.purchase).joinedload(PurchaseV2.supplier))
    for d in _scope(q, Delivery, date_from, date_to).all():
        po = d.purchase
        rows.append(_row(d, kind='Moved out' if float(d.quantity or 0) < 0 else 'Delivered', project_id=d.project_id, stage_id=d.stage_id,
                         who=po.supplier.name if po and po.supplier else '',
                         details=d.material.name if d.material else '',
                         qty=float(d.quantity or 0), unit=d.material.unit if d.material else '',
                         amount=float(d.quantity or 0) * float(po.unit_price or 0 if po else 0),
                         flow='delivered'))
    q = UsageLogV2.query.options(joinedload(UsageLogV2.material),
                                 joinedload(UsageLogV2.purchase).joinedload(PurchaseV2.supplier))
    for u in _scope(q, UsageLogV2, date_from, date_to).all():
        po = u.purchase
        rows.append(_row(u, kind='Used', project_id=u.project_id, stage_id=u.stage_id,
                         who=po.supplier.name if po and po.supplier else '',
                         details=u.material.name if u.material else '',
                         qty=float(u.quantity or 0), unit=u.material.unit if u.material else '',
                         amount=float(u.cost or 0), flow='used'))
    return rows


def _work(date_from, date_to):
    rows = []
    q = LabourLedger.query.options(joinedload(LabourLedger.worker))
    for r in _scope(q, LabourLedger, date_from, date_to).all():
        rows.append(_row(r, kind='Worker ' + _text(r.entry_type), project_id=r.project_id,
                         stage_id=r.stage_id, who=r.worker.name if r.worker else '',
                         details=r.notes or '', amount=float(r.amount or 0)))
    q = OfficeStaffLedger.query
    from hdc.models.office import OfficeStaff
    names = {s.id: s.name for s in OfficeStaff.query.all()}
    for r in _scope(q, OfficeStaffLedger, date_from, date_to).all():
        rows.append(_row(r, kind='Office staff ' + _text(r.entry_type),
                         who=names.get(r.staff_id, ''), details=r.notes or '',
                         amount=float(r.amount or 0)))
    return rows


LOADERS = {'money': _money, 'material': _material, 'work': _work}


def collect(view, *, date_from=None, date_to=None, project='', stage_id=None,
            kind='', who='', text=''):
    """Return ``(rows, kinds, names)``.  ``project`` is an id, 'none' or ''."""
    rows = LOADERS[view](date_from, date_to)
    projects = {p.id: p.name for p in Project.query.all()}
    stages = {s.id: s.name for s in Stage.query.all()}
    for row in rows:
        row['project'] = projects.get(row['project_id'], '')
        row['stage'] = stages.get(row['stage_id'], '')
    kinds = sorted({r['kind'] for r in rows})
    names = sorted({r['who'] for r in rows if r['who']})
    if project == 'none':
        rows = [r for r in rows if not r['project_id']]
    elif project.isdigit():
        rows = [r for r in rows if r['project_id'] == int(project)]
    if stage_id:
        rows = [r for r in rows if r['stage_id'] == stage_id]
    if kind:
        rows = [r for r in rows if r['kind'] == kind]
    if who:
        rows = [r for r in rows if r['who'] == who]
    words = text.lower().split()
    if words:
        def haystack(r):
            return ' '.join(str(r[k]) for k in ('date', 'kind', 'project', 'stage', 'who',
                                                'details', 'ref')).lower() + f" {r['amount']:.0f}"
        rows = [r for r in rows if all(w in haystack(r) for w in words)]
    rows.sort(key=lambda r: (str(r['date'] or ''), r['ref']), reverse=True)
    return rows, kinds, names


def totals(view, rows):
    def add(flow):
        return sum(r['amount'] for r in rows if r['flow'] == flow)
    if view == 'money':
        return [('Money in', add('in'), 'good'), ('Money out', add('out'), 'bad'),
                ('In minus out', add('in') - add('out'), ''), ('Transfers', add('transfer'), '')]
    if view == 'material':
        return [('Bought', add('bought'), ''), ('Delivered', add('delivered'), ''),
                ('Used', add('used'), '')]
    by_kind = {}
    for r in rows:
        by_kind[r['kind']] = by_kind.get(r['kind'], 0.0) + r['amount']
    return [(k, v, '') for k, v in sorted(by_kind.items())]


def add_entered_by(rows):
    """Fill the 'by' column for the rows about to be shown."""
    groups = {}
    for row in rows:
        groups.setdefault(type(row['obj']), []).append(row)
    for group in groups.values():
        found = actor_map([r['obj'] for r in group])
        for r in group:
            r['by'] = (found.get(r['ref']) or {}).get('created_by', '')
