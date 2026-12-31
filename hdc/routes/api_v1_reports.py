"""Fresh Start /api/v1 Reports (Phase 6): reconciliation + statements.

    GET /api/v1/reports/reconciliation            Purchased/Delivered/Used/Paid gaps, explained per PO
    GET /api/v1/reports/statements/supplier/<id>  supplier ledger statement (running balance)
    GET /api/v1/reports/statements/project/<id>   project statement (totals = project story totals)

Every report accepts ``?format=csv|xlsx`` and downloads generated from
the *same* payload builders as the JSON — one number, two shapes,
never a re-computation.  Money is integer minor units everywhere;
project-statement totals come straight from ``project_story_events``
so the report and the story can never disagree.
"""

import csv
import io

from flask import Response, request
from sqlalchemy import func, or_

from hdc.extensions import db
from hdc.models.accounts import Expense, OwnerPayment
from hdc.models.materials import (
    Delivery, MaterialV2, PurchaseV2, Supplier, SupplierLedger,
    UsageLogV2,
)
from hdc.models.projects import Project
from hdc.models.subcontract import SubcontractPayment
from hdc.services.api_common import _require_read, err, ok
from hdc.services.listing import contains, paginate_list, parse_pagination
from hdc.services.story import project_story_events


def _minor(value):
    return int(round(float(value or 0.0) * 100))


# ----------------------------------------------------------------------
# Reconciliation
# ----------------------------------------------------------------------
def _po_query():
    query = PurchaseV2.query
    if request.args.get('include_void') not in ('1', 'true'):
        query = query.filter(PurchaseV2.is_void == False)  # noqa: E712
    supplier_id = request.args.get('supplier_id', type=int)
    if supplier_id:
        query = query.filter(PurchaseV2.supplier_id == supplier_id)
    project_id = request.args.get('project_id', type=int)
    if project_id:
        query = query.filter(PurchaseV2.project_id == project_id)
    q = (request.args.get('q') or '').strip()
    if q:
        query = query.outerjoin(MaterialV2,
                                MaterialV2.id == PurchaseV2.material_id) \
                     .outerjoin(Supplier,
                                Supplier.id == PurchaseV2.supplier_id) \
                     .filter(or_(contains(MaterialV2.name, q),
                                 contains(Supplier.name, q),
                                 contains(PurchaseV2.challan_no, q)))
    return query


def _reconciliation(purchase_query):
    """(lines, totals, gap_counts) for the given PO query (unbounded)."""
    pos = (purchase_query
           .order_by(PurchaseV2.date.desc(), PurchaseV2.id.desc()).all())
    ids = [po.id for po in pos]
    delivered_map, used_map, used_cost_map = {}, {}, {}
    if ids:
        delivered_map = {pid: float(total or 0.0) for pid, total in
                         db.session.query(
                             Delivery.purchase_id,
                             func.coalesce(func.sum(Delivery.quantity), 0.0))
                         .filter(Delivery.purchase_id.in_(ids),
                                 Delivery.is_void == False)  # noqa: E712
                         .group_by(Delivery.purchase_id).all()}
        used_map = {pid: float(total or 0.0) for pid, total in
                    db.session.query(
                        UsageLogV2.purchase_id,
                        func.coalesce(func.sum(UsageLogV2.quantity), 0.0))
                    .filter(UsageLogV2.purchase_id.in_(ids),
                            UsageLogV2.is_void == False)  # noqa: E712
                    .group_by(UsageLogV2.purchase_id).all()}
        used_cost_map = {pid: float(total or 0.0) for pid, total in
                         db.session.query(
                             UsageLogV2.purchase_id,
                             func.coalesce(func.sum(UsageLogV2.cost), 0.0))
                         .filter(UsageLogV2.purchase_id.in_(ids),
                                 UsageLogV2.is_void == False)  # noqa: E712
                         .group_by(UsageLogV2.purchase_id).all()}

    lines = []
    gap_counts = {}
    totals = {'purchased_minor': 0, 'delivered_value_minor': 0,
              'used_cost_minor': 0, 'remaining_value_minor': 0,
              'unused_value_minor': 0}
    for po in pos:
        if po.is_void:
            continue
        rate = float(po.unit_price or 0.0)
        ordered_qty = float(po.quantity or 0.0)
        delivered_qty = delivered_map.get(po.id, 0.0)
        used_qty = used_map.get(po.id, 0.0)
        gaps = []
        if delivered_qty > ordered_qty + 1e-9:
            gaps.append('over_delivered')
        elif delivered_qty < ordered_qty - 1e-9:
            gaps.append('awaiting_delivery')
        if used_qty > delivered_qty + 1e-9:
            gaps.append('negative_stock')
        elif delivered_qty > used_qty + 1e-9:
            gaps.append('unused_stock')
        if not gaps:
            gaps = ['settled']
        for gap in gaps:
            gap_counts[gap] = gap_counts.get(gap, 0) + 1

        purchased = _minor(po.total_amount)
        delivered_value = _minor(delivered_qty * rate)
        used_cost = _minor(used_cost_map.get(po.id, 0.0))
        remaining_value = _minor(max(ordered_qty - delivered_qty, 0.0) * rate)
        unused_value = _minor(max(delivered_qty - used_qty, 0.0) * rate)
        totals['purchased_minor'] += purchased
        totals['delivered_value_minor'] += delivered_value
        totals['used_cost_minor'] += used_cost
        totals['remaining_value_minor'] += remaining_value
        totals['unused_value_minor'] += unused_value
        lines.append({
            'po_id': po.id,
            'supplier_id': po.supplier_id,
            'supplier_name': po.supplier.name if po.supplier else '',
            'material_name': po.material.name if po.material else '',
            'project_id': po.project_id,
            'challan_no': po.challan_no,
            'ordered_qty': ordered_qty,
            'delivered_qty': delivered_qty,
            'used_qty': used_qty,
            'purchased_minor': purchased,
            'delivered_value_minor': delivered_value,
            'used_cost_minor': used_cost,
            'remaining_qty': ordered_qty - delivered_qty,
            'remaining_value_minor': remaining_value,
            'unused_value_minor': unused_value,
            'gaps': gaps,
        })
    return lines, totals, gap_counts


def _supplier_summaries(lines):
    """Purchased (in scope) vs billed/paid (full ledger) per supplier."""
    purchased = {}
    names = {}
    for line in lines:
        purchased[line['supplier_id']] = \
            purchased.get(line['supplier_id'], 0) + line['purchased_minor']
        names[line['supplier_id']] = line['supplier_name']
    billed, paid = {}, {}
    for sid, entry_type, total in (
            db.session.query(SupplierLedger.supplier_id,
                             SupplierLedger.entry_type,
                             func.coalesce(func.sum(SupplierLedger.amount), 0.0))
            .filter(SupplierLedger.is_void == False)  # noqa: E712
            .group_by(SupplierLedger.supplier_id,
                      SupplierLedger.entry_type).all()):
        if (entry_type or '').lower() == 'debit':
            billed[sid] = _minor(total)
        elif (entry_type or '').lower() == 'credit':
            paid[sid] = _minor(total)
    out = []
    for sid in sorted(purchased):
        balance = billed.get(sid, 0) - paid.get(sid, 0)
        out.append({
            'supplier_id': sid,
            'supplier_name': names.get(sid, ''),
            'purchased_minor': purchased[sid],
            'billed_minor': billed.get(sid, 0),
            'paid_minor': paid.get(sid, 0),
            'payable_minor': max(balance, 0),
            'advance_minor': max(-balance, 0),
        })
    return out


# ----------------------------------------------------------------------
# Statements
# ----------------------------------------------------------------------
def _supplier_statement(supplier):
    rows = (SupplierLedger.query
            .filter(SupplierLedger.supplier_id == supplier.id,
                    SupplierLedger.is_void == False)  # noqa: E712
            .order_by(SupplierLedger.created_at.asc(),
                      SupplierLedger.id.asc()).all())
    date_from = (request.args.get('from') or '').strip()
    date_to = (request.args.get('to') or '').strip()
    lines = []
    running = 0
    billed = paid = 0
    for row in rows:
        day = row.created_at.date() if row.created_at else None
        if date_from and (day is None or day.isoformat() < date_from):
            continue
        if date_to and (day is None or day.isoformat() > date_to):
            continue
        amount = _minor(row.amount)
        if (row.entry_type or '').lower() == 'debit':
            running += amount
            billed += amount
            direction = 'debit'
        else:
            running -= amount
            paid += amount
            direction = 'credit'
        lines.append({
            'date': day.isoformat() if day else None,
            'direction': direction,
            'amount_minor': amount,
            'running_balance_minor': running,
            'note': row.note,
            'reference_type': row.reference_type,
            'reference_id': row.reference_id,
        })
    return {
        'supplier': {'id': supplier.id, 'name': supplier.name},
        'lines': lines,
        'totals': {'billed_minor': billed, 'paid_minor': paid,
                   'balance_minor': running},
    }


def _project_statement(project):
    pid = int(project.id)
    # Totals from the story fetcher — the report can never drift from
    # the story the operator already trusts.
    _events, summary = project_story_events(pid)
    totals = {f'{key}_minor': _minor(value)
              for key, value in (summary or {}).items()}

    lines = []
    for po in (PurchaseV2.query
               .filter(PurchaseV2.project_id == pid,
                       PurchaseV2.is_void == False)  # noqa: E712
               .order_by(PurchaseV2.date.asc(), PurchaseV2.id.asc()).all()):
        lines.append({
            'date': po.date.isoformat() if po.date else None,
            'kind': 'purchase', 'direction': 'stock',
            'title': (f"PO #{po.id} — {po.material.name if po.material else 'Item'}"
                      f" from {po.supplier.name if po.supplier else ''}").strip(),
            'amount_minor': _minor(po.total_amount),
        })
    for pay in (OwnerPayment.query
                .filter(OwnerPayment.project_id == pid,
                        OwnerPayment.is_void == False)  # noqa: E712
                .order_by(OwnerPayment.date.asc(),
                          OwnerPayment.id.asc()).all()):
        lines.append({
            'date': pay.date.isoformat() if getattr(pay, 'date', None) else None,
            'kind': 'receipt', 'direction': 'in',
            'title': 'Client receipt',
            'amount_minor': _minor(pay.amount),
        })
    for ex in (Expense.query
               .filter(Expense.project_id == pid,
                       Expense.is_void == False)  # noqa: E712
               .order_by(Expense.date.asc(), Expense.id.asc()).all()):
        lines.append({
            'date': ex.date.isoformat() if ex.date else None,
            'kind': 'expense', 'direction': 'out',
            'title': ex.category or 'Expense',
            'amount_minor': _minor(ex.amount),
        })
    for sp in (SubcontractPayment.query
               .filter(SubcontractPayment.project_id == pid,
                       SubcontractPayment.is_void == False)  # noqa: E712
               .order_by(SubcontractPayment.date.asc(),
                         SubcontractPayment.id.asc()).all()):
        lines.append({
            'date': sp.date.isoformat() if sp.date else None,
            'kind': 'subcontract', 'direction': 'out',
            'title': 'Subcontractor payment',
            'amount_minor': _minor(sp.amount),
        })
    lines.sort(key=lambda r: (r['date'] or '', r['kind'], r['title']))
    return {
        'project': {'id': project.id, 'name': project.name},
        'totals': totals,
        'lines': lines,
    }


# ----------------------------------------------------------------------
# Exports (same builders, file shapes)
# ----------------------------------------------------------------------
def _download(rows, fieldnames, filename):
    fmt = (request.args.get('format') or '').strip().lower()
    if fmt == 'xlsx':
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.append(fieldnames)
        for row in rows:
            ws.append([row.get(name) for name in fieldnames])
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        return Response(
            buf.getvalue(),
            mimetype=('application/vnd.openxmlformats-officedocument'
                      '.spreadsheetml.sheet'),
            headers={'Content-Disposition':
                     f'attachment; filename={filename}.xlsx'})
    if fmt == 'csv':
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=fieldnames,
                                extrasaction='ignore')
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
        return Response(
            buf.getvalue(), mimetype='text/csv',
            headers={'Content-Disposition':
                     f'attachment; filename={filename}.csv'})
    return None


def register(app):

    @app.route('/api/v1/reports/reconciliation')
    @_require_read
    def api_v1_reconciliation():
        lines, totals, gap_counts = _reconciliation(_po_query())
        download = _download(
            [{**line, 'gaps': ', '.join(line['gaps'])} for line in lines],
            ['po_id', 'supplier_name', 'material_name', 'challan_no',
             'ordered_qty', 'delivered_qty', 'used_qty',
             'purchased_minor', 'delivered_value_minor', 'used_cost_minor',
             'remaining_value_minor', 'unused_value_minor', 'gaps'],
            'reconciliation')
        if download is not None:
            return download
        page, per_page = parse_pagination(request.args, default_per_page=50,
                                          max_per_page=200)
        sliced, meta = paginate_list(lines, page=page, per_page=per_page)
        return ok({
            'totals': totals,
            'gap_counts': gap_counts,
            'suppliers': _supplier_summaries(lines),
            'lines': sliced,
        }, meta=meta)

    @app.route('/api/v1/reports/statements/supplier/<int:supplier_id>')
    @_require_read
    def api_v1_supplier_statement(supplier_id):
        supplier = db.session.get(Supplier, supplier_id)
        if supplier is None:
            return err('not_found', 'Supplier not found.', 404)
        statement = _supplier_statement(supplier)
        download = _download(
            statement['lines'],
            ['date', 'direction', 'amount_minor',
             'running_balance_minor', 'note', 'reference_type',
             'reference_id'],
            f"supplier-{supplier.id}-statement")
        if download is not None:
            return download
        return ok(statement)

    @app.route('/api/v1/reports/statements/project/<int:project_id>')
    @_require_read
    def api_v1_project_statement(project_id):
        project = db.session.get(Project, project_id)
        if project is None:
            return err('not_found', 'Project not found.', 404)
        statement = _project_statement(project)
        download = _download(
            statement['lines'],
            ['date', 'kind', 'direction', 'title', 'amount_minor'],
            f"project-{project.id}-statement")
        if download is not None:
            return download
        return ok(statement)
