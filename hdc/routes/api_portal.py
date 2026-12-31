"""Client QR Code Portal API & admin controls.

Public read-only endpoint:
    GET /hdc/api/public/project/<share_token>
    Header: X-Portal-Key: <PORTAL_API_KEY>

Intended to be called ONLY by the Cloudflare Worker front-end so the internal
ERP URL is never exposed to clients. Returns sanitized owner-facing fields
(no internal expenses, tips, profit margins, supplier prices, or worker wages).
"""

import hmac
import os
import secrets
from collections import defaultdict

from flask import flash, jsonify, redirect, request, url_for
from flask_login import login_required

from hdc.extensions import _money_write_required, db
from hdc.models.accounts import OwnerPayment
from hdc.models.materials import MaterialUsage, MaterialV2, UsageLogV2
from hdc.models.projects import Project
from hdc.models.workforce import Attendance, TimeEntry, Worker
from hdc.utils.dates import _pkt_now_naive


def _verify_portal_key():
    expected = (os.environ.get('PORTAL_API_KEY') or '').strip()
    if not expected:
        return False, (jsonify({'error': 'Portal API key is not configured'}), 503)
    provided = (request.headers.get('X-Portal-Key') or '').strip()
    if not provided or not hmac.compare_digest(provided, expected):
        return False, (jsonify({'error': 'Unauthorized'}), 401)
    return True, None


def _build_materials_payload(project_id):
    """Aggregate material quantities delivered/used — strictly NO prices."""
    items = []
    v2_rows = (
        db.session.query(UsageLogV2, MaterialV2)
        .outerjoin(MaterialV2, MaterialV2.id == UsageLogV2.material_id)
        .filter(UsageLogV2.project_id == project_id, UsageLogV2.is_void == False)
        .order_by(UsageLogV2.date.desc())
        .limit(100)
        .all()
    )
    for log, mat in v2_rows:
        items.append({
            'date': log.date.isoformat() if log.date else None,
            'name': mat.name if mat else 'Material',
            'unit': mat.unit if mat else '',
            'qty': round(float(log.quantity or 0.0), 2),
        })
    legacy_rows = (
        MaterialUsage.query
        .filter_by(project_id=project_id)
        .order_by(MaterialUsage.used_at.desc())
        .limit(100)
        .all()
    )
    for row in legacy_rows:
        mat = row.material
        items.append({
            'date': row.used_at.isoformat() if row.used_at else None,
            'name': mat.name if mat else 'Material',
            'unit': getattr(mat, 'unit', '') if mat else '',
            'qty': round(float(row.qty or 0.0), 2),
        })
    items.sort(key=lambda r: r['date'] or '', reverse=True)
    return items[:100]


def _build_workforce_payload(project_id):
    """Aggregate daily headcount by trade — strictly NO names, phones, or wages."""
    by_day = defaultdict(lambda: defaultdict(int))

    time_entries = (
        TimeEntry.query
        .filter_by(project_id=project_id, is_void=False)
        .all()
    )
    migrated_att_ids = set()
    worker_roles = {}
    for w in Worker.query.all():
        worker_roles[w.id] = (w.role_type or 'Worker').strip() or 'Worker'

    for t in time_entries:
        if t.attendance_id:
            migrated_att_ids.add(int(t.attendance_id))
        # TimeEntry has no date column — the work day comes from check_in.
        check_in = getattr(t, 'check_in', None)
        day = check_in.date().isoformat() if check_in else None
        if day:
            role = worker_roles.get(t.worker_id, 'Worker')
            by_day[day][role] += 1

    for a in Attendance.query.filter_by(project_id=project_id).all():
        if a.id in migrated_att_ids:
            continue
        day = a.date.isoformat() if getattr(a, 'date', None) else None
        if day:
            role = worker_roles.get(a.worker_id, 'Worker')
            by_day[day][role] += 1

    result = []
    for day in sorted(by_day.keys(), reverse=True)[:30]:
        roles = dict(sorted(by_day[day].items()))
        result.append({
            'date': day,
            'total': sum(roles.values()),
            'roles': roles,
        })
    return result


def register(app):
    @app.route('/hdc/api/public/project/<string:share_token>', methods=['GET'])
    def hdc_api_public_project(share_token):
        ok, err_resp = _verify_portal_key()
        if not ok:
            return err_resp

        p = Project.query.filter_by(share_token=share_token, share_enabled=True).first()
        if not p:
            return jsonify({'error': 'Project not found or sharing disabled'}), 404

        contract_total = float(p.owner_contract_value or 0.0)
        paid_total = float(p.total_received or 0.0)
        balance_due = max(0.0, contract_total - paid_total) if contract_total >= paid_total else (contract_total - paid_total)
        paid_pct = round((paid_total / contract_total) * 100.0, 1) if contract_total > 0 else 0.0

        payments = (
            OwnerPayment.query
            .filter_by(project_id=p.id, is_void=False)
            .order_by(OwnerPayment.date.desc(), OwnerPayment.id.desc())
            .all()
        )

        stages = sorted(p.stages, key=lambda s: (s.start_date or _pkt_now_naive().date(), s.id))

        payload = {
            'project': {
                'code': p.project_code,
                'name': p.name,
                'client': p.client or '',
                'location': p.location or '',
                'status': p.status or 'Active',
                'start_date': p.start_date.isoformat() if p.start_date else None,
                'planned_start': p.planned_start.isoformat() if p.planned_start else None,
                'planned_end': p.planned_end.isoformat() if p.planned_end else None,
                'contract_type': p.contract_type or 'sqft',
                'constructed_sqft': float(p.total_constructed_sqft or 0.0),
            },
            'financials': {
                'contract_total': round(contract_total, 2),
                'paid_total': round(paid_total, 2),
                'balance_due': round(balance_due, 2),
                'paid_percent': paid_pct,
            },
            'payments': [
                {
                    'date': pay.date.isoformat() if pay.date else None,
                    'amount': round(float(pay.amount or 0.0), 2),
                    'remarks': pay.remarks or '',
                }
                for pay in payments
            ],
            'stages': [
                {
                    'name': s.name,
                    'status': s.status or 'Active',
                    'progress': round(float(s.progress or 0.0), 1),
                    'start_date': s.start_date.isoformat() if s.start_date else None,
                    'end_date': s.end_date.isoformat() if s.end_date else None,
                }
                for s in stages
            ],
            'materials': _build_materials_payload(p.id) if p.share_show_materials else None,
            'workforce': _build_workforce_payload(p.id) if p.share_show_workforce else None,
            'generated_at': _pkt_now_naive().isoformat(),
        }

        resp = jsonify(payload)
        resp.headers['Cache-Control'] = 'private, max-age=30'
        return resp

    @app.route('/hdc/projects/<int:pid>/portal', methods=['POST'])
    @_money_write_required()
    @login_required
    def hdc_project_portal_update(pid):
        p = Project.query.get_or_404(pid)
        action = (request.form.get('action') or 'save').strip()

        if action == 'regenerate':
            p.share_token = secrets.token_urlsafe(24)
            p.share_enabled = True
            flash('Client QR link regenerated. Any previously printed QR code is now invalid.', 'warning')
        elif action == 'disable':
            p.share_enabled = False
            flash('Client QR portal disabled for this project.', 'info')
        else:
            enable = request.form.get('share_enabled') == '1'
            p.share_enabled = enable
            p.share_show_materials = request.form.get('share_show_materials') == '1'
            p.share_show_workforce = request.form.get('share_show_workforce') == '1'
            if enable and not p.share_token:
                p.share_token = secrets.token_urlsafe(24)
            flash('Client QR portal settings saved.', 'success')

        db.session.commit()
        return redirect(url_for('hdc_project_detail', pid=p.id) + '#clientQrPortal')
