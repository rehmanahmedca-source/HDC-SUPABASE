"""Phase 7 cutover reconciliation — totals before/after, group by group.

Read-only by construction (SELECTs only): the report that proves the
fresh-start cutover changed no number. Presented per group (masters /
stock / money / integrity) so the owner approves group-by-group,
Data-Health style, before the legacy-readonly switch flips.

Money is reported in integer minor units (rupees x 100). Live and
voided counts are always shown separately — nothing hidden.
"""

from sqlalchemy import func

from hdc.extensions import db
from hdc.models import (
    Account, AccountTransaction, CashFlowEntry, CashFlowParty, Delivery,
    Expense, MaterialV2, OwnerPayment, Person, PersonRole, Project,
    PurchaseV2, Stage, SubcontractPayment, Subcontractor, Supplier,
    SupplierLedger, UsageLogV2, Worker,
)
from hdc.models.office import OfficeStaff


def _minor(value):
    return int(round(float(value or 0.0) * 100))


def _count(model, *filters):
    query = db.session.query(func.count(model.id))
    for f in filters:
        query = query.filter(f)
    return int(query.scalar() or 0)


def _sum_minor(column, *filters):
    query = db.session.query(func.coalesce(func.sum(column), 0.0))
    for f in filters:
        query = query.filter(f)
    return _minor(query.scalar())


def _live(model):
    return model.is_void == False  # noqa: E712


def _masters():
    roles = {}
    for role, total in (db.session.query(PersonRole.role,
                                         func.count(PersonRole.id))
                        .group_by(PersonRole.role).all()):
        roles[role] = int(total)
    return {
        'label': 'Masters',
        'rows': [
            ('Workers (legacy)', _count(Worker)),
            ('  of which inactive', _count(Worker,
                                           Worker.active_status == False)),  # noqa: E712
            ('Subcontractors (legacy)', _count(Subcontractor)),
            ('Office staff (legacy)', _count(OfficeStaff)),
            ('Cash-flow parties (legacy names)', _count(CashFlowParty)),
            ('Persons (unified)', _count(Person, _live(Person))),
            ('Person roles — worker', roles.get('worker', 0)),
            ('Person roles — subcontractor',
             roles.get('subcontractor', 0)),
            ('Person roles — office_staff',
             roles.get('office_staff', 0)),
            ('Person roles — party (native)', roles.get('party', 0)),
            ('Person roles — supplier (native)',
             roles.get('supplier', 0)),
            ('Suppliers', _count(Supplier, _live(Supplier))),
            ('Materials', _count(MaterialV2)),
            ('Projects', _count(Project)),
            ('Stages', _count(Stage)),
        ],
    }


def _stock():
    live_po = (PurchaseV2.is_void == False)  # noqa: E712
    purchased = _sum_minor(PurchaseV2.total_amount, live_po)
    delivered_value = _minor(
        db.session.query(func.coalesce(
            func.sum(Delivery.quantity * PurchaseV2.unit_price), 0.0))
        .join(PurchaseV2, PurchaseV2.id == Delivery.purchase_id)
        .filter(Delivery.is_void == False,  # noqa: E712
                PurchaseV2.is_void == False)  # noqa: E712
        .scalar())
    used = _sum_minor(UsageLogV2.cost, _live(UsageLogV2))

    # Negative scopes + over-delivered, batched like the Phase 3 list.
    pos = (PurchaseV2.query.filter(live_po)
           .with_entities(PurchaseV2.id, PurchaseV2.quantity,
                          PurchaseV2.project_id, PurchaseV2.stage_id)
           .all())
    ids = [p.id for p in pos]
    delivered_map, used_map = {}, {}
    if ids:
        delivered_map = {pid: float(t or 0.0) for pid, t in
                         db.session.query(
                             Delivery.purchase_id,
                             func.coalesce(func.sum(Delivery.quantity), 0.0))
                         .filter(Delivery.purchase_id.in_(ids),
                                 Delivery.is_void == False)  # noqa: E712
                         .group_by(Delivery.purchase_id).all()}
        used_map = {pid: float(t or 0.0) for pid, t in
                    db.session.query(
                        UsageLogV2.purchase_id,
                        func.coalesce(func.sum(UsageLogV2.quantity), 0.0))
                    .filter(UsageLogV2.purchase_id.in_(ids),
                            UsageLogV2.is_void == False)  # noqa: E712
                        .group_by(UsageLogV2.purchase_id).all()}
    negative = over = 0
    for po in pos:
        d, u = delivered_map.get(po.id, 0.0), used_map.get(po.id, 0.0)
        if u > d + 1e-9:
            negative += 1
        if d > float(po.quantity or 0.0) + 1e-9:
            over += 1

    return {
        'label': 'Stock (live rows)',
        'rows': [
            ('Purchase orders — live', _count(PurchaseV2, live_po)),
            ('Purchase orders — voided', _count(PurchaseV2,
                                                 PurchaseV2.is_void == True)),  # noqa: E712
            ('Purchased (Rs minor)', purchased),
            ('Deliveries — live', _count(Delivery, _live(Delivery))),
            ('Delivered value (Rs minor)', delivered_value),
            ('Usages — live', _count(UsageLogV2, _live(UsageLogV2))),
            ('Used cost (Rs minor)', used),
            ('Unused value (Rs minor)', delivered_value - used),
            ('Negative-stock POs (used > delivered)', negative),
            ('Over-delivered POs', over),
        ],
    }


def _money():
    debit = _sum_minor(SupplierLedger.amount,
                       _live(SupplierLedger),
                       SupplierLedger.entry_type == 'debit')
    credit = _sum_minor(SupplierLedger.amount,
                        _live(SupplierLedger),
                        SupplierLedger.entry_type == 'credit')
    return {
        'label': 'Money (live rows)',
        'rows': [
            ('Accounts (live)', _count(Account, _live(Account))),
            ('Account transactions — live',
             _count(AccountTransaction, _live(AccountTransaction))),
            ('Cash-flow register entries — live',
             _count(CashFlowEntry, _live(CashFlowEntry))),
            ('Supplier ledger billed (Rs minor)', debit),
            ('Supplier ledger paid (Rs minor)', credit),
            ('Supplier net payable (Rs minor)', debit - credit),
            ('Client receipts (Rs minor)',
             _sum_minor(OwnerPayment.amount, _live(OwnerPayment))),
            ('Project expenses (Rs minor)',
             _sum_minor(Expense.amount, _live(Expense))),
            ('Subcontract payments (Rs minor)',
             _sum_minor(SubcontractPayment.amount,
                        _live(SubcontractPayment))),
        ],
    }


def _integrity():
    dup_keys = (db.session.query(CashFlowEntry.idempotency_key)
                .filter(CashFlowEntry.idempotency_key.isnot(None),
                        CashFlowEntry.is_void == False)  # noqa: E712
                .group_by(CashFlowEntry.idempotency_key)
                .having(func.count(CashFlowEntry.id) > 1)
                .count())
    return {
        'label': 'Integrity checks',
        'rows': [
            ('Duplicate idempotency keys (live)', int(dup_keys)),
            ('POs missing supplier', _count(
                PurchaseV2, PurchaseV2.supplier_id == None)),  # noqa: E712
            ('POs missing material', _count(
                PurchaseV2, PurchaseV2.material_id == None)),  # noqa: E712
        ],
    }


def build_cutover_report():
    """All groups. Pure reads — safe to run any time, any number of times."""
    return {
        'groups': [_masters(), _stock(), _money(), _integrity()],
    }


def render_markdown(report):
    lines = [
        '# Cutover reconciliation report',
        '',
        'Generated read-only. Money in Rs minor units (paise).',
        'Approve each group before flipping `HDC_LEGACY_READONLY`.',
        '',
    ]
    for group in report['groups']:
        lines.append(f"## {group['label']}")
        lines.append('')
        lines.append('| Measure | Value | Approved |')
        lines.append('|---|---|---|')
        for label, value in group['rows']:
            lines.append(f'| {label} | {value} | [ ] |')
        lines.append('')
    lines.append('Rollback: the legacy-readonly switch is one env var; '
                 'unsetting it restores full legacy booking immediately.')
    return '\n'.join(lines) + '\n'
