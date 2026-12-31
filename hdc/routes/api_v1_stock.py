"""Fresh Start /api/v1 Stock chain (Phase 3): PO -> Delivery -> Usage.

The chain is pre-filled by construction: a delivery or usage is
created against a purchase order and *inherits* supplier, material
and scope from it — the operator confirms quantity/challan/date
instead of re-typing (and mis-typing) the same facts three times.

Guardrails that replace after-the-fact repair (PRD G1/W6):
- over-delivery is refused (409) unless an accountant/admin gives
  an explicit override reason, which is stored on the record and
  audit-logged;
- a usage that would take its scope negative is refused the same
  way — negative stock becomes impossible without a deliberate,
  logged override;
- void/restore are symmetric everywhere (PO, delivery, usage).

Money crosses this API in integer minor units (paise); the legacy
float columns are converted at the boundary. Supplier-ledger
billing stays exactly consistent by reusing the existing
``_sync_purchase_v2_ledger`` (PO create/void/restore).
"""

from datetime import datetime

from flask import request
from flask_login import current_user
from sqlalchemy import func, or_

from hdc.extensions import db
from hdc.models.materials import (
    Delivery, MaterialV2, PurchaseV2, Supplier, SupplierLedger, UsageLogV2,
)
from hdc.models.projects import Project, Stage
from hdc.services.api_common import (
    _require_read, _require_write, err, ok, preset_for, preset_level,
)
from hdc.services.audit import log_action
from hdc.services.data_health import restore_voided_delivery, void_live_usage
from hdc.services.listing import (
    contains, paginate_list, paginate_query, parse_pagination,
)
from hdc.services.purchase import (
    _purchase_v2_available_in_scope_qty, _sync_purchase_v2_ledger,
)
from hdc.services.story import (
    event_to_plain, fmt_rs, is_newest_first, make_event, prepare_events,
)
from hdc.utils.dates import _pkt_now_naive, _pkt_today

_EPS = 1e-9


def _minor(value):
    return int(round(float(value or 0.0) * 100))


def _audit(action, detail, entity_type, entity_id):
    log_action(current_user, action,
               f'{current_user.username.title()} {detail}',
               entity_type, entity_id)


def _parse_date(value):
    """ISO date or None (-> validation error at call sites)."""
    text = (value or '').strip()
    if not text:
        return None
    try:
        return datetime.strptime(text, '%Y-%m-%d').date()
    except ValueError:
        return 'invalid'


def _parse_positive_number(value, field):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None, f'{field} must be a number.'
    if number <= 0:
        return None, f'{field} must be greater than zero.'
    return number, None


def _override_gate(payload):
    """Stock-limit override protocol.

    Returns (allowed, error_response, reason). Only meaningful when
    the caller already detected a breach: no reason -> caller must
    refuse with its 409; a reason -> accountant/admin preset required.
    """
    reason = (payload.get('override_reason') or '').strip()
    if not reason:
        return False, None, ''
    if preset_level(preset_for()) < 3:  # accountant+
        return False, err('override_forbidden',
                          'Overriding a stock limit needs an accountant '
                          'or admin role.', 403), reason
    return True, None, reason


def _scope_sums(purchase_id, project_id, stage_id):
    """(delivered, used) live quantities for one PO scope."""

    def _sum(model):
        q = (db.session.query(func.coalesce(func.sum(model.quantity), 0.0))
             .filter(model.purchase_id == purchase_id,
                     model.project_id == project_id,
                     model.is_void == False))  # noqa: E712
        q = q.filter(model.stage_id.is_(None) if stage_id is None
                     else model.stage_id == stage_id)
        return float(q.scalar() or 0.0)

    return _sum(Delivery), _sum(UsageLogV2)


def _po_projections(po):
    delivered = float(
        db.session.query(func.coalesce(func.sum(Delivery.quantity), 0.0))
        .filter(Delivery.purchase_id == po.id,
                Delivery.is_void == False).scalar() or 0.0)  # noqa: E712
    used = float(
        db.session.query(func.coalesce(func.sum(UsageLogV2.quantity), 0.0))
        .filter(UsageLogV2.purchase_id == po.id,
                UsageLogV2.is_void == False).scalar() or 0.0)  # noqa: E712
    return delivered, used


def _po_dict(po, delivered=None, used=None):
    if delivered is None or used is None:
        delivered, used = _po_projections(po)
    mat, sup = po.material, po.supplier
    return {
        'id': po.id,
        'supplier': {'id': sup.id, 'name': sup.name} if sup else None,
        'material': ({'id': mat.id, 'name': mat.name, 'unit': mat.unit}
                     if mat else None),
        'project': ({'id': po.project.id, 'name': po.project.name}
                    if po.project else None),
        'stage': ({'id': po.stage.id, 'name': po.stage.name}
                  if po.stage else None),
        'quantity': float(po.quantity or 0.0),
        'unit_price': float(po.unit_price or 0.0),
        'unit_price_minor': _minor(po.unit_price),
        'total_amount': float(po.total_amount or 0.0),
        'total_minor': _minor(po.total_amount),
        'challan_no': po.challan_no,
        'date': po.date.isoformat() if po.date else None,
        'notes': po.notes,
        'payment_status': po.payment_status,
        'is_void': bool(po.is_void),
        'delivered_qty': delivered,
        'used_qty': used,
        'balance_qty': delivered - used,
        'remaining_to_deliver': float(po.quantity or 0.0) - delivered,
    }


def _movement_dict(row, kind):
    base = {
        'id': row.id,
        'purchase_id': row.purchase_id,
        'quantity': float(row.quantity or 0.0),
        'date': row.date.isoformat() if row.date else None,
        'notes': row.notes,
        'is_void': bool(row.is_void),
        'void_reason': row.void_reason,
    }
    if kind == 'usage':
        base['cost_minor'] = _minor(row.cost)
    if kind == 'delivery':
        base['delivery_person'] = row.delivery_person
    return base


def register(app):

    # ------------------------------------------------------------------
    # Purchase orders
    # ------------------------------------------------------------------
    @app.route('/api/v1/purchase-orders')
    @_require_read
    def api_v1_purchase_orders():
        query = PurchaseV2.query
        status = (request.args.get('status') or 'live').strip().lower()
        if status == 'live':
            query = query.filter(PurchaseV2.is_void == False)  # noqa: E712
        elif status == 'void':
            query = query.filter(PurchaseV2.is_void == True)  # noqa: E712
        for param, column in (('supplier_id', PurchaseV2.supplier_id),
                              ('material_id', PurchaseV2.material_id),
                              ('project_id', PurchaseV2.project_id),
                              ('stage_id', PurchaseV2.stage_id)):
            value = request.args.get(param, type=int)
            if value:
                query = query.filter(column == value)
        q = (request.args.get('q') or '').strip()
        if q:
            from sqlalchemy import or_
            query = query.join(Supplier, PurchaseV2.supplier_id == Supplier.id) \
                         .join(MaterialV2, PurchaseV2.material_id == MaterialV2.id) \
                         .filter(or_(contains(MaterialV2.name, q),
                                     contains(Supplier.name, q),
                                     contains(PurchaseV2.challan_no, q)))
        query = query.order_by(PurchaseV2.date.desc(), PurchaseV2.id.desc())
        page, per_page = parse_pagination(request.args, default_per_page=25,
                                          max_per_page=100)
        items, meta = paginate_query(query, page=page, per_page=per_page)
        ids = [po.id for po in items]
        delivered_map, used_map = {}, {}
        if ids:
            delivered_map = {pid: float(total or 0.0) for pid, total in
                             db.session.query(Delivery.purchase_id,
                                              func.coalesce(func.sum(Delivery.quantity), 0.0))
                             .filter(Delivery.purchase_id.in_(ids),
                                     Delivery.is_void == False)  # noqa: E712
                             .group_by(Delivery.purchase_id).all()}
            used_map = {pid: float(total or 0.0) for pid, total in
                        db.session.query(UsageLogV2.purchase_id,
                                         func.coalesce(func.sum(UsageLogV2.quantity), 0.0))
                        .filter(UsageLogV2.purchase_id.in_(ids),
                                UsageLogV2.is_void == False)  # noqa: E712
                        .group_by(UsageLogV2.purchase_id).all()}
        return ok([_po_dict(po, delivered_map.get(po.id, 0.0),
                            used_map.get(po.id, 0.0)) for po in items],
                  meta=meta)

    @app.route('/api/v1/purchase-orders', methods=['POST'])
    @_require_write
    def api_v1_create_purchase_order():
        payload = request.get_json(silent=True) or {}

        def _int_field(name):
            try:
                return int(payload.get(name))
            except (TypeError, ValueError):
                return None

        supplier_id = _int_field('supplier_id')
        material_id = _int_field('material_id')
        project_id = _int_field('project_id')
        stage_id = _int_field('stage_id')
        for label, value in (('supplier_id', supplier_id),
                             ('material_id', material_id),
                             ('project_id', project_id),
                             ('stage_id', stage_id)):
            if not value:
                return err('validation', f'{label} is required.', 400)
        supplier = Supplier.query.get(supplier_id)
        if supplier is None or supplier.is_void:
            return err('validation', 'Supplier not found.', 400)
        material = MaterialV2.query.get(material_id)
        if material is None or material.is_void:
            return err('validation', 'Material not found.', 400)
        project = Project.query.get(project_id)
        if project is None:
            return err('validation', 'Project not found.', 400)
        stage = Stage.query.get(stage_id)
        if stage is None:
            return err('validation', 'Stage not found.', 400)
        if stage.project_id != project_id:
            return err('validation',
                       'Stage does not belong to this project.', 400)

        quantity, error = _parse_positive_number(payload.get('quantity'),
                                                 'quantity')
        if error:
            return err('validation', error, 400)
        if payload.get('unit_price_minor') is not None:
            try:
                price_minor = int(payload['unit_price_minor'])
            except (TypeError, ValueError):
                return err('validation', 'unit_price_minor must be an integer.', 400)
            if price_minor < 0:
                return err('validation', 'unit_price_minor cannot be negative.', 400)
            unit_price = price_minor / 100.0
        else:
            try:
                unit_price = float(payload.get('unit_price'))
            except (TypeError, ValueError):
                return err('validation', 'unit_price must be a number.', 400)
            if unit_price < 0:
                return err('validation', 'unit_price cannot be negative.', 400)

        day = _parse_date(payload.get('date')) if payload.get('date') else _pkt_today()
        if day == 'invalid':
            return err('validation', 'date must be YYYY-MM-DD.', 400)

        payment_status = (payload.get('payment_status') or 'unpaid').strip().lower()
        if payment_status not in ('paid', 'unpaid'):
            payment_status = 'unpaid'

        po = PurchaseV2(
            supplier_id=supplier_id, material_id=material_id,
            project_id=project_id, stage_id=stage_id,
            category_id=material.category_id,
            quantity=quantity, unit_price=unit_price,
            total_amount=round(quantity * unit_price, 2),
            payment_status=payment_status, date=day,
            challan_no=(str(payload.get('challan_no') or '').strip() or None),
            notes=(str(payload.get('notes') or '').strip() or None),
        )
        db.session.add(po)
        db.session.flush()
        _sync_purchase_v2_ledger(po)  # supplier debit, exactly as legacy
        _audit('create', f'created purchase #{po.id} ({quantity} '
                         f'{material.unit} {material.name}) via /api/v1',
               'purchase_v2', po.id)
        db.session.commit()
        return ok(_po_dict(po), status=201)

    @app.route('/api/v1/purchase-orders/<int:purchase_id>')
    @_require_read
    def api_v1_purchase_order_detail(purchase_id):
        po = PurchaseV2.query.get(purchase_id)
        if po is None:
            return err('not_found', 'Purchase order not found.', 404)
        data = _po_dict(po)
        data['deliveries'] = [
            _movement_dict(d, 'delivery') for d in
            Delivery.query.filter_by(purchase_id=po.id)
            .order_by(Delivery.date.asc(), Delivery.id.asc()).all()]
        data['usages'] = [
            _movement_dict(u, 'usage') for u in
            UsageLogV2.query.filter_by(purchase_id=po.id)
            .order_by(UsageLogV2.date.asc(), UsageLogV2.id.asc()).all()]
        return ok(data)

    @app.route('/api/v1/purchase-orders/<int:purchase_id>/void', methods=['POST'])
    @_require_write
    def api_v1_void_purchase_order(purchase_id):
        po = PurchaseV2.query.get(purchase_id)
        if po is None:
            return err('not_found', 'Purchase order not found.', 404)
        if po.is_void:
            return err('conflict', 'Purchase order is already voided.', 409)
        payload = request.get_json(silent=True) or {}
        po.is_void = True
        po.void_reason = (payload.get('void_reason') or '').strip() \
            or 'Voided via /api/v1'
        po.voided_at = _pkt_now_naive()
        _sync_purchase_v2_ledger(po)  # voids the unpaid debit, as legacy
        _audit('void', f'voided purchase #{po.id}', 'purchase_v2', po.id)
        db.session.commit()
        return ok(_po_dict(po))

    @app.route('/api/v1/purchase-orders/<int:purchase_id>/restore', methods=['POST'])
    @_require_write
    def api_v1_restore_purchase_order(purchase_id):
        po = PurchaseV2.query.get(purchase_id)
        if po is None:
            return err('not_found', 'Purchase order not found.', 404)
        if not po.is_void:
            return err('conflict', 'Purchase order is not voided.', 409)
        po.is_void = False
        po.void_reason = None
        po.voided_at = None
        _sync_purchase_v2_ledger(po)
        _audit('restore', f'restored purchase #{po.id}', 'purchase_v2', po.id)
        db.session.commit()
        return ok(_po_dict(po))

    # ------------------------------------------------------------------
    # Chain (story-shaped, enveloped)
    # ------------------------------------------------------------------
    @app.route('/api/v1/purchase-orders/<int:purchase_id>/chain')
    @_require_read
    def api_v1_purchase_order_chain(purchase_id):
        po = PurchaseV2.query.get(purchase_id)
        if po is None:
            return err('not_found', 'Purchase order not found.', 404)
        mat = po.material
        mat_name = mat.name if mat else 'Item'
        mat_unit = (mat.unit or '') if mat else ''

        def _qty(v):
            return f'{float(v or 0.0):,.2f}'

        scope_bits = []
        if po.project:
            scope_bits.append(po.project.name)
        if po.stage:
            scope_bits.append(po.stage.name)
        scope_text = ' · '.join(scope_bits) or \
            'Not bound to a project yet (older purchase)'
        detail = f"{po.supplier.name if po.supplier else ''} · {scope_text}"
        detail += f' · Rate {fmt_rs(po.unit_price)} · Total {fmt_rs(po.total_amount)}'
        if po.challan_no:
            detail += f' · Challan {po.challan_no}'
        if po.notes:
            detail += f' · {po.notes}'

        events = []
        if po.is_void:
            events.append(make_event(
                po.date or po.created_at, 'purchase', 'bg-secondary',
                'fa-ban',
                f'Voided order — {_qty(po.quantity)} {mat_unit} {mat_name}'.strip(),
                detail, ref=po.id))
        else:
            events.append(make_event(
                po.date or po.created_at, 'purchase', 'bg-dark',
                'fa-cart-shopping',
                f"Ordered {_qty(po.quantity)} {mat_unit} {mat_name} "
                f"from {po.supplier.name if po.supplier else ''}".strip(),
                detail, ref=po.id))

        delivered_qty = delivered_value = 0.0
        for d in Delivery.query.filter_by(purchase_id=po.id) \
                .order_by(Delivery.date.asc(), Delivery.id.asc()).all():
            ddetail = ''
            if d.project:
                ddetail += d.project.name
            if d.stage:
                ddetail += (' · ' if ddetail else '') + d.stage.name
            if d.notes:
                ddetail += f' · {d.notes}'
            if d.is_void:
                ddetail += f" · Voided{d.void_reason or ''}"
                events.append(make_event(
                    d.date or d.created_at, 'delivery', 'bg-secondary',
                    'fa-ban',
                    f'Voided delivery — {_qty(d.quantity)} {mat_unit} {mat_name}'.strip(),
                    ddetail, ref=d.id))
            else:
                delivered_qty += float(d.quantity or 0.0)
                delivered_value += float(d.quantity or 0.0) * float(po.unit_price or 0.0)
                events.append(make_event(
                    d.date or d.created_at, 'delivery', 'bg-primary',
                    'fa-truck-fast',
                    f'Received {_qty(d.quantity)} {mat_unit} {mat_name} at site',
                    ddetail, ref=d.id))

        used_qty = used_cost = 0.0
        for u in UsageLogV2.query.filter_by(purchase_id=po.id) \
                .order_by(UsageLogV2.date.asc(), UsageLogV2.id.asc()).all():
            udetail = ''
            if u.project:
                udetail += u.project.name
            if u.stage:
                udetail += (' · ' if udetail else '') + u.stage.name
            udetail += f' · Cost {fmt_rs(u.cost)}'
            if u.notes:
                udetail += f' · {u.notes}'
            if u.is_void:
                udetail += f" · Voided{u.void_reason or ''}"
                events.append(make_event(
                    u.date or u.created_at, 'usage', 'bg-secondary', 'fa-ban',
                    f'Voided usage — Used {_qty(u.quantity)} {mat_unit} {mat_name}'.strip(),
                    udetail, ref=u.id))
            else:
                used_qty += float(u.quantity or 0.0)
                used_cost += float(u.cost or 0.0)
                events.append(make_event(
                    u.date or u.created_at, 'usage', 'bg-danger',
                    'fa-layer-group',
                    f'Used {_qty(u.quantity)} {mat_unit} {mat_name}',
                    udetail, ref=u.id))

        for row in SupplierLedger.query.filter(
                SupplierLedger.reference_id == po.id,
                SupplierLedger.entry_type == 'debit') \
                .order_by(SupplierLedger.created_at.asc(),
                          SupplierLedger.id.asc()).all():
            bdetail = (row.reference_type or 'Purchase').title()
            if row.note:
                bdetail += f' · {row.note}'
            if row.is_void:
                bdetail += ' · Voided'
            events.append(make_event(
                row.created_at, 'billed',
                'bg-secondary' if row.is_void else 'bg-dark',
                'fa-ban' if row.is_void else 'fa-file-invoice',
                f"{'Voided billing' if row.is_void else 'Billed'} "
                f'{fmt_rs(row.amount)} in supplier ledger',
                bdetail, ref=row.id))

        newest_first = is_newest_first(request.args.get('order'))
        ordered, _grouped = prepare_events(events, newest_first=newest_first)
        page, per_page = parse_pagination(request.args, default_per_page=100,
                                          max_per_page=500)
        sliced, meta = paginate_list(ordered, page=page, per_page=per_page)
        return ok({
            'entity': {'type': 'purchase_order', 'id': po.id,
                       'name': f'PO #{po.id} — {mat_name}'},
            'newest_first': newest_first,
            'totals': {
                'ordered_minor': _minor(po.total_amount),
                'delivered_qty': delivered_qty,
                'delivered_value_minor': _minor(delivered_value),
                'used_qty': used_qty,
                'used_cost_minor': _minor(used_cost),
                'balance_qty': delivered_qty - used_qty,
            },
            'events': [event_to_plain(e) for e in sliced],
        }, meta=meta)

    # ------------------------------------------------------------------
    # Deliveries + usages (chained from the PO)
    # ------------------------------------------------------------------
    def _load_po(purchase_id):
        po = PurchaseV2.query.get(purchase_id)
        if po is None:
            return None, err('not_found', 'Purchase order not found.', 404)
        if po.is_void:
            return None, err('conflict',
                             'Purchase order is voided; record movements '
                             'against a live order.', 409)
        return po, None

    def _resolve_scope(po, payload):
        """(project_id, stage_id, error_response). PO scope by default;
        body may override for legacy unbound POs (validated)."""
        project_id = payload.get('project_id') or po.project_id
        stage_id = payload.get('stage_id') or po.stage_id
        try:
            project_id = int(project_id) if project_id else None
            stage_id = int(stage_id) if stage_id else None
        except (TypeError, ValueError):
            return None, None, err('validation',
                                   'project_id/stage_id must be numbers.', 400)
        if project_id is None or stage_id is None:
            return None, None, err(
                'validation',
                'This purchase has no project/stage bound; send '
                'project_id and stage_id.', 400)
        if Project.query.get(project_id) is None:
            return None, None, err('validation', 'Project not found.', 400)
        stage = Stage.query.get(stage_id)
        if stage is None or stage.project_id != project_id:
            return None, None, err(
                'validation', 'Stage does not belong to this project.', 400)
        return project_id, stage_id, None

    @app.route('/api/v1/purchase-orders/<int:purchase_id>/deliveries',
               methods=['POST'])
    @_require_write
    def api_v1_create_delivery(purchase_id):
        po, failure = _load_po(purchase_id)
        if failure:
            return failure
        payload = request.get_json(silent=True) or {}
        quantity, error = _parse_positive_number(payload.get('quantity'),
                                                 'quantity')
        if error:
            return err('validation', error, 400)
        project_id, stage_id, failure = _resolve_scope(po, payload)
        if failure:
            return failure
        day = _parse_date(payload.get('date')) if payload.get('date') else _pkt_today()
        if day == 'invalid':
            return err('validation', 'date must be YYYY-MM-DD.', 400)

        delivered_total, _used = _po_projections(po)
        override_note = ''
        if delivered_total + quantity > float(po.quantity or 0.0) + _EPS:
            allowed, failure, reason = _override_gate(payload)
            if failure:
                return failure
            if not allowed:
                remaining = float(po.quantity or 0.0) - delivered_total
                return err('over_delivery',
                           f'Only {remaining:,.2f} of {po.quantity:,.2f} '
                           'still to deliver on this order. Send an '
                           'override_reason (accountant/admin) to deliver '
                           'beyond the ordered quantity.', 409)
            override_note = f'Override beyond ordered quantity: {reason}'

        notes_bits = []
        challan = (str(payload.get('challan_no') or '').strip())
        if challan:
            notes_bits.append(f'Challan {challan}')
        if (payload.get('notes') or '').strip():
            notes_bits.append(payload['notes'].strip())
        if override_note:
            notes_bits.append(override_note)

        row = Delivery(
            purchase_id=po.id, material_id=po.material_id,
            project_id=project_id, stage_id=stage_id,
            quantity=quantity, date=day,
            notes=' · '.join(notes_bits) or None,
            delivery_person=(str(payload.get('delivery_person') or '')
                             .strip() or None))
        db.session.add(row)
        db.session.flush()
        _audit('create', f'recorded delivery #{row.id} ({quantity}) '
                         f'against purchase #{po.id}'
                         + (f' OVERRIDE: {override_note}' if override_note else ''),
               'delivery', row.id)
        db.session.commit()
        return ok(_movement_dict(row, 'delivery'), status=201)

    @app.route('/api/v1/purchase-orders/<int:purchase_id>/usages',
               methods=['POST'])
    @_require_write
    def api_v1_create_usage(purchase_id):
        po, failure = _load_po(purchase_id)
        if failure:
            return failure
        payload = request.get_json(silent=True) or {}
        quantity, error = _parse_positive_number(payload.get('quantity'),
                                                 'quantity')
        if error:
            return err('validation', error, 400)
        project_id, stage_id, failure = _resolve_scope(po, payload)
        if failure:
            return failure
        day = _parse_date(payload.get('date')) if payload.get('date') else _pkt_today()
        if day == 'invalid':
            return err('validation', 'date must be YYYY-MM-DD.', 400)

        available = _purchase_v2_available_in_scope_qty(
            po.id, project_id, stage_id)
        override_note = ''
        if quantity > available + _EPS:
            allowed, failure, reason = _override_gate(payload)
            if failure:
                return failure
            if not allowed:
                return err('negative_stock',
                           f'Only {available:,.2f} available in this '
                           'stock scope; using more would take stock '
                           'negative. Send an override_reason '
                           '(accountant/admin) to proceed anyway.', 409)
            override_note = f'Override beyond delivered stock: {reason}'

        notes_bits = []
        if (payload.get('notes') or '').strip():
            notes_bits.append(payload['notes'].strip())
        if override_note:
            notes_bits.append(override_note)

        row = UsageLogV2(
            purchase_id=po.id, material_id=po.material_id,
            project_id=project_id, stage_id=stage_id,
            quantity=quantity,
            cost=round(quantity * float(po.unit_price or 0.0), 2),
            date=day, notes=' · '.join(notes_bits) or None)
        db.session.add(row)
        db.session.flush()
        _audit('create', f'recorded usage #{row.id} ({quantity}) against '
                         f'purchase #{po.id}'
                         + (f' OVERRIDE: {override_note}' if override_note else ''),
               'usage', row.id)
        db.session.commit()
        return ok(_movement_dict(row, 'usage'), status=201)

    # ------------------------------------------------------------------
    # Movement void/restore (symmetric)
    # ------------------------------------------------------------------
    @app.route('/api/v1/deliveries/<int:delivery_id>/void', methods=['POST'])
    @_require_write
    def api_v1_void_delivery(delivery_id):
        row = Delivery.query.get(delivery_id)
        if row is None:
            return err('not_found', 'Delivery not found.', 404)
        if row.is_void:
            return err('conflict', 'Delivery is already voided.', 409)
        payload = request.get_json(silent=True) or {}
        delivered, used = _scope_sums(row.purchase_id, row.project_id,
                                      row.stage_id)
        if delivered - float(row.quantity or 0.0) - used < -_EPS:
            allowed, failure, reason = _override_gate(payload)
            if failure:
                return failure
            if not allowed:
                return err('negative_stock',
                           'Voiding this delivery would take the stock '
                           'scope negative. Void the usage first, or send '
                           'an override_reason (accountant/admin).', 409)
        row.is_void = True
        row.void_reason = (payload.get('void_reason') or '').strip() \
            or 'Voided via /api/v1'
        row.voided_at = _pkt_now_naive()
        _audit('void', f'voided delivery #{row.id}', 'delivery', row.id)
        db.session.commit()
        return ok(_movement_dict(row, 'delivery'))

    @app.route('/api/v1/deliveries/<int:delivery_id>/restore', methods=['POST'])
    @_require_write
    def api_v1_restore_delivery(delivery_id):
        row = Delivery.query.get(delivery_id)
        if row is None:
            return err('not_found', 'Delivery not found.', 404)
        try:
            restore_voided_delivery(delivery_id)
        except ValueError as exc:
            return err('conflict', str(exc), 409)
        _audit('restore', f'restored delivery #{row.id}', 'delivery', row.id)
        db.session.commit()
        return ok(_movement_dict(row, 'delivery'))

    @app.route('/api/v1/usages/<int:usage_id>/void', methods=['POST'])
    @_require_write
    def api_v1_void_usage(usage_id):
        row = UsageLogV2.query.get(usage_id)
        if row is None:
            return err('not_found', 'Usage not found.', 404)
        payload = request.get_json(silent=True) or {}
        try:
            void_live_usage(
                usage_id,
                reason=(payload.get('void_reason') or '').strip() or None)
        except ValueError as exc:
            return err('conflict', str(exc), 409)
        _audit('void', f'voided usage #{row.id}', 'usage', row.id)
        db.session.commit()
        return ok(_movement_dict(row, 'usage'))

    @app.route('/api/v1/usages/<int:usage_id>/restore', methods=['POST'])
    @_require_write
    def api_v1_restore_usage(usage_id):
        row = UsageLogV2.query.get(usage_id)
        if row is None:
            return err('not_found', 'Usage not found.', 404)
        if not row.is_void:
            return err('conflict', 'Usage is not voided.', 409)
        payload = request.get_json(silent=True) or {}
        delivered, used = _scope_sums(row.purchase_id, row.project_id,
                                      row.stage_id)
        if used + float(row.quantity or 0.0) - delivered > _EPS:
            allowed, failure, _reason = _override_gate(payload)
            if failure:
                return failure
            if not allowed:
                return err('negative_stock',
                           'Restoring this usage would take the stock '
                           'scope negative. Send an override_reason '
                           '(accountant/admin) to proceed anyway.', 409)
        row.is_void = False
        row.void_reason = None
        row.voided_at = None
        _audit('restore', f'restored usage #{row.id}', 'usage', row.id)
        db.session.commit()
        return ok(_movement_dict(row, 'usage'))

    # ------------------------------------------------------------------
    # Entries search — multi-filter across purchases/deliveries/usages
    # ------------------------------------------------------------------
    @app.route('/api/v1/entries')
    @_require_read
    def api_v1_entries():
        """Cross-filtered entry search (the owner's "Entries" section).

        Every filter ANDs with the others: type (purchase|delivery|
        usage|all), supplier_id, material_id, project_id, stage_id,
        date_from/date_to (inclusive), status (live|void|all),
        q (material / supplier / challan text).  Each row carries
        quantity, rate and amount (minor units) and dates; purchase
        rows expand in the UI via the PO detail endpoint.
        """
        from datetime import date as _date

        etype = (request.args.get('type') or 'purchase').strip().lower()
        if etype not in ('purchase', 'delivery', 'usage', 'all'):
            return err('validation',
                       'type must be purchase, delivery, usage or all.', 400)
        status = (request.args.get('status') or 'live').strip().lower()
        if status not in ('live', 'void', 'all'):
            return err('validation',
                       'status must be live, void or all.', 400)

        def _parse_day(name):
            raw = (request.args.get(name) or '').strip()
            if not raw:
                return None, None
            try:
                return _date.fromisoformat(raw), None
            except ValueError:
                return None, err('validation',
                                 f'{name} must be YYYY-MM-DD.', 400)

        date_from, bad = _parse_day('date_from')
        if bad:
            return bad
        date_to, bad = _parse_day('date_to')
        if bad:
            return bad

        supplier_id = request.args.get('supplier_id', type=int)
        material_id = request.args.get('material_id', type=int)
        project_id = request.args.get('project_id', type=int)
        stage_id = request.args.get('stage_id', type=int)
        q = (request.args.get('q') or '').strip()

        def _status_filter(model):
            if status == 'live':
                return model.is_void == False  # noqa: E712
            if status == 'void':
                return model.is_void == True  # noqa: E712
            return None

        def _apply_common(query, model):
            f = _status_filter(model)
            if f is not None:
                query = query.filter(f)
            if material_id:
                query = query.filter(model.material_id == material_id)
            if project_id:
                query = query.filter(model.project_id == project_id)
            if stage_id:
                query = query.filter(model.stage_id == stage_id)
            if date_from:
                query = query.filter(model.date >= date_from)
            if date_to:
                query = query.filter(model.date <= date_to)
            return query

        raw_rows = []  # (sort_date_str, id, dict)

        if etype in ('purchase', 'all'):
            query = PurchaseV2.query
            query = _apply_common(query, PurchaseV2)
            if supplier_id:
                query = query.filter(PurchaseV2.supplier_id == supplier_id)
            if q:
                query = query.outerjoin(
                    MaterialV2, MaterialV2.id == PurchaseV2.material_id) \
                    .outerjoin(Supplier,
                               Supplier.id == PurchaseV2.supplier_id) \
                    .filter(or_(contains(MaterialV2.name, q),
                                contains(Supplier.name, q),
                                contains(PurchaseV2.challan_no, q)))
            for po in query.all():
                raw_rows.append((po, 'purchase', po))

        def _movement_rows(model, kind):
            query = (db.session.query(model, PurchaseV2)
                     .join(PurchaseV2,
                           PurchaseV2.id == model.purchase_id))
            query = _apply_common(query, model)
            if supplier_id:
                query = query.filter(
                    PurchaseV2.supplier_id == supplier_id)
            if q:
                query = query.outerjoin(
                    MaterialV2, MaterialV2.id == model.material_id) \
                    .outerjoin(Supplier,
                               Supplier.id == PurchaseV2.supplier_id) \
                    .filter(or_(contains(MaterialV2.name, q),
                                contains(Supplier.name, q),
                                contains(PurchaseV2.challan_no, q)))
            return [(row, kind, po) for row, po in query.all()]

        if etype in ('delivery', 'all'):
            raw_rows.extend(_movement_rows(Delivery, 'delivery'))
        if etype in ('usage', 'all'):
            raw_rows.extend(_movement_rows(UsageLogV2, 'usage'))

        # Batch name/unit maps (no per-row lazy loads).
        supplier_ids = {po.supplier_id for _r, _k, po in raw_rows if po}
        material_ids = {r.material_id for r, _k, _po in raw_rows if r.material_id}
        project_ids = {r.project_id for r, _k, _po in raw_rows if r.project_id}
        stage_ids = {r.stage_id for r, _k, _po in raw_rows if r.stage_id}
        supplier_names = {s.id: s.name for s in
                          Supplier.query.filter(
                              Supplier.id.in_(supplier_ids)).all()} \
            if supplier_ids else {}
        material_info = {m.id: (m.name, m.unit or '') for m in
                         MaterialV2.query.filter(
                             MaterialV2.id.in_(material_ids)).all()} \
            if material_ids else {}
        project_names = {p.id: p.name for p in
                         Project.query.filter(
                             Project.id.in_(project_ids)).all()} \
            if project_ids else {}
        stage_names = {s.id: s.name for s in
                       Stage.query.filter(
                           Stage.id.in_(stage_ids)).all()} \
            if stage_ids else {}

        entries = []
        for row, kind, po in raw_rows:
            rate = float(po.unit_price or 0.0) if po else 0.0
            qty = float(row.quantity or 0.0)
            if kind == 'purchase':
                amount_minor = _minor(row.total_amount)
            elif kind == 'delivery':
                amount_minor = _minor(qty * rate)
            else:
                amount_minor = _minor(row.cost)
            mat_name, mat_unit = material_info.get(
                row.material_id, ('Item', ''))
            entries.append({
                'type': kind,
                'id': row.id,
                'purchase_id': po.id if po else row.id,
                'date': row.date.isoformat() if row.date else None,
                'supplier_id': po.supplier_id if po else None,
                'supplier_name': supplier_names.get(
                    po.supplier_id if po else None, ''),
                'material_id': row.material_id,
                'material_name': mat_name,
                'unit': mat_unit,
                'project_id': row.project_id,
                'project_name': project_names.get(row.project_id, ''),
                'stage_id': row.stage_id,
                'stage_name': stage_names.get(row.stage_id, ''),
                'quantity': qty,
                'unit_price_minor': _minor(rate),
                'amount_minor': amount_minor,
                'challan_no': po.challan_no if po else None,
                'is_void': bool(row.is_void),
                '_sort': ((row.date.isoformat() if row.date else ''), row.id),
            })
        entries.sort(key=lambda r: r['_sort'], reverse=True)
        for entry in entries:
            entry.pop('_sort', None)

        page, per_page = parse_pagination(request.args, default_per_page=25,
                                          max_per_page=100)
        sliced, meta = paginate_list(entries, page=page, per_page=per_page)
        return ok({'entries': sliced, 'type': etype, 'status': status},
                  meta=meta)

    # ------------------------------------------------------------------
    # Stage balances — delivered / used / lying per (project, stage, material)
    # ------------------------------------------------------------------
    @app.route('/api/v1/stock/stage-balances')
    @_require_read
    def api_v1_stock_stage_balances():
        """How much reached a stage, how much was used, how much is lying.

        Aggregates every live delivery and usage by
        (project, stage, material) across all POs: delivered qty +
        value (each PO at its own rate), used qty + stored cost,
        and the remainder — quantity and money both.  This is the
        "half delivered, half used, half lying at the stage" answer.
        """
        project_id = request.args.get('project_id', type=int)
        stage_id = request.args.get('stage_id', type=int)
        if project_id and db.session.get(Project, project_id) is None:
            return err('not_found', 'Project not found.', 404)
        if stage_id and db.session.get(Stage, stage_id) is None:
            return err('not_found', 'Stage not found.', 404)

        def _scope_filters(query, model):
            if project_id:
                query = query.filter(model.project_id == project_id)
            if stage_id:
                query = query.filter(model.stage_id == stage_id)
            return query

        delivered = {}
        dq = _scope_filters(
            (db.session.query(Delivery.material_id, Delivery.project_id,
                              Delivery.stage_id,
                              func.coalesce(func.sum(Delivery.quantity), 0.0),
                              func.coalesce(func.sum(
                                  Delivery.quantity * PurchaseV2.unit_price),
                                  0.0),
                              func.count(func.distinct(Delivery.purchase_id)))
             .join(PurchaseV2, PurchaseV2.id == Delivery.purchase_id)
             .filter(Delivery.is_void == False,  # noqa: E712
                     PurchaseV2.is_void == False)),  # noqa: E712
            Delivery)
        for mat, proj, stg, qty, val, po_count in (
                dq.group_by(Delivery.material_id, Delivery.project_id,
                            Delivery.stage_id).all()):
            delivered[(mat, proj, stg)] = (float(qty or 0.0),
                                           float(val or 0.0), int(po_count or 0))

        used = {}
        uq = _scope_filters(
            (db.session.query(UsageLogV2.material_id,
                              UsageLogV2.project_id, UsageLogV2.stage_id,
                              func.coalesce(func.sum(UsageLogV2.quantity), 0.0),
                              func.coalesce(func.sum(UsageLogV2.cost), 0.0))
             .outerjoin(PurchaseV2,
                        PurchaseV2.id == UsageLogV2.purchase_id)
             .filter(UsageLogV2.is_void == False,  # noqa: E712
                     or_(UsageLogV2.purchase_id.is_(None),
                         PurchaseV2.is_void == False))),  # noqa: E712
            UsageLogV2)
        for mat, proj, stg, qty, val in (
                uq.group_by(UsageLogV2.material_id, UsageLogV2.project_id,
                            UsageLogV2.stage_id).all()):
            used[(mat, proj, stg)] = (float(qty or 0.0), float(val or 0.0))

        keys = (set(delivered) | set(used)) - {(None, None, None)}
        material_ids = {k[0] for k in keys if k[0]}
        project_ids = {k[1] for k in keys if k[1]}
        stage_ids = {k[2] for k in keys if k[2]}
        materials = {m.id: m for m in MaterialV2.query.filter(
            MaterialV2.id.in_(material_ids)).all()} if material_ids else {}
        projects = {p.id: p.name for p in Project.query.filter(
            Project.id.in_(project_ids)).all()} if project_ids else {}
        stages = {s.id: s.name for s in Stage.query.filter(
            Stage.id.in_(stage_ids)).all()} if stage_ids else {}

        rows = []
        for (mat_id, proj_id, stg_id) in keys:
            d_qty, d_val, po_count = delivered.get(
                (mat_id, proj_id, stg_id), (0.0, 0.0, 0))
            u_qty, u_val = used.get((mat_id, proj_id, stg_id), (0.0, 0.0))
            remaining_qty = d_qty - u_qty
            mat = materials.get(mat_id)
            rows.append({
                'project_id': proj_id,
                'project_name': projects.get(proj_id, ''),
                'stage_id': stg_id,
                'stage_name': stages.get(stg_id, ''),
                'material_id': mat_id,
                'material_name': mat.name if mat else 'Item',
                'unit': (mat.unit or '') if mat else '',
                'delivered_qty': d_qty,
                'used_qty': u_qty,
                'remaining_qty': remaining_qty,
                'rate_minor': _minor(d_val / d_qty) if d_qty > _EPS else 0,
                'delivered_value_minor': _minor(d_val),
                'used_cost_minor': _minor(u_val),
                'remaining_value_minor': _minor(d_val - u_val),
                'po_count': po_count,
                'negative': remaining_qty < -_EPS,
            })
        rows.sort(key=lambda r: (r['project_name'], r['stage_name'],
                                 r['material_name']))
        page, per_page = parse_pagination(request.args, default_per_page=50,
                                          max_per_page=200)
        sliced, meta = paginate_list(rows, page=page, per_page=per_page)
        return ok(sliced, meta=meta)

    # ------------------------------------------------------------------
    # Stock balances (projections per PO scope)
    # ------------------------------------------------------------------
    @app.route('/api/v1/stock')
    @_require_read
    def api_v1_stock():
        project_id = request.args.get('project_id', type=int)
        stage_id = request.args.get('stage_id', type=int)

        def _grouped(model):
            q = (db.session.query(model.purchase_id, model.project_id,
                                  model.stage_id,
                                  func.coalesce(func.sum(model.quantity), 0.0))
                 .filter(model.is_void == False,  # noqa: E712
                         model.purchase_id.isnot(None)))
            if project_id:
                q = q.filter(model.project_id == project_id)
            if stage_id:
                q = q.filter(model.stage_id == stage_id)
            q = q.group_by(model.purchase_id, model.project_id, model.stage_id)
            return {(pid, proj, stg): float(total or 0.0)
                    for pid, proj, stg, total in q.all()}

        delivered_map = _grouped(Delivery)
        used_map = _grouped(UsageLogV2)
        q_text = (request.args.get('q') or '').strip().lower()
        pos = {po.id: po for po in PurchaseV2.query.all()}
        rows = []
        for key in sorted(set(delivered_map) | set(used_map),
                          key=lambda k: (k[0], k[1] or 0, k[2] or 0)):
            po = pos.get(key[0])
            if po is None or po.is_void:
                continue
            delivered = delivered_map.get(key, 0.0)
            used = used_map.get(key, 0.0)
            mat = po.material
            if q_text and q_text not in (mat.name.lower() if mat else ''):
                continue
            project = Project.query.get(key[1]) if key[1] else None
            stage = Stage.query.get(key[2]) if key[2] else None
            balance = delivered - used
            rows.append({
                'purchase_id': key[0],
                'po_label': f'PO #{key[0]}',
                'material_name': mat.name if mat else None,
                'unit': mat.unit if mat else None,
                'supplier_name': po.supplier.name if po.supplier else None,
                'project_name': project.name if project else None,
                'stage_name': stage.name if stage else None,
                'delivered': delivered,
                'used': used,
                'balance': balance,
                'balance_value_minor': _minor(
                    balance * float(po.unit_price or 0.0)),
                'negative': balance < -_EPS,
            })
        page, per_page = parse_pagination(request.args, default_per_page=25,
                                          max_per_page=100)
        sliced, meta = paginate_list(rows, page=page, per_page=per_page)
        return ok(sliced, meta=meta)
