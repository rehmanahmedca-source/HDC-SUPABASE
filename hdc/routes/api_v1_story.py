"""Fresh Start /api/v1 Story layer (Phase 5).

The old app already grew a read-only Story Engine (project / supplier /
account / person stories, global search, Today) — Phase 5 puts it
behind the one API style so the new screens trace their numbers to the
same events as the old pages:

    GET /api/v1/today                       Today queue (happened + attention)
    GET /api/v1/search?q=                   global search, grouped
    GET /api/v1/projects/<id>/story         ordered -> received -> used + money
    GET /api/v1/money/accounts/<id>/story   one account's journal story
    GET /api/v1/parties/<id>/story          one counterparty's money story

(Supplier story landed in Phase 1; PO chain in Phase 3.)  This module
adds NO new queries of record — it serialises ``hdc.services.story``
exactly as the legacy pages consume it, with money converted to
integer minor units at the boundary.
"""

from flask import request

from hdc.extensions import db
from hdc.models.accounts import Account
from hdc.models.cashflow import CashFlowParty
from hdc.models.projects import Project
from hdc.services.api_common import _require_read, err, ok
from hdc.services.listing import paginate_list, parse_pagination
from hdc.services.story import (
    account_story_events, event_to_plain, is_newest_first, party_story_events,
    prepare_events, project_story_events, search_records, today_overview,
)


def _minor(value):
    return int(round(float(value or 0.0) * 100))


def _story_payload(entity, raw_events, totals):
    """Shared story envelope: entity block + ordered/paged plain events."""
    newest_first = is_newest_first(request.args.get('order'))
    ordered, _grouped = prepare_events(raw_events,
                                       newest_first=newest_first)
    page, per_page = parse_pagination(request.args,
                                      default_per_page=100,
                                      max_per_page=500)
    sliced, meta = paginate_list(ordered, page=page, per_page=per_page)
    return ok({
        'entity': entity,
        'newest_first': newest_first,
        'totals': totals,
        'events': [event_to_plain(e) for e in sliced],
    }, meta=meta)


def _today_payload():
    overview = today_overview()
    happened = overview.get('happened') or {}
    money = happened.get('money') or {}
    attention = {}
    for key, section in (overview.get('attention') or {}).items():
        row = dict(section)
        if 'value' in row:
            row['value_minor'] = _minor(row.pop('value'))
        attention[key] = row
    today = overview.get('today')
    return ok({
        'today': today.isoformat() if hasattr(today, 'isoformat') else today,
        'happened': {
            'purchases': happened.get('purchases'),
            'deliveries': happened.get('deliveries'),
            'usages': happened.get('usages'),
            'money': {
                'count': money.get('count', 0),
                'in_minor': _minor(money.get('in')),
                'out_minor': _minor(money.get('out')),
                'rows': money.get('rows') or [],
            },
        },
        'attention': attention,
    })


def register(app):

    @app.route('/api/v1/today')
    @_require_read
    def api_v1_today():
        return _today_payload()

    @app.route('/api/v1/search')
    @_require_read
    def api_v1_search():
        result = search_records(request.args.get('q') or '')
        day = result.get('date')
        return ok({
            'query': result.get('query', ''),
            'amount': result.get('amount'),
            'date': day.isoformat() if hasattr(day, 'isoformat') else day,
            'groups': result.get('groups') or [],
        })

    @app.route('/api/v1/projects/<int:project_id>/story')
    @_require_read
    def api_v1_project_story(project_id):
        project = db.session.get(Project, project_id)
        if project is None:
            return err('not_found', 'Project not found.', 404)
        raw_events, summary = project_story_events(project.id)
        totals = {f'{key}_minor': _minor(value)
                  for key, value in (summary or {}).items()}
        return _story_payload(
            {'type': 'project', 'id': project.id, 'name': project.name},
            raw_events, totals)

    @app.route('/api/v1/money/accounts/<int:account_id>/story')
    @_require_read
    def api_v1_account_story(account_id):
        account = db.session.get(Account, account_id)
        if account is None:
            return err('not_found', 'Account not found.', 404)
        raw_events, totals = account_story_events(account)
        return _story_payload(
            {'type': 'account', 'id': account.id, 'name': account.name},
            raw_events,
            {'in_minor': _minor((totals or {}).get('in')),
             'out_minor': _minor((totals or {}).get('out'))})

    @app.route('/api/v1/parties/<int:party_id>/story')
    @_require_read
    def api_v1_party_story(party_id):
        party = db.session.get(CashFlowParty, party_id)
        if party is None:
            return err('not_found', 'Party not found.', 404)
        raw_events, totals = party_story_events(party)
        return _story_payload(
            {'type': 'party', 'id': party.id, 'name': party.name},
            raw_events,
            {'received_minor': _minor((totals or {}).get('in')),
             'paid_minor': _minor((totals or {}).get('out'))})
