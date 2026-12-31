"""Data Health checks + guarded repairs (Phase 6).

Phase 0 found a handful of genuinely *messed* records hiding among
mostly-clean data. The worst group (G1) is four stock scopes where a
23 Nov 2026 void cleanup voided the deliveries but left the usages
live, so "used" exceeds "delivered" and stock shows a deficit of
−1.00. Nothing here guesses: every negative scope is presented with
both honest options and the exact resulting balance, and a repair
only happens when an administrator presses its button on the Data
Health page (the approval step). Repairs are Void/Restore only —
nothing is ever hard-deleted, and every action is audit-logged by
the route.

Groups (from PHASE0_HEALTH_REPORT.md):
- G1 negative stock scopes  → preview + restore-delivery / void-usage
- G2 stale usage costs      → preview; repair reuses the PR #58 sweep
- over-delivered POs, material mismatches, unlinked usages → checks

Read functions never write. Repair functions mutate one row and
raise ValueError with an operator-readable message when a guard
fails; the caller (route) owns the commit and the audit log.
"""

from sqlalchemy import func

from hdc.extensions import db
from hdc.models.materials import Delivery, PurchaseV2, UsageLogV2
from hdc.utils.dates import _pkt_now_naive

__all__ = [
    'negative_stock_scopes',
    'stale_usage_costs',
    'over_delivered_pos',
    'material_mismatches',
    'unlinked_usage_count',
    'health_summary',
    'restore_voided_delivery',
    'void_live_usage',
    'run_stale_cost_repair',
]

_EPS = 1e-9
_STALE_TOLERANCE = 0.5  # rupees


def _scope_sums(model):
    """{(purchase_id, project_id, stage_id): live quantity sum}."""
    rows = (db.session.query(model.purchase_id, model.project_id,
                             model.stage_id,
                             func.coalesce(func.sum(model.quantity), 0.0))
            .filter(model.is_void == False,  # noqa: E712
                    model.purchase_id.isnot(None))
            .group_by(model.purchase_id, model.project_id, model.stage_id)
            .all())
    return {(pid, proj, stg): float(total or 0.0)
            for pid, proj, stg, total in rows}


def negative_stock_scopes():
    """Scopes (PO + project + stage) where live used > live delivered.

    Each scope carries its live usages and voided deliveries plus the
    two repair *plans* with preview balances, so the operator (and
    the approval button) always sees the consequence before acting:

    - ``restore_plan``: oldest voided deliveries (qty > 0) restored
      until the deficit is covered — unless that would deliver more
      than the PO ordered, in which case ``restore_ok`` is False.
    - ``void_plan``: newest live usages voided until the deficit is
      covered.
    """
    delivered_map = _scope_sums(Delivery)
    used_map = _scope_sums(UsageLogV2)
    scopes = []
    for key in sorted(used_map, key=lambda k: (k[0], k[1] or 0, k[2] or 0)):
        used = used_map[key]
        delivered = delivered_map.get(key, 0.0)
        deficit = used - delivered
        if deficit <= _EPS:
            continue
        purchase_id, project_id, stage_id = key
        po = PurchaseV2.query.get(purchase_id)
        if po is None:
            continue
        material = po.material
        rate = float(po.unit_price or 0.0)

        live_usages = (UsageLogV2.query
                       .filter(UsageLogV2.purchase_id == purchase_id,
                               UsageLogV2.project_id == project_id,
                               UsageLogV2.stage_id.is_(stage_id) if stage_id is None
                               else UsageLogV2.stage_id == stage_id,
                               UsageLogV2.is_void == False)  # noqa: E712
                       .order_by(UsageLogV2.date.asc(), UsageLogV2.id.asc())
                       .all())
        voided_deliveries = (Delivery.query
                             .filter(Delivery.purchase_id == purchase_id,
                                     Delivery.project_id == project_id,
                                     Delivery.stage_id.is_(stage_id) if stage_id is None
                                     else Delivery.stage_id == stage_id,
                                     Delivery.is_void == True)  # noqa: E712
                             .order_by(Delivery.date.asc(), Delivery.id.asc())
                             .all())

        # Restore plan: oldest positive voided deliveries first.
        restore_plan, restore_qty = [], 0.0
        for d in voided_deliveries:
            if restore_qty >= deficit - _EPS:
                break
            if float(d.quantity or 0.0) > 0:
                restore_plan.append(d)
                restore_qty += float(d.quantity or 0.0)
        po_delivered_total = float(
            db.session.query(func.coalesce(func.sum(Delivery.quantity), 0.0))
            .filter(Delivery.purchase_id == purchase_id,
                    Delivery.is_void == False).scalar() or 0.0)  # noqa: E712
        restore_ok = bool(restore_plan) and (
            po_delivered_total + restore_qty
            <= float(po.quantity or 0.0) + _EPS)
        restore_ids = {d.id for d in restore_plan}

        # Void plan: newest live usages first.
        void_plan, void_qty = [], 0.0
        for u in sorted(live_usages,
                        key=lambda r: (str(r.date or ''), r.id), reverse=True):
            if void_qty >= deficit - _EPS:
                break
            void_plan.append(u)
            void_qty += float(u.quantity or 0.0)
        void_ids = {u.id for u in void_plan}

        scopes.append({
            'purchase_id': purchase_id,
            'po_label': f'PO #{purchase_id}',
            'material_name': material.name if material else '—',
            'unit': material.unit if material else '',
            'supplier_name': po.supplier.name if po.supplier else '—',
            'project_name': po.project.name if po.project else '—',
            'stage_name': po.stage.name if po.stage else '—',
            'delivered': delivered,
            'used': used,
            'deficit': deficit,
            'deficit_rs': deficit * rate,
            'live_usages': [
                {'id': u.id, 'date': u.date, 'quantity': float(u.quantity or 0.0),
                 'cost': float(u.cost or 0.0), 'in_void_plan': u.id in void_ids}
                for u in live_usages],
            'voided_deliveries': [
                {'id': d.id, 'date': d.date, 'quantity': float(d.quantity or 0.0),
                 'void_reason': d.void_reason or '',
                 'in_restore_plan': d.id in restore_ids}
                for d in voided_deliveries],
            'restore_plan': {
                'delivery_ids': [d.id for d in restore_plan],
                'qty': restore_qty,
                'delivered_after': delivered + restore_qty,
                'balance_after': delivered + restore_qty - used,
                'ok': restore_ok,
                'reason': ('' if restore_ok else
                           'Restoring would deliver more than this PO ordered.'
                           if restore_plan else
                           'No voided deliveries to restore.'),
            },
            'void_plan': {
                'usage_ids': [u.id for u in void_plan],
                'qty': void_qty,
                'used_after': used - void_qty,
                'balance_after': delivered - (used - void_qty),
                'cost_removed': sum(float(u.cost or 0.0) for u in void_plan),
            },
        })
    return scopes


def stale_usage_costs():
    """Live PO-linked usages whose stored cost ≠ qty × current PO rate."""
    rows = (UsageLogV2.query
            .filter(UsageLogV2.purchase_id.isnot(None),
                    UsageLogV2.is_void == False)  # noqa: E712
            .all())
    stale = []
    po_cache = {}
    for u in rows:
        if u.purchase_id not in po_cache:
            po_cache[u.purchase_id] = PurchaseV2.query.get(u.purchase_id)
        po = po_cache[u.purchase_id]
        if po is None or po.is_void:
            continue
        expected = float(u.quantity or 0.0) * float(po.unit_price or 0.0)
        diff = expected - float(u.cost or 0.0)
        if abs(diff) > _STALE_TOLERANCE:
            stale.append({'id': u.id, 'quantity': float(u.quantity or 0.0),
                          'stored': float(u.cost or 0.0),
                          'expected': expected, 'diff': diff})
    return stale


def over_delivered_pos():
    """Live POs delivered beyond their ordered quantity."""
    rows = (db.session.query(Delivery.purchase_id,
                             func.coalesce(func.sum(Delivery.quantity), 0.0))
            .filter(Delivery.is_void == False,  # noqa: E712
                    Delivery.purchase_id.isnot(None))
            .group_by(Delivery.purchase_id).all())
    out = []
    for pid, total in rows:
        po = PurchaseV2.query.get(pid)
        if po is None or po.is_void:
            continue
        ordered = float(po.quantity or 0.0)
        delivered = float(total or 0.0)
        if delivered > ordered + _EPS:
            out.append({'purchase_id': pid, 'ordered': ordered,
                        'delivered': delivered,
                        'excess': delivered - ordered})
    return sorted(out, key=lambda r: r['purchase_id'])


def material_mismatches():
    """Deliveries/usages whose material differs from their PO's."""
    def _count(model):
        return (db.session.query(func.count(model.id))
                .join(PurchaseV2, model.purchase_id == PurchaseV2.id)
                .filter(model.is_void == False,  # noqa: E712
                        model.purchase_id.isnot(None),
                        model.material_id != PurchaseV2.material_id)
                .scalar() or 0)
    return {'deliveries': int(_count(Delivery)),
            'usages': int(_count(UsageLogV2))}


def unlinked_usage_count():
    """Live usages with no PO link (their cost can never follow a price)."""
    return int(UsageLogV2.query
               .filter(UsageLogV2.purchase_id.is_(None),
                       UsageLogV2.is_void == False)  # noqa: E712
               .count())


def health_summary(scopes=None):
    if scopes is None:
        scopes = negative_stock_scopes()
    stale = stale_usage_costs()
    return {
        'negative_count': len(scopes),
        'stale_count': len(stale),
        'stale_delta': sum(s['diff'] for s in stale),
        'over_delivered': over_delivered_pos(),
        'mismatches': material_mismatches(),
        'unlinked_usages': unlinked_usage_count(),
    }


def restore_voided_delivery(delivery_id):
    """Un-void one delivery (the G1 'restore' repair). Caller commits."""
    row = Delivery.query.get(delivery_id)
    if row is None:
        raise ValueError('Delivery not found.')
    if not row.is_void:
        raise ValueError('Delivery is not voided — nothing to restore.')
    po = PurchaseV2.query.get(row.purchase_id)
    if po is None or po.is_void:
        raise ValueError('Its purchase order is missing or voided.')
    live_total = float(
        db.session.query(func.coalesce(func.sum(Delivery.quantity), 0.0))
        .filter(Delivery.purchase_id == po.id,
                Delivery.is_void == False).scalar() or 0.0)  # noqa: E712
    if live_total + float(row.quantity or 0.0) > float(po.quantity or 0.0) + _EPS:
        raise ValueError(
            'Restoring this delivery would deliver more than the PO '
            'ordered, so it was not restored.')
    row.is_void = False
    row.void_reason = None
    row.voided_at = None
    return row


def void_live_usage(usage_id, reason=None):
    """Void one live usage (the G1 'void' repair). Caller commits."""
    row = UsageLogV2.query.get(usage_id)
    if row is None:
        raise ValueError('Usage record not found.')
    if row.is_void:
        raise ValueError('Usage record is already voided.')
    row.is_void = True
    row.void_reason = (reason or '').strip() or \
        'Voided from Data Health: used more than delivered in its scope'
    row.voided_at = _pkt_now_naive()
    return row


def run_stale_cost_repair():
    """On-demand run of the PR #58 startup sweep. Caller commits.

    Returns (updated_rows, total_cost_delta).
    """
    from hdc.services.purchase import repair_stale_usage_costs
    return repair_stale_usage_costs()
