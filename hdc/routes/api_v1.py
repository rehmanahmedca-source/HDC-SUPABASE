"""Fresh Start /api/v1 + /v2 shell (Phase 1 foundations).

The strangler door for the new architecture: a single API style
(envelope in hdc.services.api_common), the Phase 5 listing pattern,
role-preset guards, and the /v2 app shell whose demo view is built
only from the new frontend components. The existing app keeps
working untouched — nothing here replaces a current route yet.

Endpoints:
  GET  /api/v1/health                     public liveness + DB check
  GET  /api/v1/suppliers?q=&page=         enveloped, paged list
  POST /api/v1/suppliers                  operator+ (quick-add demo;
                                          masters proper land Phase 2)
  GET  /api/v1/suppliers/<id>/story       story-engine events, enveloped
  GET  /v2, /v2/demo                      the new app shell (login)
"""

from flask import render_template, request
from flask_login import current_user, login_required
from sqlalchemy import func, text

from hdc.extensions import db
from hdc.models.materials import Supplier
from hdc.services.api_common import _require_read, _require_write, err, ok
from hdc.services.audit import log_action
from hdc.services.listing import (
    apply_search, paginate_list, paginate_query, parse_pagination,
)
from hdc.services.story import (
    event_to_plain, is_newest_first, prepare_events, supplier_story_events,
)


def register(app):

    @app.route('/api/v1/health')
    def api_v1_health():
        try:
            db.session.execute(text('SELECT 1'))
            db_ok = True
        except Exception:
            db_ok = False
            db.session.rollback()
        return ok({'status': 'ok' if db_ok else 'degraded', 'db': db_ok},
                  status=200 if db_ok else 503)

    @app.route('/api/v1/suppliers')
    @_require_read
    def api_v1_suppliers():
        query = (Supplier.query
                 .filter(Supplier.is_void == False)  # noqa: E712
                 .order_by(Supplier.name.asc()))
        query = apply_search(query, [Supplier.name], request.args.get('q'))
        page, per_page = parse_pagination(request.args, default_per_page=25,
                                          max_per_page=100)
        items, meta = paginate_query(query, page=page, per_page=per_page)
        return ok([{'id': s.id, 'name': s.name} for s in items], meta=meta)

    @app.route('/api/v1/suppliers', methods=['POST'])
    @_require_write
    def api_v1_create_supplier():
        payload = request.get_json(silent=True) or {}
        name = (payload.get('name') or '').strip()
        if not name:
            return err('validation', 'Supplier name is required.', 400)
        duplicate = (Supplier.query
                     .filter(Supplier.is_void == False,  # noqa: E712
                             func.lower(Supplier.name) == name.lower())
                     .first())
        if duplicate is not None:
            return err('conflict',
                       f'A supplier named "{name}" already exists.', 409)
        row = Supplier(name=name)
        db.session.add(row)
        db.session.flush()
        log_action(current_user, 'create',
                   f'{current_user.username.title()} created supplier '
                   f'#{row.id} via /api/v1', 'supplier', row.id)
        db.session.commit()
        return ok({'id': row.id, 'name': row.name}, status=201)

    @app.route('/api/v1/suppliers/<int:supplier_id>/story')
    @_require_read
    def api_v1_supplier_story(supplier_id):
        supplier = Supplier.query.get(supplier_id)
        if supplier is None:
            return err('not_found', 'Supplier not found.', 404)
        raw_events, totals = supplier_story_events(supplier)
        newest_first = is_newest_first(request.args.get('order'))
        ordered, _grouped = prepare_events(raw_events,
                                           newest_first=newest_first)
        page, per_page = parse_pagination(request.args,
                                          default_per_page=100,
                                          max_per_page=500)
        sliced, meta = paginate_list(ordered, page=page, per_page=per_page)
        return ok({
            'entity': {'type': 'supplier', 'id': supplier.id,
                       'name': supplier.name},
            'newest_first': newest_first,
            'totals': totals,
            'events': [event_to_plain(e) for e in sliced],
        }, meta=meta)

    @app.route('/v2')
    @app.route('/v2/demo')
    @app.route('/v2/people')
    @app.route('/v2/projects')
    @app.route('/v2/materials')
    @app.route('/v2/stock')
    @app.route('/v2/entries')
    @app.route('/v2/money')
    @app.route('/v2/today')
    @app.route('/v2/reports')
    @app.route('/v2/accounts')
    @login_required
    def hdc_v2_shell():
        return render_template('v2/v2_app.html')
