"""HDC services.transaction_entry — the New Transaction form's server side.

The New Transaction form (``/hdc/accounts/new-transaction`` and the entry card
on the Cash Flow register) is a *thin* front end over the register engine in
``hdc/services/cashflow_register.py``.  Nothing in this module invents its own
accounting: it only

* parses the posted form into the keyword arguments
  :func:`~hdc.services.cashflow_register.save_manual_cash_flow_entry` expects,
* keeps a one-shot copy of a rejected submission in the session so a server
  validation error can never erase what the user typed (see *draft* below),
* and exposes the three get-or-create helpers behind the ``+ Add New …``
  actions in the Account / Party / Project pickers.

Source of truth, unchanged by this module: money movements are
``hdc.models.accounts.AccountTransaction`` rows posted by the cash flow
register; accounts are ``hdc.models.accounts.Account``; categories,
subcategories and parties are the ``CashFlowCategory`` / ``CashFlowSubcategory``
/ ``CashFlowParty`` vocabulary; projects are ``hdc.models.projects.Project``.

The draft
---------
The register is POST-redirect-GET (a reload must never re-post money), so a
``ValueError`` from the engine used to bounce the user back to an empty form.
:func:`stash_entry_form` now saves the submitted values *and* the error message
in the session, :func:`pop_entry_form` returns them once to the next render, and
the template redisplays them next to the field that caused the problem.  The
flash message is still raised, so the existing behaviour and its tests are
untouched.

Layer: ``services`` — may import models, utils and other services.
"""

from __future__ import annotations

import re
import secrets
from itertools import zip_longest

from flask import has_request_context, session
from sqlalchemy import func

from hdc.extensions import db
from hdc.models.accounts import Account
from hdc.models.cashflow import CashFlowCategory, CashFlowEntry, CashFlowSubcategory
from hdc.models.projects import Project, Stage
from hdc.models.materials import Supplier
from hdc.models.office import OfficeStaff
from hdc.models.subcontract import Subcontractor
from hdc.models.workforce import Worker
from hdc.services.accounts import (
    _compute_excess_split,
    _create_account,
    _list_accounts_with_balances,
    _supplier_payable_by_id,
)
from hdc.services.cashflow_register import (
    MAX_CASH_FLOW_ENTRY_ITEMS,
    _cf_apply_worker_effect,
    _cf_category_is_worker_wage,
    _cf_normalize_direction,
    category_field_rules,
    category_options,
    category_rules_map,
    party_options,
    party_type_options,
    save_manual_cash_flow_entry,
    save_cf_party,
    seed_cashflow_party_directory,
    subcategory_options,
)
from hdc.services.ledger import _worker_payable_snapshot, _worker_payable_snapshots
from hdc.services.lookups import _next_project_code
from hdc.utils.dates import _pkt_now_naive, _pkt_today
from hdc.utils.format import _parse_date, _payload_int
from hdc.utils.money import to_minor

__all__ = [
    "DRAFT_ERROR_KEY",
    "DRAFT_SESSION_KEY",
    "ENTRY_FORM_FIELDS",
    "MONEY_ACCOUNT_TYPES",
    "clear_entry_form",
    "create_cashflow_party",
    "create_entry_from_form",
    "create_money_account",
    "create_project_quick",
    "CLOSED_PROJECT_STATUSES",
    "entry_form_context",
    "entry_form_values",
    "category_rules_map",
    "money_accounts",
    "open_projects",
    "open_project_stages",
    "project_client_map",
    "party_types",
    "pop_entry_form",
    "posted_datetime_from_form_date",
    "resolve_entry_selection",
    "stash_entry_form",
]

# Account types that can hold real money — the only ones the entry form offers.
MONEY_ACCOUNT_TYPES = ('cash', 'bank', 'company')

# Party kinds offered by the ``+ Add New Party`` modal.  The register's
# vocabulary is the single source (it also carries the loan parties), so the
# form, the settings page and the engine can never drift apart.
PARTY_TYPES = party_type_options()

# Every field the New Transaction form posts.  The tuple doubles as the
# whitelist for the session draft, so it is what gets replayed back.
ENTRY_FORM_FIELDS = (
    'direction',
    'date',
    'amount',
    'account_id',
    'destination_account_id',
    'category_id',
    'subcategory_id',
    'subcategory_ids',
    'party_name',
    'party_type',
    'project_id',
    'stage_id',
    'reference',
    'description',
    'note',
    'worker_id',
    'worker_tip',
    'worker_advance',
    'material_quantities',
    'material_units',
    'material_unit_prices',
    'material_specifications',
)

ENTRY_FORM_LIST_FIELDS = ('subcategory_ids', 'material_quantities', 'material_units',
                          'material_unit_prices', 'material_specifications')

DRAFT_SESSION_KEY = 'hdc_txn_entry_draft'
DRAFT_ERROR_KEY = 'hdc_txn_entry_draft_error'


def party_types():
    """The ``(value, label)`` pairs the party modal offers."""
    return PARTY_TYPES


# ---------------------------------------------------------------------------
# form -> service arguments
# ---------------------------------------------------------------------------

def posted_datetime_from_form_date(raw_date):
    """Build a PKT datetime from a ``YYYY-MM-DD`` form field (time = now).

    An omitted date uses today; a supplied but malformed date is rejected.
    """
    raw = (raw_date or '').strip()
    d = _pkt_today() if not raw else _parse_date(raw, fallback=None)
    if d is None:
        raise ValueError('Invalid date format. Expected YYYY-MM-DD.')
    now = _pkt_now_naive()
    return now.replace(year=d.year, month=d.month, day=d.day)


def _form_list(form, name):
    getlist = getattr(form, 'getlist', None)
    values = getlist(name) if callable(getlist) else form.get(name, [])
    if not isinstance(values, (list, tuple)):
        values = [values]
    # Keep blank slots: dropping one would pair the next material with the
    # wrong quantity on a rejected draft.
    return [str(value or '').strip() for value in values]


def entry_form_values(form):
    """Whitelist posted fields, preserving the position of every material row."""
    values = {name: (_form_list(form, name) if name in ENTRY_FORM_LIST_FIELDS
                     else str(form.get(name) or '').strip()) for name in ENTRY_FORM_FIELDS}
    if values['subcategory_ids'] and not values.get('subcategory_id'):
        values['subcategory_id'] = values['subcategory_ids'][0]
    return values


def material_items_from_form(form):
    """Marshal repeated HTML controls into ordered, aligned detail rows.

    None means an old/generic form supplied no purchase details; the engine
    will require them for new material purchases rather than silently posting.
    """
    columns = [_form_list(form, name) for name in ENTRY_FORM_LIST_FIELDS]
    if not any(columns[1:]):
        return None
    if not columns[0] and form.get('subcategory_id'):
        columns[0] = [str(form.get('subcategory_id'))]
    if any(len(column) != len(columns[0]) for column in columns[1:4]):
        raise ValueError('Each material row needs a material, quantity, unit and unit price.')
    if columns[4] and len(columns[4]) != len(columns[0]):
        raise ValueError('Material names and brand / size rows must match.')
    return [dict(zip(('subcategory_id', 'quantity', 'unit', 'unit_price', 'specification'), row))
            for row in zip_longest(*columns, fillvalue='')]


def _parse_form_money(raw):
    """Parse a money field typed on the form (``1,250.50``, ``Rs 500`` …).

    Returns the float value, or ``None`` when the text is not a number —
    callers turn that into the validation message the user sees.
    """
    text = str(raw or '').strip().replace(',', '').replace('\u00a0', ' ').strip()
    text = re.sub(r'(?i)^(rs\.?|pkr|₨)\s*', '', text).strip()
    if text.startswith('(') and text.endswith(')'):
        text = '-' + text[1:-1].strip()
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def _plan_worker_wage(form):
    """Validate a Labour & Wages post and price its payment/tip/advance split.

    The split rule is the Accounts payroll rule
    (:func:`~hdc.services.accounts._compute_excess_split`): tip and advance
    are part of the amount — whatever is declared tip/advance comes out of
    the amount and the rest settles the payable; any money above the
    payable must be declared tip/advance.  Raises ``ValueError`` carrying
    the message the form shows — this function posts nothing.
    """
    worker_id = _payload_int(form, 'worker_id')
    if not worker_id:
        raise ValueError('Labour & Wages needs a worker — choose who this payment is for.')
    worker = db.session.get(Worker, int(worker_id))
    if worker is None:
        raise ValueError('That worker no longer exists. Choose another worker.')
    if not worker.active_status:
        raise ValueError(
            f'Worker "{worker.name}" is suspended. '
            'Reactivate the worker before recording a payment.')
    amount = _parse_form_money(form.get('amount'))
    if amount is None:
        raise ValueError('Amount must be a valid number.')
    if amount <= 0:
        raise ValueError('Amount must be greater than 0.')
    tip_raw = str(form.get('worker_tip') or '').strip()
    advance_raw = str(form.get('worker_advance') or '').strip()
    tip_req = _parse_form_money(tip_raw) if tip_raw else 0.0
    advance_req = _parse_form_money(advance_raw) if advance_raw else 0.0
    if tip_req is None or tip_req < 0:
        raise ValueError('Tip must be a valid amount of 0 or more.')
    if advance_req is None or advance_req < 0:
        raise ValueError('Advance must be a valid amount of 0 or more.')
    pending = float((_worker_payable_snapshot(int(worker.id)) or {}).get('payable') or 0.0)
    ok, message, payment_part, tip_part, advance_part, _excess = _compute_excess_split(
        amount, pending, requested_tip=tip_req, requested_advance=advance_req)
    if not ok:
        raise ValueError(message)
    if tip_part > 1e-6 and not _payload_int(form, 'project_id'):
        # The mirrored tip Expense is booked against a project (its schema
        # requires one); a tip with nowhere to land is refused up front.
        raise ValueError('A tip needs a project — choose the project this wage is for.')
    return {'worker': worker, 'payment_part': payment_part,
            'tip_part': tip_part, 'advance_part': advance_part}


def create_entry_from_form(form, *, actor=None, commit=True, attachment_file=None):
    """Post a register entry from a posted New Transaction form.

    Returns ``(entry, created)`` exactly like
    :func:`~hdc.services.cashflow_register.save_manual_cash_flow_entry`.  All
    validation — direction, amount, account, transfer legs, category /
    subcategory pairing, project, day lock, overdraft — lives in the engine and
    stays authoritative; this function only marshals the request.

    One category is *not* ordinary, though: Labour & Wages (Spent on a
    worker-only category) is a worker payment.  For it the worker and the
    payment/tip/advance split are resolved and validated first
    (:func:`_plan_worker_wage`), the engine posts the single cash movement,
    and the components are mirrored into the worker's ledger
    (:func:`~hdc.services.cashflow_register._cf_apply_worker_effect`) inside
    the same commit — so Record Money can pay a worker end-to-end, with the
    same payable arithmetic as the Accounts payroll flow.  An idempotent
    replay skips the split check: the first post already changed what is
    payable, and re-pricing the retry would refuse a harmless double-click.
    """
    getlist = getattr(form, 'getlist', None)
    subcategory_ids = getlist('subcategory_ids') if callable(getlist) else form.get('subcategory_ids')
    if subcategory_ids is None:
        subcategory_ids = []
    elif not isinstance(subcategory_ids, (list, tuple)):
        subcategory_ids = [subcategory_ids]

    worker_plan = None
    category_id = _payload_int(form, 'category_id')
    direction = (form.get('direction') or '').strip().lower()
    if direction == 'out' and category_id:
        category = db.session.get(CashFlowCategory, int(category_id))
        if category is not None and _cf_category_is_worker_wage(category):
            key = (form.get('_idempotency_key') or '').strip()
            already_posted = bool(key and CashFlowEntry.query
                                  .filter(CashFlowEntry.idempotency_key == key)
                                  .first())
            if not already_posted:
                worker_plan = _plan_worker_wage(form)

    attachment = None
    if attachment_file is not None and (getattr(attachment_file, 'filename', '') or '').strip():
        attachment = {
            'data': attachment_file.read(),
            'filename': attachment_file.filename,
            'content_type': getattr(attachment_file, 'content_type', None),
        }
    posted_at = posted_datetime_from_form_date(form.get('date'))
    if posted_at.date() > _pkt_today():
        raise ValueError('Date cannot be in the future. Pick today or an earlier date.')

    entry, created = save_manual_cash_flow_entry(
        direction=form.get('direction'),
        amount=form.get('amount'),
        account_id=_payload_int(form, 'account_id'),
        destination_account_id=(_payload_int(form, 'destination_account_id') or None),
        category_id=(_payload_int(form, 'category_id') or None),
        category_name=(form.get('category_name') or '').strip() or None,
        subcategory_id=(_payload_int(form, 'subcategory_id') or None),
        subcategory_ids=subcategory_ids,
        material_items=material_items_from_form(form),
        subcategory_name=(form.get('subcategory_name') or '').strip() or None,
        party_id=(None if worker_plan else (_payload_int(form, 'party_id') or None)),
        party_name=((worker_plan['worker'].name if worker_plan else None)
                    or (form.get('party_name') or '').strip() or None),
        party_type=(('worker' if worker_plan else (form.get('party_type') or '').strip() or 'other')),
        description=(form.get('description') or '').strip() or None,
        note=(form.get('note') or '').strip() or None,
        reference=(form.get('reference') or '').strip() or None,
        date_posted=posted_at,
        project_id=(_payload_int(form, 'project_id') or None),
        stage_id=(_payload_int(form, 'stage_id') or None),
        idempotency_key=(form.get('_idempotency_key') or '').strip() or None,
        attachment=attachment,
        actor=actor,
        commit=False if worker_plan else commit,
    )
    if worker_plan is not None:
        if created:
            _cf_apply_worker_effect(
                entry, worker_plan['worker'],
                payment_part=worker_plan['payment_part'],
                tip_part=worker_plan['tip_part'],
                advance_part=worker_plan['advance_part'])
        if commit:
            db.session.commit()
    return entry, created


# ---------------------------------------------------------------------------
# the "never lose what was typed" draft
# ---------------------------------------------------------------------------

def stash_entry_form(form, error=None):
    """Remember a rejected submission (values + message) for the next render."""
    if not has_request_context():
        return
    try:
        session[DRAFT_SESSION_KEY] = entry_form_values(form)
        session[DRAFT_ERROR_KEY] = (str(error) if error else '')
        session.modified = True
    except Exception:  # pragma: no cover - a broken session must not 500 a POST
        pass


def pop_entry_form():
    """Return ``(values, error)`` stashed by :func:`stash_entry_form`, once.

    Both keys are removed as they are read, so the values are replayed into a
    single render and a later refresh shows a clean form again.  ``{}`` means
    "nothing was stashed", so callers can safely write
    ``{**something_else, **pop_entry_form()[0]}`` and let a real draft win.
    """
    if not has_request_context():
        return {}, ''
    try:
        values = session.pop(DRAFT_SESSION_KEY, None) or {}
        error = session.pop(DRAFT_ERROR_KEY, '') or ''
    except Exception:  # pragma: no cover - defensive, mirrors stash
        return {}, ''
    if not isinstance(values, dict) or not values:
        # Nothing was stashed: return *no* values rather than a blank-shaped
        # draft, so a caller can merge something else underneath (a deep-link
        # pre-fill) without the blanks silently overwriting it.
        return {}, ''
    return entry_form_values(values), str(error)


def clear_entry_form():
    """Drop any stashed draft (called after a successful post)."""
    if not has_request_context():
        return
    try:
        session.pop(DRAFT_SESSION_KEY, None)
        session.pop(DRAFT_ERROR_KEY, None)
        session.modified = True
    except Exception:  # pragma: no cover - defensive, mirrors stash
        pass


# ---------------------------------------------------------------------------
# pickers
# ---------------------------------------------------------------------------

#: Project statuses that can no longer receive money.
CLOSED_PROJECT_STATUSES = ('completed', 'closed', 'cancelled', 'canceled', 'inactive')


def active_projects():
    """Active projects only — the payment picker's list.

    Money screens offer *active* projects (status active/running, the same
    definition as :func:`hdc.services.lookups.active_projects_query`):
    booking a payment against a finished, cancelled or on-hold project is
    a data-entry accident, not a workflow.  A project already selected on
    a replayed draft is still resolved by id, so correcting a rejected
    submission never loses it.
    """
    return Project.query.filter(
        func.lower(func.trim(func.coalesce(Project.status, 'active'))).in_(('active', 'running'))
    ).order_by(Project.name.asc(), Project.id.asc()).all()


# Backwards-compatible alias (older imports referenced the picker list by
# its previous name; the list itself is now active-projects-only).
open_projects = active_projects


def active_project_stages():
    """Stages of active projects, for the form's Stage picker.

    The engine validates a submitted stage against its project (a stage of
    another project is rejected); this is the picker's data — every stage of
    every active project, qualified with its project name for the no-JS list.
    """
    projects = active_projects()
    if not projects:
        return []
    project_ids = [int(p.id) for p in projects]
    names = {int(p.id): (p.name or '') for p in projects}
    rows = (Stage.query.filter(Stage.project_id.in_(project_ids))
            .order_by(Stage.project_id.asc(), Stage.name.asc()).all())
    return [{'id': int(s.id), 'project_id': int(s.project_id),
             'label': (f"{names.get(int(s.project_id))} — {s.name or ''}").strip(' — ')}
            for s in rows]


open_project_stages = active_project_stages


def project_client_map():
    """``{project_id: client}`` for every project that names one.

    The New Transaction form uses this to *show* the owner a project receipt
    will be booked against, so the name is confirmed rather than retyped (the
    engine derives the same value server-side — this is only the preview).
    """
    out = {}
    for p in Project.query.all():
        name = (getattr(p, 'client', '') or '').strip()
        if name:
            out[int(p.id)] = name
    return out


def money_accounts(active_only=True):
    """Active treasury accounts (cash / bank / company) for the pickers."""
    q = Account.query.filter(
        Account.is_void == False,  # noqa: E712
        func.lower(func.coalesce(Account.type, '')).in_(MONEY_ACCOUNT_TYPES),
    )
    if active_only:
        q = q.filter(func.lower(func.coalesce(Account.status, 'active')) == 'active')
    return q.order_by(Account.name.asc(), Account.id.asc()).all()


def worker_options(include_id=None):
    """Active workers only, each with what is payable right now (wage picker).

    Payment screens list *active* workers only, so a suspended worker
    cannot be picked by mistake.  ``include_id`` keeps one specific worker
    in the list even when suspended — used only to replay an already-chosen
    worker on a rejected/edit form (still flagged inactive, and the server
    still refuses to pay a suspended worker).  Amounts come from the
    grouped payable snapshots, so this is three queries however long the
    worker list grows.
    """
    workers = Worker.query.order_by(Worker.name.asc(), Worker.id.asc()).all()
    try:
        include_id = int(include_id or 0)
    except (TypeError, ValueError):
        include_id = 0
    workers = [w for w in workers
               if bool(getattr(w, 'active_status', True)) or int(w.id) == include_id]
    snapshots = _worker_payable_snapshots([int(w.id) for w in workers])
    out = []
    for w in workers:
        snap = snapshots.get(int(w.id)) or {}
        out.append({
            'id': int(w.id),
            'name': w.name or '',
            'active': bool(w.active_status),
            'earned': float(snap.get('earned') or 0.0),
            'paid': float(snap.get('paid') or 0.0),
            'advanced': float(snap.get('advanced') or 0.0),
            'settled': float(snap.get('settled') or 0.0),
            'payable': float(snap.get('payable') or 0.0),
        })
    return out


def _selected_subcategory_ids(category_id, values):
    """Active item ids from a saved form draft, scoped to its selected category."""
    raw = (values or {}).get('subcategory_ids') or []
    if not isinstance(raw, (list, tuple)):
        raw = [raw]
    if not raw and (values or {}).get('subcategory_id'):
        raw = [(values or {}).get('subcategory_id')]
    if not category_id:
        return []
    try:
        available = {int(row.id) for row in subcategory_options(int(category_id))}
    except (TypeError, ValueError):
        return []
    selected = []
    for value in raw:
        try:
            item_id = int(str(value or '').strip())
        except (TypeError, ValueError):
            continue
        if item_id in available:
            selected.append(item_id)
            if len(selected) >= MAX_CASH_FLOW_ENTRY_ITEMS:
                break
    return selected


def _entry_parties():
    """Party picker vocabulary, kept in step with every master record.

    A fresh or imported database can hold years of money history with an
    empty party directory; the first form render seeds it from the existing
    workers/clients/suppliers/subcontractors/staff and ledger party names
    (:func:`~hdc.services.cashflow_register.seed_cashflow_party_directory`)
    so the picker works from the first entry instead of forking spellings.

    After seeding, every render also runs the idempotent master sync
    (:func:`~hdc.services.parties.sync_all_master_parties`): a supplier added
    in Materials, a new subcontractor or office-staff member is pickable here
    right away, without a detour through the Parties page first.  The sync is
    bulk (a handful of queries) and only writes what is missing.
    Best-effort: any failure leaves the picker untouched.
    """
    parties = party_options()
    if not parties:
        try:
            seed_cashflow_party_directory()
            db.session.commit()
        except Exception:
            db.session.rollback()
            return parties
        parties = party_options()
    try:
        from hdc.services.parties import sync_all_master_parties
        results = sync_all_master_parties()
        if (any(int(v[0] or 0) for v in results.values())
                or int(results['clients'][3] or 0)):
            db.session.commit()
            parties = party_options()
    except Exception:
        db.session.rollback()
    # Suspended workers are never offered for payment — not even as a
    # free-text party name, although their synced directory party exists.
    from hdc.services.parties import party_name_key, suspended_worker_name_keys
    suspended_keys = suspended_worker_name_keys()
    if suspended_keys:
        parties = [party for party in parties
                   if not ((party.party_type or '').strip().lower() == 'worker'
                           and party_name_key(party.name) in suspended_keys)]
    return parties


def _entry_party_amounts(parties, workers):
    """``{party_id: {'text', 'projects', 'stages'}}`` picker amounts.

    The figure shown next to a party's name in the picker list: what is
    payable to him right now — worker payable, supplier ledger payable,
    subcontractor pending, staff pending — using the same snapshots the
    pending-context API reports after selection.  Subcontractor parties
    also carry per-project / per-stage pendings (one party can hold
    several stage assignments), which the form swaps in as the operator
    picks a project/stage.  Parties with no master record behind them get
    no amount.
    """
    from hdc.services.ledger import _office_staff_ledger_snapshots
    from hdc.services.parties import party_name_key
    from hdc.services.subcontract import subcontractor_pending_map

    worker_pay = {
        party_name_key(w.get('name')): float(w.get('payable') or 0.0)
        for w in (workers or [])
    }
    staff_pay = {}
    staff_rows = OfficeStaff.query.all()
    if staff_rows:
        staff_snaps = _office_staff_ledger_snapshots(
            [int(s.id) for s in staff_rows])
        for s in staff_rows:
            staff_pay[party_name_key(s.name)] = max(
                0.0, float((staff_snaps.get(int(s.id)) or {}).get('balance') or 0.0))
    supplier_pay = {}
    supplier_by_id = _supplier_payable_by_id()
    if supplier_by_id:
        for s in Supplier.query.filter(Supplier.id.in_(list(supplier_by_id))).all():
            supplier_pay[party_name_key(s.name)] = supplier_by_id[int(s.id)]

    sub_agg = {}
    for info in subcontractor_pending_map().values():
        agg = sub_agg.setdefault(party_name_key(info['name']),
                                 {'total': 0.0, 'stages': {}, 'projects': {}})
        pending = float(info['pending'] or 0.0)
        agg['total'] += pending
        for sid in info['stage_ids']:
            agg['stages'][sid] = agg['stages'].get(sid, 0.0) + pending
        for pid in info['project_ids']:
            agg['projects'][pid] = agg['projects'].get(pid, 0.0) + pending

    def _fmt(kind, amount):
        return f'{kind}: Rs {float(amount or 0.0):,.0f}'

    out = {}
    for party in parties or []:
        ptype = (getattr(party, 'party_type', '') or '').strip().lower()
        key = party_name_key(party.name)
        text = None
        projects = {}
        stages = {}
        if ptype == 'worker' and key in worker_pay:
            text = _fmt('Payable', worker_pay[key])
        elif ptype == 'staff' and key in staff_pay:
            text = _fmt('Pending', staff_pay[key])
        elif ptype == 'supplier' and key in supplier_pay:
            text = _fmt('Payable', supplier_pay[key])
        elif ptype == 'subcontractor' and key in sub_agg:
            agg = sub_agg[key]
            text = _fmt('Pending', agg['total'])
            projects = {str(k): _fmt('Pending', v) for k, v in agg['projects'].items()}
            stages = {str(k): _fmt('Pending', v) for k, v in agg['stages'].items()}
        if text is not None:
            out[int(party.id)] = {'text': text, 'projects': projects, 'stages': stages}
    return out


def subcontractor_party_assignments(parties):
    """``{party_id: {'stage_ids': [...], 'project_ids': [...]}}`` for the picker.

    A subcontractor party is the directory face of one or more Subcontractor
    master rows (the sync files masters by name), and each master row is an
    assignment to a project/stage — recorded either on the row itself
    (``stage_id``) or back-referenced from the stage
    (``Stage.assigned_subcontractor_id``).  The entry form uses this map to
    offer only the subcontractors actually assigned to the project/stage
    chosen for a payment, instead of every subcontractor on the books.
    """
    from hdc.services.parties import party_name_key

    wanted = {}
    for party in parties or []:
        if (getattr(party, 'party_type', '') or '').strip().lower() == 'subcontractor':
            wanted.setdefault(party_name_key(party.name), []).append(int(party.id))
    if not wanted:
        return {}

    scope = {}

    def _add(party_id, stage_id=None, project_id=None):
        entry = scope.setdefault(party_id, {'stage_ids': set(), 'project_ids': set()})
        if stage_id:
            entry['stage_ids'].add(int(stage_id))
        if project_id:
            entry['project_ids'].add(int(project_id))

    for name, project_id, stage_id, stage_project_id in (
            db.session.query(Subcontractor.name, Subcontractor.project_id,
                             Subcontractor.stage_id, Stage.project_id)
            .outerjoin(Stage, Stage.id == Subcontractor.stage_id).all()):
        for party_id in wanted.get(party_name_key(name), ()):
            _add(party_id, stage_id, project_id or stage_project_id)
    for stage_id, project_id, name in (
            db.session.query(Stage.id, Stage.project_id, Subcontractor.name)
            .join(Subcontractor,
                  Subcontractor.id == Stage.assigned_subcontractor_id).all()):
        for party_id in wanted.get(party_name_key(name), ()):
            _add(party_id, stage_id, project_id)
    return {party_id: {'stage_ids': sorted(v['stage_ids']),
                       'project_ids': sorted(v['project_ids'])}
            for party_id, v in scope.items()
            if v['stage_ids'] or v['project_ids']}


def entry_form_context(form_values=None, error=None):
    """The template data the New Transaction form renders from.

    Both entry surfaces (``/hdc/accounts/new-transaction`` and the register's
    entry card) build their context here so the two can never drift into
    showing different accounts, categories or options.  It lives in this module
    rather than in a route because a route module may not import another route
    module (see ``scripts/check_layers.py``).

    ``form_values`` is a submitted-but-rejected form being replayed, so the user
    gets their numbers back next to the error instead of an empty form.
    """
    values = dict(form_values or {})
    today = _pkt_today().isoformat()
    category_id = _payload_int(values, 'category_id')
    selected_item_ids = _selected_subcategory_ids(category_id, values)
    selected_subcategory_id = (_payload_int(values, 'subcategory_id') or
                               (selected_item_ids[0] if selected_item_ids else None))
    selection = resolve_entry_selection(
        direction=values.get('direction'),
        account_id=_payload_int(values, 'account_id'),
        destination_account_id=_payload_int(values, 'destination_account_id'),
        category_id=category_id,
        subcategory_id=selected_subcategory_id,
        project_id=_payload_int(values, 'project_id'),
        stage_id=_payload_int(values, 'stage_id'),
    )
    selection['subcategory_ids'] = selected_item_ids
    item_ids = _form_list(values, 'subcategory_ids')
    if not item_ids and values.get('subcategory_id'):
        item_ids = [str(values['subcategory_id'])]
    material_rows = [
        dict(zip(('subcategory_id', 'quantity', 'unit', 'unit_price', 'specification'), row))
        for row in zip_longest(item_ids, *[_form_list(values, name)
                                           for name in ENTRY_FORM_LIST_FIELDS[1:]], fillvalue='')
    ][:MAX_CASH_FLOW_ENTRY_ITEMS]
    _categories = category_options()
    _category_rules = {int(c.id): category_field_rules(c) for c in _categories}
    _parties = _entry_parties()
    _workers = worker_options(include_id=_payload_int(values, 'worker_id'))
    return {
        # A fresh key per render: the engine turns the second post of the same
        # key into a no-op, so a double-click can never post the money twice.
        'form_token': secrets.token_hex(16),
        'txn_values': values,
        'txn_error': error or '',
        'txn_selection': selection,
        'txn_material_rows': material_rows or [{}],
        'txn_date_value': values.get('date') or today,
        'txn_today': today,
        # The pickers' vocabulary.  Everything comes from the register tables —
        # the form never hard-codes a category, subcategory or party type.
        'accounts': money_accounts(),
        'categories': _categories,
        # Which fields each category needs (party / project: none | optional |
        # required, plus the party types it is for).  The template renders them
        # as data attributes and the script reveals fields from them, so the
        # form asks exactly what the selected category justifies.
        'category_rules': _category_rules,
        'parties': _parties,
        # Which project/stage each subcontractor party is assigned to, so the
        # picker can shorten itself to the chosen stage's subcontractors.
        'party_assignments': subcontractor_party_assignments(_parties),
        # Live balances / payables shown next to names in the pickers, so the
        # operator picks the paying account and the amount with eyes open.
        'account_balances': {
            int(a['id']): float(a.get('current_balance') or 0.0)
            for a in _list_accounts_with_balances()
        },
        'party_amounts': _entry_party_amounts(_parties, _workers),
        # The Labour & Wages picker: ACTIVE workers with their current
        # payables, so choosing who is being paid immediately shows what is
        # owed to them.  Suspended workers are not offered at all.
        'txn_workers': _workers,
        # Active projects only: money cannot be booked against a project that
        # is finished or cancelled, and offering them is how it happens by accident.
        'projects': active_projects(),
        'stages': active_project_stages(),
        # {project_id: client name} so the form can show the owner it will use
        # for a project receipt instead of asking the user to retype it.
        'project_clients': project_client_map(),
        'party_type_options': PARTY_TYPES,
    }


def resolve_entry_selection(*, direction, account_id, destination_account_id,
                            category_id, subcategory_id, project_id, stage_id=None):
    """Re-resolve posted ids against the database when re-rendering the form.

    Used by the draft replay so the ``<select>`` the browser is handed already
    highlights what the user picked, even when the pick is what got the post
    rejected (an id that no longer resolves simply renders unselected).
    """
    cat = db.session.get(CashFlowCategory, int(category_id)) if category_id else None
    sub = db.session.get(CashFlowSubcategory, int(subcategory_id)) if subcategory_id else None
    if cat is not None and sub is not None and int(sub.category_id or 0) != int(cat.id):
        sub = None       # stale pairing: never hand it back to the form
    stage = db.session.get(Stage, int(stage_id)) if stage_id else None
    if stage is not None and (not project_id or int(stage.project_id or 0) != int(project_id or 0)):
        stage = None     # a stage of another (or no) project: never hand it back
    return {
        'direction': _cf_normalize_direction(direction) if direction else '',
        'account_id': int(account_id) if account_id else 0,
        'destination_account_id': int(destination_account_id) if destination_account_id else 0,
        'category_id': int(cat.id) if cat is not None else 0,
        'subcategory_id': int(sub.id) if sub is not None else 0,
        'project_id': int(project_id) if project_id else 0,
        'stage_id': int(stage.id) if stage is not None else 0,
    }


# ---------------------------------------------------------------------------
# "+ Add New …" helpers
# ---------------------------------------------------------------------------

def create_money_account(name, *, mode='cash', bank_name=None, account_number=None,
                         opening_balance=0.0):
    """Create a cash / bank account for the ``+ Add New Account`` action.

    Returns ``(row, created)``.  When the name already exists the existing row
    is returned with ``created=False`` — a typo in a modal must never fork a
    treasury account in two, and the caller can simply select what is there.
    """
    nm = (name or '').strip()
    if not nm:
        raise ValueError('Account name is required.')
    if len(nm) > 120:
        raise ValueError('Account name must be 120 characters or fewer.')

    existing = (Account.query
                .filter(Account.is_void == False,  # noqa: E712
                        func.lower(func.trim(Account.name)) == nm.lower())
                .first())
    if existing is not None:
        return existing, False

    raw_mode = (mode or 'cash').strip().lower()
    if raw_mode == 'bank':
        acc_type = 'bank'
    elif raw_mode == 'cash':
        acc_type = 'cash'
    else:
        raise ValueError('Choose whether this is a Cash account or a Bank account.')

    try:
        opening = float(to_minor(opening_balance)) / 100.0
    except Exception as exc:
        raise ValueError('Opening balance must be a valid number.') from exc
    if abs(opening) > 10 ** 12:
        raise ValueError('Opening balance is unrealistically large.')

    row, message = _create_account(
        nm, acc_type,
        opening_balance=opening,
        bank_name=(bank_name or '').strip(),
        account_number=(account_number or '').strip(),
    )
    if row is None:
        raise ValueError(message or 'Unable to create the account.')
    return row, True


def create_cashflow_party(name, *, party_type='other', phone=None):
    """Create a register party for ``+ Add New Party``.  Returns ``(row, created)``."""
    nm = (name or '').strip()
    if not nm:
        raise ValueError('Party name is required.')
    if len(nm) > 160:
        raise ValueError('Party name must be 160 characters or fewer.')
    ptype = (party_type or 'other').strip().lower() or 'other'
    if ptype not in {value for value, _ in PARTY_TYPES}:
        raise ValueError('Choose a valid party type.')
    return save_cf_party(nm, party_type=ptype, phone=(phone or '').strip() or None)


def create_project_quick(name, *, client=None, location=None):
    """Create a project for ``+ Add New Project``.  Returns ``(row, created)``.

    Only the name is required: a project has to exist before money can be booked
    against it, and forcing the full project master (contract type, rates,
    sq-ft) through a transaction modal would defeat the point of a quick add.
    The contract defaults match the rest of the app (``sqft`` / ``Active``) and
    the code comes from the shared ``_next_project_code`` helper, so nothing
    here can collide with the Projects page.
    """
    nm = (name or '').strip()
    if not nm:
        raise ValueError('Project name is required.')
    if len(nm) > 100:
        raise ValueError('Project name must be 100 characters or fewer.')

    existing = (Project.query
                .filter(func.lower(func.trim(Project.name)) == nm.lower())
                .first())
    if existing is not None:
        return existing, False

    row = Project(
        project_code=_next_project_code(),
        name=nm,
        client=(client or '').strip(),
        location=(location or '').strip(),
        total_constructed_sqft=0.0,
        owner_rate_per_sqft=0.0,
        owner_lump_sum=0.0,
        contract_type='sqft',
        status='Active',
    )
    db.session.add(row)
    db.session.flush()
    return row, True
