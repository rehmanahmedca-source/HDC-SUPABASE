"""Company Position: what we have, what is ours to collect and what we owe.

Read-only.  Balances come from the same helpers the person pages use.  Inactive
people and suppliers are included, because money owed does not disappear when
somebody is switched off in a dropdown.
"""
from sqlalchemy import func

from hdc.extensions import db
from hdc.models.materials import Delivery, PurchaseV2, Supplier, SupplierLedger, UsageLogV2
from hdc.models.office import OfficeStaff
from hdc.models.projects import Project
from hdc.models.subcontract import Subcontractor
from hdc.models.tool_rental import ToolRental, ToolRentalDiscount, ToolRentalPayment
from hdc.models.workforce import Worker
from hdc.services.accounts import _list_accounts_with_balances
from hdc.services.ledger import _office_staff_ledger_snapshots, _worker_payable_snapshots
from hdc.services.loans import loan_rows

OWN_TYPES = ('company', 'cash', 'bank')


def _split(pairs):
    """(name, balance) -> what we owe (balance > 0) and paid in advance (< 0)."""
    owe = [(n, b) for n, b in pairs if b > 0.5]
    ahead = [(n, -b) for n, b in pairs if b < -0.5]
    return sorted(owe, key=lambda x: -x[1]), sorted(ahead, key=lambda x: -x[1])


def balances():
    """Owed and advance lists for every kind of person we pay."""
    ledger = {}
    for sid, kind, total in (db.session.query(
            SupplierLedger.supplier_id, SupplierLedger.entry_type,
            func.sum(SupplierLedger.amount))
            .filter(SupplierLedger.is_void == False)  # noqa: E712
            .group_by(SupplierLedger.supplier_id, SupplierLedger.entry_type).all()):
        kind = (kind or '').strip().lower()
        if kind == 'debit':
            sign = 1
        elif kind == 'credit':
            sign = -1
        else:
            continue
        ledger[sid] = ledger.get(sid, 0.0) + sign * float(total or 0)
    suppliers = [(s.name, ledger.get(s.id, 0.0)) for s in Supplier.query.all()]

    workers = Worker.query.all()
    snaps = _worker_payable_snapshots([w.id for w in workers])
    worker_pairs = [(w.name, snaps[w.id]['balance']) for w in workers]

    staff = OfficeStaff.query.all()
    staff_snaps = _office_staff_ledger_snapshots([s.id for s in staff])
    staff_pairs = [(s.name, float((staff_snaps.get(s.id) or {}).get('balance') or 0))
                   for s in staff]

    sub_owe, sub_ahead = [], []
    for s in Subcontractor.query.all():
        due = s.payable_amount - s.total_cleared
        if due > 0.5:
            sub_owe.append((s.name, due))
        elif due < -0.5:
            sub_ahead.append((s.name, -due))

    return {'Suppliers': _split(suppliers), 'Workers': _split(worker_pairs),
            'Office staff': _split(staff_pairs), 'Subcontractors': (sub_owe, sub_ahead)}


def _rentals():
    def totals(model):
        return dict(db.session.query(model.rental_id, func.sum(model.amount))
                    .filter(model.is_void == False)  # noqa: E712
                    .group_by(model.rental_id).all())
    paid, discount = totals(ToolRentalPayment), totals(ToolRentalDiscount)
    rows = []
    for r in ToolRental.query.filter(ToolRental.is_void == False).all():  # noqa: E712
        if (r.billing_type or '').strip().lower() == 'no_charge':
            continue
        due = float(r.total_amount or 0) - float(paid.get(r.id) or 0) - float(discount.get(r.id) or 0)
        if due > 0.5:
            rows.append((f'{r.customer_name or "Customer"} (rental #{r.id})', due))
    return rows


def _site_material():
    """Delivered minus used, valued at purchase price, per project and item."""
    stock = {}
    for model, sign in ((Delivery, 1), (UsageLogV2, -1)):
        for row in model.query.filter(model.is_void == False).all():  # noqa: E712
            key = (row.project_id, row.material_id)
            item = stock.setdefault(key, {'qty': 0.0, 'value': 0.0, 'row': row})
            qty = float(row.quantity or 0)
            if model is Delivery:
                value = qty * float(row.purchase.unit_price or 0 if row.purchase else 0)
            else:
                value = float(row.cost or 0)
            item['qty'] += sign * qty
            item['value'] += sign * value
    lines, problems = [], []
    for item in stock.values():
        row = item['row']
        material = row.material
        project = row.project
        if material is None or project is None:
            continue
        label = f'{material.name} at {project.name}: {item["qty"]:,.2f} {material.unit or ""}'
        if item['qty'] > 0.001:
            lines.append((label, item['value']))
        elif item['qty'] < -0.001:
            problems.append(label)
    return sorted(lines, key=lambda x: -x[1]), problems


def _not_delivered():
    delivered = dict(db.session.query(Delivery.purchase_id, func.sum(Delivery.quantity))
                     .filter(Delivery.is_void == False)  # noqa: E712
                     .group_by(Delivery.purchase_id).all())
    lines = []
    for p in PurchaseV2.query.filter(PurchaseV2.is_void == False).all():  # noqa: E712
        left = float(p.quantity or 0) - float(delivered.get(p.id) or 0)
        if left > 0.001 and p.material is not None and p.supplier is not None:
            lines.append((f'{p.material.name} from {p.supplier.name}: {left:,.2f} {p.material.unit or ""}',
                          left * float(p.unit_price or 0)))
    return lines


def position():
    accounts = [(a['name'], a['current_balance'])
                for a in _list_accounts_with_balances(include_inactive=True)
                if a['type'] in OWN_TYPES]
    people = balances()
    loans = loan_rows(status='open')
    material, problems = _site_material()

    collect = [(f'{kind}: advance paid', ahead) for kind, (_owe, ahead) in people.items()
               if kind != 'Subcontractors']
    collect.append(('Tool rentals not yet paid', _rentals()))
    collect.append(('Loans we gave', [(r['party_name'], r['outstanding'])
                                      for r in loans if r['direction'] == 'given']))
    owe = [(kind, owed) for kind, (owed, _ahead) in people.items()]
    owe.append(('Loans we took', [(r['party_name'], r['outstanding'])
                                  for r in loans if r['direction'] == 'received']))

    def group(label, lines):
        return {'label': label, 'total': sum(v for _n, v in lines), 'lines': lines}

    sections = {
        'money': [group('Cash and bank accounts', accounts)],
        'collect': [group(label, lines) for label, lines in collect],
        'material': [group('Material lying at sites', material)],
        'owe': [group(label, lines) for label, lines in owe],
    }
    sums = {key: sum(g['total'] for g in groups) for key, groups in sections.items()}

    projects = []
    for p in Project.query.order_by(Project.name).all():
        if (p.status or '').strip().lower() in ('cancelled', 'canceled'):
            continue
        contract, received = float(p.owner_contract_value or 0), float(p.total_received or 0)
        spent = float(p.total_cost or 0)
        projects.append({'id': p.id, 'name': p.name, 'contract': contract, 'received': received,
                         'spent': spent, 'left': contract - received, 'in_hand': received - spent})

    return {'sections': sections, 'sums': sums, 'projects': projects, 'problems': problems,
            'net': sums['money'] + sums['collect'] + sums['material'] - sums['owe'],
            'extra': [group('Bought but not yet delivered', _not_delivered()),
                      group('Paid to subcontractors above recorded work progress',
                            people['Subcontractors'][1])]}
