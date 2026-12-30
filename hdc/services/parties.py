"""Parties directory + per-party financial ledger.

The sidebar Parties module is the counterparty directory
(``hdc_cash_flow_party``).  Money itself lives in the unified ledger
(``hdc_account_txn``) — a payment tagged with a party name is one row, so
the party page and Accounts → All Entries cannot disagree.

This module:

* groups parties into **user-defined** categories stored in
  ``hdc_party_category`` (the six shipped buckets are seeded rows, not code —
  see :mod:`hdc.services.party_categories`);
* falls back to the legacy ``party_type`` bucket only for a party nobody has
  filed by hand, so an upgraded database keeps the grouping it had;
* batches In / Out / balance per name from the ledger (no N+1);
* builds the chronological party statement (date+time, running balance).
"""

from datetime import datetime

from sqlalchemy import and_, func, or_
from sqlalchemy.orm import joinedload

from hdc.extensions import db
from hdc.models.accounts import AccountTransaction
from hdc.models.cashflow import CashFlowParty
from hdc.models.loans import Loan
from hdc.models.tool_rental import ToolRental
from hdc.models.workforce import LabourLedger, Worker
from hdc.services.cashflow_register import (
    BUCKETED_PARTY_TYPES, CLIENT_PARTY_TYPES, LOAN_PARTY_TYPES, PARTY_TYPES,
    RENTAL_PARTY_TYPES, SUPPLIER_PARTY_TYPES, WORKER_PARTY_TYPES,
    party_type_label,
)
from hdc.services.ledger import _worker_payable_snapshots
from hdc.services.party_categories import (
    category_maps, effective_party_category, list_party_categories,
)
from hdc.utils.dates import _pkt_today
from hdc.utils.normalize import _normalize_name_ci

#: ``(key, label, icon, kpi colour, hint)`` — **legacy** type→bucket map.
#:
#: These are no longer the directory's category list: that is the
#: ``hdc_party_category`` table, seeded from
#: :data:`hdc.services.party_categories.DEFAULT_PARTY_CATEGORIES` and editable
#: on the Parties page.  This tuple survives because ``party_category()`` is
#: the fallback for a party nobody has filed by hand, and because existing
#: ``?category=<key>`` links and saved filters must keep working.
PARTY_CATEGORIES = (
    ('loan', 'Loan Parties', 'fa-money-bill-transfer', 'kpi-blue',
     'Loan Money In / Out in the CF Register offer only these people.'),
    ('rental', 'External Customers', 'fa-screwdriver-wrench', 'kpi-orange',
     'HDC Tools rental customers — an external rental syncs its name here.'),
    ('worker', 'Workers', 'fa-hard-hat', 'kpi-green',
     'Workers synced from the Workers module (advances, payments, tips).'),
    ('client', 'Clients / Owners', 'fa-building', 'kpi-indigo',
     'Project owners and clients — the people whose projects we build.'),
    ('supplier', 'Suppliers / Vendors', 'fa-truck-field', 'kpi-slate',
     'Material, tool and service suppliers we buy from.'),
    ('other', 'Other Parties', 'fa-users', 'kpi-purple',
     'Office staff, subcontractors and everyone else.'),
)

PARTY_CATEGORY_KEYS = tuple(item[0] for item in PARTY_CATEGORIES)


def party_name_key(name):
    """Case-insensitive identity used to match ledger rows to a party."""
    return (_normalize_name_ci(name) or '').lower()


def party_category(party_type):
    """Which filter bucket a ``party_type`` belongs to.

    Clients (project owners) and suppliers used to fall through to ``other``,
    which made their ledger read "Other Parties" even though the badge next to
    it said *Client / Owner* or *Supplier / Vendor*; they now have buckets of
    their own.  Only office staff, subcontractors and untyped names remain in
    the catch-all.
    """
    ptype = (party_type or 'other').strip().lower() or 'other'
    if ptype in LOAN_PARTY_TYPES:
        return 'loan'
    if ptype in RENTAL_PARTY_TYPES:
        return 'rental'
    if ptype in WORKER_PARTY_TYPES:
        return 'worker'
    if ptype in CLIENT_PARTY_TYPES:
        return 'client'
    if ptype in SUPPLIER_PARTY_TYPES:
        return 'supplier'
    return 'other'


def category_label(key):
    """Legacy label for a type-derived bucket key (fallback only)."""
    for item in PARTY_CATEGORIES:
        if item[0] == key:
            return item[1]
    return 'All Parties'


def party_category_key(party, *, by_id=None, by_key=None):
    """The key of the category a party is filed under (``''`` if unfiled).

    An explicit assignment wins; otherwise the party falls back to the
    seeded bucket that matches its ``party_type``.
    """
    cat = effective_party_category(party, by_id=by_id, by_key=by_key)
    return (cat.key or '').strip().lower() if cat is not None else ''


def party_category_name(party, *, by_id=None, by_key=None):
    """Display name for a party's category (used by the ledger header)."""
    cat = effective_party_category(party, by_id=by_id, by_key=by_key)
    return cat.name if cat is not None else 'Uncategorised'


def _category_cards(parties):
    """KPI/filter descriptors built from the **table**, not a constant."""
    cats = list_party_categories()
    by_id, by_key = category_maps()
    counts = {}
    for cat in cats:
        counts[int(cat.id)] = 0
    unfiled = 0
    for party in parties:
        if not party.is_active:
            continue
        cat = effective_party_category(party, by_id=by_id, by_key=by_key)
        if cat is not None:
            counts[int(cat.id)] = counts.get(int(cat.id), 0) + 1
        else:
            unfiled += 1
    cards = []
    for cat in cats:
        cards.append({
            'id': int(cat.id),
            'key': (cat.key or '').strip().lower(),
            'name': cat.name,
            'icon': cat.icon or 'fa-tag',
            'colour': cat.colour or 'kpi-slate',
            'description': cat.description or f'Parties filed under {cat.name}.',
            'count': int(counts.get(int(cat.id), 0)),
            'is_active': bool(cat.is_active),
            # Retired categories stay on the page while they still hold
            # parties, so nobody's filing disappears with the card.
            'visible': bool(cat.is_active) or int(counts.get(int(cat.id), 0)) > 0,
            'in_use': int(counts.get(int(cat.id), 0)) > 0,
        })
    return cards, (by_id, by_key), unfiled


def _txn_direction(tx_type):
    from hdc.services.accounts import _account_tx_direction_for_type
    return _account_tx_direction_for_type(tx_type)


def party_money_by_name():
    """``{name_key: {in, out, count, balance}}`` from non-void ledger rows."""
    name_key = func.lower(func.trim(func.coalesce(AccountTransaction.party_name, '')))
    rows = (db.session.query(
                name_key,
                AccountTransaction.type,
                func.coalesce(func.sum(AccountTransaction.amount), 0.0),
                func.count(AccountTransaction.id))
            .filter(AccountTransaction.is_void == False,  # noqa: E712
                    AccountTransaction.party_name.isnot(None),
                    func.trim(func.coalesce(AccountTransaction.party_name, '')) != '')
            .group_by(name_key, AccountTransaction.type)
            .all())
    out = {}
    for key, tx_type, amount, count in rows:
        if not key:
            continue
        bucket = out.setdefault(key, {'in': 0.0, 'out': 0.0, 'count': 0})
        amt = float(amount or 0.0)
        direction = _txn_direction(tx_type)
        if direction == 'receive':
            bucket['in'] += amt
        elif direction == 'pay':
            bucket['out'] += amt
        bucket['count'] += int(count or 0)
    for bucket in out.values():
        bucket['balance'] = float(bucket['in'] - bucket['out'])
    return out


def _loan_counts():
    rows = (db.session.query(func.lower(func.trim(Loan.party_name)),
                             func.count(Loan.id))
            .filter(Loan.status != 'void')
            .group_by(func.lower(func.trim(Loan.party_name)))
            .all())
    return {key: int(count) for key, count in rows if key}


def _rental_stats():
    rows = (db.session.query(func.lower(func.trim(ToolRental.customer_name)),
                             func.count(ToolRental.id),
                             func.coalesce(func.sum(ToolRental.total_amount), 0.0),
                             func.coalesce(func.sum(ToolRental.total_paid), 0.0),
                             func.coalesce(func.sum(ToolRental.total_discount), 0.0))
            .filter(ToolRental.renter_type == 'external',
                    ToolRental.is_void == False,  # noqa: E712
                    ToolRental.customer_name.isnot(None),
                    func.trim(func.coalesce(ToolRental.customer_name, '')) != '')
            .group_by(func.lower(func.trim(ToolRental.customer_name)))
            .all())
    stats = {}
    for key, count, amount, paid, discount in rows:
        if not key:
            continue
        due = max(0.0, float(amount or 0.0) - float(paid or 0.0) - float(discount or 0.0))
        stats[key] = {'count': int(count), 'paid': float(paid or 0.0), 'due': due}
    return stats


def _worker_stats():
    workers = Worker.query.all()
    if not workers:
        return {}
    by_name = {}
    for worker in workers:
        key = party_name_key(worker.name)
        if key:
            by_name[key] = worker
    snaps = _worker_payable_snapshots([w.id for w in workers])
    rows = (db.session.query(LabourLedger.worker_id,
                             LabourLedger.entry_type,
                             func.coalesce(func.sum(LabourLedger.amount), 0.0))
            .filter(LabourLedger.is_void == False)  # noqa: E712
            .group_by(LabourLedger.worker_id, LabourLedger.entry_type)
            .all())
    counts = {}
    for wid, etype, amount in rows:
        bucket = counts.setdefault(int(wid), {
            'advance': 0.0, 'payment': 0.0, 'tip': 0.0, 'settlement': 0.0})
        key = (etype or '').strip().lower()
        if key in bucket:
            bucket[key] = float(amount or 0.0)
    out = {}
    for key, worker in by_name.items():
        snap = snaps.get(int(worker.id), {})
        money = counts.get(int(worker.id), {})
        out[key] = {
            'worker': worker,
            'advance': float(money.get('advance', 0.0)),
            'payment': float(money.get('payment', 0.0)),
            'tip': float(money.get('tip', 0.0)),
            'settlement': float(money.get('settlement', 0.0)),
            'balance': float(snap.get('balance', 0.0) or 0.0),
        }
    return out


def _project_stats_by_name():
    """``{name_key: {count, projects, contract_value, received, receivable}}``.

    A project that carries a ``client_party_id`` is counted under that party's
    current name — the direct link is authoritative, so a project created from
    a party is still its project after the client text is edited.  Legacy
    projects without the link keep matching by ``Project.client`` exactly as
    before.
    """
    try:
        from hdc.models.projects import Project
        from hdc.services.aggregation import _apply_aggregated_project_costs
    except Exception:
        return {}
    try:
        projects = Project.query.all()
    except Exception:
        return {}
    # Apply aggregated costs once for performance if available
    try:
        _apply_aggregated_project_costs(projects)
    except Exception:
        pass
    # Resolve linked parties in one query instead of one per project.
    linked_ids = {int(p.client_party_id) for p in projects
                  if getattr(p, 'client_party_id', None)}
    party_keys = {}
    if linked_ids:
        try:
            for party_id, name in (db.session.query(CashFlowParty.id, CashFlowParty.name)
                                   .filter(CashFlowParty.id.in_(linked_ids))
                                   .all()):
                party_keys[int(party_id)] = party_name_key(name)
        except Exception:
            party_keys = {}
    stats = {}
    for p in projects:
        key = party_keys.get(int(p.client_party_id)) if getattr(p, 'client_party_id', None) else ''
        if not key:
            raw_client = (getattr(p, 'client', '') or '').strip()
            key = party_name_key(raw_client) if raw_client else ''
        if not key:
            continue
        bucket = stats.setdefault(key, {
            'count': 0,
            'projects': [],
            'contract_value': 0.0,
            'received': 0.0,
            'receivable': 0.0,
        })
        bucket['count'] += 1
        bucket['projects'].append(p)
        try:
            bucket['contract_value'] += float(getattr(p, 'owner_contract_value', 0.0) or 0.0)
        except Exception:
            pass
        try:
            bucket['received'] += float(getattr(p, 'total_received', 0.0) or 0.0)
        except Exception:
            pass
        try:
            bucket['receivable'] += float(getattr(p, 'remaining_receivable', 0.0) or 0.0)
        except Exception:
            pass
    return stats


def sync_project_clients_as_parties(*, reactivate=False):
    """File every Project.client in the Parties directory as a ``client`` party.

    Mirrors ``sync_workers_as_parties``: idempotent, non-destructive, reviving
    hidden rows.  A project client is the person who owes us for a project, so
    they belong in the same directory as lenders, suppliers and workers.

    Returns ``(created, reactivated, total_clients, linked_projects)`` where
    ``linked_projects`` counts the legacy rows that gained their direct
    ``client_party_id`` pointer in this pass.
    """
    try:
        from hdc.models.projects import Project
    except Exception:
        return 0, 0, 0, 0

    try:
        projects = Project.query.all()
    except Exception:
        return 0, 0, 0, 0

    # One pass: first spelling seen per client key, and the projects per key
    # (for the project count and the latest phone).
    seen_keys = {}
    grouped = {}
    for p in projects:
        raw = (getattr(p, 'client', '') or '').strip()
        k = party_name_key(raw) if raw else ''
        if not k:
            continue
        seen_keys.setdefault(k, raw)
        grouped.setdefault(k, []).append(p)

    created = 0
    reactivated = 0
    linked = 0

    # Now ensure each distinct client name exists as a party — batched
    # (one name-map query for all clients instead of 2-3 queries per client;
    # this sync runs on every Parties page load).
    from hdc.services.cashflow_register import _ensure_parties_bulk
    ordered = list(seen_keys.items())
    specs = []
    phones = []
    for key, nm in ordered:
        # Find latest phone for this client
        latest_phone = None
        for pr in reversed(grouped.get(key, [])):
            ph = (getattr(pr, 'client_phone', '') or '').strip()
            if ph:
                latest_phone = ph[:40]
                break
        phones.append(latest_phone)
        specs.append({
            'name': nm,
            'party_type': 'client',
            'phone': latest_phone,
            'note': f"Client / Owner — {len(grouped.get(key, []))} project(s)",
        })
    results = _ensure_parties_bulk(specs, reactivate=reactivate)
    for (key, _nm), latest_phone, (_party, is_new, was_hidden) in zip(ordered, phones, results):
        if _party is None:
            continue
        try:
            # Enrich phone if missing
            if not is_new and latest_phone and not (_party.phone or '').strip():
                _party.phone = latest_phone
            # Backfill the direct link for projects that only matched by name.
            # A project explicitly linked to another party is never re-pointed.
            for pr in grouped.get(key, []):
                if not getattr(pr, 'client_party_id', None):
                    pr.client_party_id = int(_party.id)
                    linked += 1
            if is_new:
                created += 1
            elif was_hidden and reactivate:
                reactivated += 1
        except Exception:
            continue

    return created, reactivated, len(seen_keys), linked


def _sync_named_masters(rows, party_type, *, note_of=None, reactivate=False):
    """File master rows into the directory as ``party_type`` parties (batched).

    Shared core of the supplier / subcontractor / staff syncs below; mirrors
    :func:`sync_workers_as_parties` semantics: idempotent, never reclassifies
    a specifically-typed party, and a hidden party stays hidden unless
    ``reactivate`` is set (an operator's Deactivate must stick).
    """
    from hdc.services.cashflow_register import _ensure_parties_bulk

    specs = []
    for row in rows or []:
        nm = (getattr(row, 'name', '') or '').strip()
        if not nm:
            continue
        note = note_of(row) if note_of else None
        specs.append({
            'name': nm,
            'party_type': party_type,
            'phone': (getattr(row, 'phone', '') or '').strip() or None,
            'note': note[:300] if note else None,
        })
    created = 0
    reactivated = 0
    for _party, is_new, was_hidden in _ensure_parties_bulk(specs, reactivate=reactivate):
        if is_new:
            created += 1
        elif was_hidden and reactivate:
            reactivated += 1
    return created, reactivated, len(rows or [])


def sync_suppliers_as_parties(*, reactivate=False):
    """File every live Supplier in the Parties directory as a ``supplier`` party.

    Suppliers were seeded into the directory only once (when it was empty);
    a supplier created later in Materials never appeared in Parties, so the
    directory's Suppliers bucket silently missed people the business buys
    from.  Archived (void) suppliers are left out.
    """
    from hdc.models.materials import Supplier
    rows = (Supplier.query.filter(Supplier.is_void == False)  # noqa: E712
            .order_by(Supplier.name.asc()).all())
    return _sync_named_masters(
        rows, 'supplier',
        note_of=lambda s: (f'Supplier — {s.address}'
                           if (getattr(s, 'address', '') or '').strip() else 'Supplier'))


def sync_subcontractors_as_parties(*, reactivate=False):
    """File every Subcontractor in the Parties directory as a ``subcontractor`` party."""
    from hdc.models.subcontract import Subcontractor
    rows = Subcontractor.query.order_by(Subcontractor.name.asc()).all()
    return _sync_named_masters(
        rows, 'subcontractor',
        note_of=lambda s: (f'Subcontractor — {s.work_type}'
                           if (getattr(s, 'work_type', '') or '').strip()
                           else 'Subcontractor'))


def sync_staff_as_parties(*, reactivate=False):
    """File every OfficeStaff member in the Parties directory as a ``staff`` party."""
    from hdc.models.office import OfficeStaff
    rows = OfficeStaff.query.order_by(OfficeStaff.name.asc()).all()
    return _sync_named_masters(
        rows, 'staff',
        note_of=lambda s: (f'Office staff — {s.role_type}'
                           if (getattr(s, 'role_type', '') or '').strip()
                           else 'Office staff'))


def _parties_sync_probe():
    """``{key: (missing_names, distinct_names, master_rows)}`` anti-join probe.

    The directory sync matches people by normalized name across all party
    types, so "nothing to file" is exactly "no master name is absent from
    the directory".  Five LEFT JOIN ... IS NULL counts answer that without
    loading every master row into Python (the steady-state cost that made
    the Parties page and the money pickers slow on the production server).
    SQL ``lower(trim(...))`` vs Python's whitespace-collapsing
    normalization can only disagree by reporting a name *missing* -- which
    safely falls back to the full sync.
    """
    from hdc.models.materials import Supplier
    from hdc.models.office import OfficeStaff
    from hdc.models.projects import Project
    from hdc.models.subcontract import Subcontractor
    from hdc.models.workforce import Worker

    def _probe(model, name_col, filters=()):
        name_key = func.lower(func.trim(name_col))
        masters = (db.session.query(name_key.label('n'))
                   .filter(*filters, name_col.isnot(None), func.trim(name_col) != '')
                   .distinct().subquery())
        missing = int(db.session.query(func.count(masters.c.n))
                      .outerjoin(CashFlowParty,
                                 func.lower(func.trim(CashFlowParty.name)) == masters.c.n)
                      .filter(CashFlowParty.id.is_(None))
                      .scalar() or 0)
        distinct = int(db.session.query(func.count())
                       .select_from(masters).scalar() or 0)
        rows = int(db.session.query(func.count(model.id))
                   .filter(*filters).scalar() or 0)
        return missing, distinct, rows

    return {
        'workers': _probe(Worker, Worker.name),
        'clients': _probe(Project, Project.client),
        'suppliers': _probe(Supplier, Supplier.name, (Supplier.is_void == False,)),  # noqa: E712
        'subcontractors': _probe(Subcontractor, Subcontractor.name),
        'staff': _probe(OfficeStaff, OfficeStaff.name),
    }


def sync_all_master_parties():
    """File **every** master person into the Parties directory, in one pass.

    Workers and project clients already synced on every Parties page load;
    suppliers, subcontractors and office staff only arrived via the one-time
    seed, so people created in Materials / Subcontractors / Office were
    invisible in Parties (and therefore unpickable in Accounts) until
    someone re-created them by hand.  This is the single "everyone is in the
    directory" pass the Parties page, the seed and the Accounts party picker
    all share.  Idempotent and non-destructive — safe on every page load.
    Returns per-source ``(created, reactivated, total[, linked])`` tuples.

    Steady state (every master name already filed) is detected with a cheap
    anti-join probe (:func:`_parties_sync_probe`) and skips the five
    full-table syncs entirely -- scanning thousands of masters in Python on
    every picker/page render was timing pages out (500).  The probe matches
    the syncs' create-by-name semantics, so a genuinely new person (new
    distinct name in any master table) still triggers the full sync on the
    next render; only a same-count rename/swap waits for the next divergence
    (the manual Add Party path covers that case immediately).
    """
    probes = _parties_sync_probe()
    if all(missing == 0 for missing, _distinct, _rows in probes.values()):
        return {
            'workers': (0, 0, probes['workers'][2]),
            'clients': (0, 0, probes['clients'][1], 0),
            'suppliers': (0, 0, probes['suppliers'][2]),
            'subcontractors': (0, 0, probes['subcontractors'][2]),
            'staff': (0, 0, probes['staff'][2]),
        }
    from hdc.services.cashflow_register import sync_workers_as_parties
    return {
        'workers': sync_workers_as_parties(),
        'clients': sync_project_clients_as_parties(),
        'suppliers': sync_suppliers_as_parties(),
        'subcontractors': sync_subcontractors_as_parties(),
        'staff': sync_staff_as_parties(),
    }


def ensure_master_for_party(party):
    """Create the operational master a party needs for its type, if missing.

    The reverse direction of the master syncs: a person created in the
    Parties section as a *Supplier* should be immediately purchasable, a
    *Subcontractor* payable as one, and *Office Staff* salary-able — without
    re-creating them in those sections.  So filing a party with one of those
    types also files the matching master (name + phone; office staff get the
    next staff code), unless a live master with the same name already exists.

    Returns a short label (``'Supplier'`` / ``'Subcontractor'`` /
    ``'Office staff'``) when a master was created, else ``None``.  Best
    effort inside a savepoint: a master hiccup never loses the party itself
    (the directory syncs remain the safety net).
    """
    ptype = (getattr(party, 'party_type', '') or '').strip().lower()
    nm = (getattr(party, 'name', '') or '').strip()
    if not nm or ptype not in ('supplier', 'subcontractor', 'staff'):
        return None
    key = nm.lower()
    phone = ((getattr(party, 'phone', '') or '').strip() or None)
    try:
        with db.session.begin_nested():
            if ptype == 'supplier':
                from hdc.models.materials import Supplier
                exists = (Supplier.query
                          .filter(func.lower(func.trim(Supplier.name)) == key,
                                  Supplier.is_void == False)  # noqa: E712
                          .first())
                if exists:
                    return None
                db.session.add(Supplier(name=nm[:120], phone=(phone or '')[:30] or None,
                                        status='active', is_void=False))
                db.session.flush()
                return 'Supplier'
            if ptype == 'subcontractor':
                from hdc.models.subcontract import Subcontractor
                exists = (Subcontractor.query
                          .filter(func.lower(func.trim(Subcontractor.name)) == key)
                          .first())
                if exists:
                    return None
                db.session.add(Subcontractor(name=nm[:255],
                                             phone=(phone or '')[:30] or None))
                db.session.flush()
                return 'Subcontractor'
            # office staff
            from hdc.models.office import OfficeStaff
            from hdc.services.lookups import _next_office_staff_code
            exists = (OfficeStaff.query
                      .filter(func.lower(func.trim(OfficeStaff.name)) == key)
                      .first())
            if exists:
                return None
            db.session.add(OfficeStaff(
                staff_code=_next_office_staff_code(), name=nm[:100],
                phone=(phone or '')[:30] or None, monthly_salary=0.0,
                active_status=True))
            db.session.flush()
            return 'Office staff'
    except Exception:
        return None


def projects_for_party(party):
    """Projects owned by ``party`` — direct link first, name match for old rows.

    ``Project.client_party_id`` is the exact link written when a project is
    created from the party (or backfilled by the directory sync).  Legacy
    projects have no link, so the case-insensitive name match is kept as the
    fallback — the two are OR-ed and a project appears once even if both hit.
    """
    if party is None:
        return []
    from hdc.models.projects import Project
    key = party_name_key(party.name)
    conditions = []
    if getattr(party, 'id', None):
        conditions.append(Project.client_party_id == int(party.id))
    if key:
        conditions.append(
            func.lower(func.trim(func.coalesce(Project.client, ''))) == key)
    if not conditions:
        return []
    try:
        rows = (Project.query
                .filter(or_(*conditions))
                .order_by(Project.created_at.desc(), Project.id.desc())
                .all())
        # Apply aggregated costs if possible for totals
        try:
            from hdc.services.aggregation import _apply_aggregated_project_costs
            _apply_aggregated_project_costs(rows)
        except Exception:
            pass
        return rows
    except Exception:
        return []


def party_by_name(name, *, active_first=True):
    """The Parties row for ``name`` (case-insensitive), or ``None``."""
    key = party_name_key(name)
    if not key:
        return None
    q = CashFlowParty.query.filter(
        func.lower(func.trim(CashFlowParty.name)) == key)
    if active_first:
        q = q.order_by(CashFlowParty.is_active.desc(), CashFlowParty.id.asc())
    return q.first()


def party_for_project(project):
    """The Party behind a project's client: direct link first, then name.

    Used by the project pages so a project created from a party keeps pointing
    at that exact ledger even if its ``client`` text was edited afterwards.
    """
    if project is None:
        return None
    party_id = getattr(project, 'client_party_id', None)
    if party_id:
        row = db.session.get(CashFlowParty, int(party_id))
        if row is not None:
            return row
    return party_by_name(getattr(project, 'client', '') or '')


def link_project_to_party(project, party):
    """Point ``project`` at ``party`` and make the party name the display name.

    Keeps ``Project.client`` (what receipts, reports and the owner-receipt
    engine read) in step with the party the project was created from.
    """
    if project is None or party is None:
        return project
    project.client_party_id = int(party.id)
    name = (party.name or '').strip()
    if name:
        project.client = name[:100]
    return project


def suspended_worker_name_keys():
    """``party_name_key`` of every suspended worker.

    Payment pickers exclude these names even where a worker is offered as
    a free-text party: a suspended worker must never be pickable for a
    payment, whichever field would carry the name.
    """
    from hdc.models.workforce import Worker
    return {party_name_key(w.name)
            for w in Worker.query.filter(Worker.active_status == False).all()}  # noqa: E712


def known_party_names():
    """Distinct party names for combo suggestions (add form / entries filter)."""
    names = []
    seen = set()
    # Column-only query: the directory can hold thousands of parties and
    # only their names are read here.
    for (raw_name,) in (db.session.query(CashFlowParty.name)
                        .order_by(CashFlowParty.name.asc()).all()):
        name = _normalize_name_ci(raw_name)
        key = name.lower()
        if name and key not in seen:
            seen.add(key)
            names.append(name)
    return names


def known_client_party_names():
    """Distinct client party names for project forms — searchable combo."""
    names = []
    seen = set()
    q = (db.session.query(CashFlowParty.name)
         .filter(func.lower(CashFlowParty.party_type) == 'client')
         .order_by(CashFlowParty.name.asc()).all())
    for (raw_name,) in q:
        name = _normalize_name_ci(raw_name)
        key = name.lower()
        if name and key not in seen:
            seen.add(key)
            names.append(name)
    # Also include any project.client that hasn't been synced yet.  Only the
    # distinct names are loaded, not every project row.
    try:
        from hdc.models.projects import Project
        for (client,) in (db.session.query(Project.client)
                          .filter(Project.client.isnot(None))
                          .distinct().all()):
            raw = _normalize_name_ci(client or '')
            k = raw.lower()
            if raw and k not in seen:
                seen.add(k)
                names.append(raw)
    except Exception:
        pass
    return sorted(names, key=lambda s: s.lower())


def party_combo_options(parties=None, category=''):
    """``(id, label)`` pairs for the directory name combo.

    Filtering follows the same rule as the table: explicit category first,
    then the type-derived fallback.
    """
    rows = parties if parties is not None else (
        CashFlowParty.query.order_by(CashFlowParty.name.asc()).all())
    cat = (category or '').strip().lower()
    by_id, by_key = category_maps()
    options = []
    for party in rows:
        if cat and party_category_key(party, by_id=by_id, by_key=by_key) != cat:
            continue
        label = f'{party.name} ({party_type_label(party.party_type)})'
        if not party.is_active:
            label += ' — hidden'
        options.append((party.id, label))
    return options


def party_id_by_name():
    """``{name_key: party_id}`` — first active match wins."""
    mapping = {}
    parties = (CashFlowParty.query
               .order_by(CashFlowParty.is_active.desc(), CashFlowParty.id.asc())
               .all())
    for party in parties:
        key = party_name_key(party.name)
        if key and key not in mapping:
            mapping[key] = int(party.id)
    return mapping


def build_party_directory(*, search='', category='', party_id=None, status='', row_limit=250):
    """Assemble the ledger-style directory rows + category KPI cards.

    Categories come from ``hdc_party_category`` — a category created on the
    page is a filter and a KPI card on the very next render, with no code
    change.  ``?category=`` values are the category's stable ``key`` (the
    six seeded buckets kept their old keys).
    """
    search = (search or '').strip()
    needle = search.lower()
    category = (category or '').strip().lower()
    status = (status or '').strip().lower()
    try:
        party_id = int(party_id or 0) or None
    except (TypeError, ValueError):
        party_id = None

    parties = CashFlowParty.query.order_by(CashFlowParty.name.asc()).all()
    money = party_money_by_name()
    loan_counts = _loan_counts()
    rental_stats = _rental_stats()
    worker_stats = _worker_stats()
    project_stats = _project_stats_by_name()

    cards, (by_id, by_key), unfiled = _category_cards(parties)
    known_keys = {card['key'] for card in cards}
    if category and category not in known_keys and category != 'uncategorised':
        category = ''  # stale bookmark → show everything rather than nothing

    counts = {card['key']: card['count'] for card in cards}
    counts.update({
        'active_total': sum(1 for p in parties if p.is_active),
        'all': len(parties),
        'hidden': sum(1 for p in parties if not p.is_active),
        'uncategorised': unfiled,
    })

    rows = []
    matched = 0
    for party in parties:
        cat = effective_party_category(party, by_id=by_id, by_key=by_key)
        cat_key = (cat.key or '').strip().lower() if cat is not None else 'uncategorised'
        cat_name = cat.name if cat is not None else 'Uncategorised'
        if category and cat_key != category:
            continue
        if party_id and int(party.id) != int(party_id):
            continue
        if status == 'active' and not party.is_active:
            continue
        if status == 'hidden' and party.is_active:
            continue
        if needle:
            hay = ' '.join([
                party.name or '', party.phone or '', party.note or '',
                party_type_label(party.party_type), cat_key, cat_name,
            ]).lower()
            if needle not in hay:
                continue
        matched += 1
        # Rendering is capped: a directory of thousands of parties made one
        # multi-megabyte page that timed out (500) on the production server.
        # Counts/KPI cards above still cover everyone; the template says
        # when the list was cut and the search box narrows it.
        if row_limit and len(rows) >= int(row_limit):
            continue
        key = party_name_key(party.name)
        cash = money.get(key, {'in': 0.0, 'out': 0.0, 'count': 0, 'balance': 0.0})
        rent = rental_stats.get(key, {'count': 0, 'paid': 0.0, 'due': 0.0})
        proj = project_stats.get(key, {'count': 0, 'projects': [], 'contract_value': 0.0, 'received': 0.0, 'receivable': 0.0})
        rows.append({
            'party': party,
            'category': cat_key,
            'category_id': int(cat.id) if cat is not None else None,
            'category_label': cat_name,
            'category_obj': cat,
            'category_is_auto': party.category_auto is not False,
            'type_label': party_type_label(party.party_type),
            'money_in': float(cash.get('in') or 0.0),
            'money_out': float(cash.get('out') or 0.0),
            'balance': float(cash.get('balance') or 0.0),
            'entries': int(cash.get('count') or 0),
            'loans': loan_counts.get(key, 0),
            'rentals': rent.get('count') or 0,
            'rental_due': float(rent.get('due') or 0.0),
            'worker': worker_stats.get(key),
            'projects_count': int(proj.get('count') or 0),
            'projects': proj.get('projects') or [],
            'projects_contract': float(proj.get('contract_value') or 0.0),
            'projects_received': float(proj.get('received') or 0.0),
            'projects_receivable': float(proj.get('receivable') or 0.0),
        })

    return {
        'rows': rows,
        'rows_matched': matched,
        'rows_truncated': matched > len(rows),
        'counts': counts,
        'categories': cards,
        'parties': parties,
        'party_options': party_combo_options(parties, category=category),
        'name_options': known_party_names(),
        'client_name_options': known_client_party_names(),
        'project_stats': project_stats,
        'worker_total': Worker.query.count(),
        'total_project_clients': len(project_stats),
    }


def party_ledger(party, *, include_void=False):
    """Chronological statement for one party, sourced from ``hdc_account_txn``.

    For a project owner, this is now the *unified* owner ledger:
    - All ledger postings where party_name matches (owner receipts, rent receipts, loan movements, etc.)
    - Projects owned (direct client_party_id link, or Project.client name for legacy rows)
    - External tool rentals where customer_name == party name
    - Internal tool rentals for projects owned by this party (company using tools on their sites)
    - Loans where party_name == party name (open + closed)
    - Supplier / purchase history if party is supplier (optional)
    So you can answer "does this owner have any rent payment?" in one page.
    """
    from hdc.services.accounts import _account_reference_batches, _account_reference_links

    from hdc.models.projects import Project
    key = party_name_key(party.name)
    # A project receipt belongs to this owner when the project is linked to
    # their party row or, for legacy rows, when the client name matches.
    project_owner_match = [
        func.lower(func.trim(func.coalesce(Project.client, ''))) == key]
    if getattr(party, 'id', None):
        project_owner_match.append(Project.client_party_id == int(party.id))
    q = (AccountTransaction.query
         .options(joinedload(AccountTransaction.from_account),
                  joinedload(AccountTransaction.to_account),
                  joinedload(AccountTransaction.project),
                  joinedload(AccountTransaction.stage))
         .filter(or_(
             func.lower(func.trim(func.coalesce(AccountTransaction.party_name, ''))) == key,
             and_(
                 AccountTransaction.type == 'project_income',
                 AccountTransaction.project.has(or_(*project_owner_match)),
                 AccountTransaction.project_id != None,
             )
         )))
    if not include_void:
        q = q.filter(AccountTransaction.is_void == False)  # noqa: E712
    txns = q.all()
    txns.sort(key=lambda row: (
        row.date or _pkt_today(),
        row.created_at or datetime.min,
        int(row.id or 0),
    ))

    running = 0.0
    total_in = 0.0
    total_out = 0.0
    rows = []
    _ref_labels, _ref_party_ids = _account_reference_batches(txns)
    for txn in txns:
        amount = float(txn.amount or 0.0)
        direction = _txn_direction(txn.type)
        is_void = bool(txn.is_void)
        money_in = amount if direction == 'receive' and not is_void else 0.0
        money_out = amount if direction == 'pay' and not is_void else 0.0
        if not is_void:
            running += money_in - money_out
            total_in += money_in
            total_out += money_out
        ts = (txn.created_at
              or datetime.combine((txn.date or _pkt_today()), datetime.min.time()))
        from_name = (txn.from_account.name if getattr(txn, 'from_account', None)
                     else (f'Account #{txn.from_account_id}' if txn.from_account_id else ''))
        to_name = (txn.to_account.name if getattr(txn, 'to_account', None)
                   else (txn.party_name or '').strip() or 'Off-ledger')
        rows.append({
            'id': int(txn.id),
            'txn': txn,
            'timestamp': ts,
            'tx_type': str(txn.type or '').replace('_', ' ').title(),
            'type_raw': txn.type or '',
            'direction': direction,
            'flow': f'{from_name} → {to_name}'.strip(' →'),
            'note': txn.note or '',
            'reference_id': txn.reference_id or '',
            'amount': amount,
            'money_in': money_in,
            'money_out': money_out,
            'running_balance': float(running),
            'is_void': is_void,
            'references': _account_reference_links(txn, labels=_ref_labels, party_ids=_ref_party_ids),
        })

    key = party_name_key(party.name)
    worker = _worker_stats().get(key)
    rent = _rental_stats().get(key, {'count': 0, 'due': 0.0, 'paid': 0.0})
    proj_stats = _project_stats_by_name().get(key, {'count': 0, 'projects': [], 'contract_value': 0.0, 'received': 0.0, 'receivable': 0.0})
    try:
        party_projects = projects_for_party(party)
    except Exception:
        party_projects = proj_stats.get('projects') or []

    # ── Detailed rentals for this party ──────────────────────────────────
    rentals_external = []
    rentals_internal = []
    rentals_all = []
    try:
        # External: customer_name matches
        rentals_external = (ToolRental.query
                            .filter(func.lower(func.trim(func.coalesce(ToolRental.customer_name, ''))) == key)
                            .order_by(ToolRental.rental_date.desc(), ToolRental.id.desc())
                            .all())
        # Internal: rentals for projects owned by this party
        project_ids = [int(p.id) for p in (party_projects or []) if getattr(p, 'id', None)]
        if project_ids:
            rentals_internal = (ToolRental.query
                                .filter(ToolRental.project_id.in_(project_ids))
                                .order_by(ToolRental.rental_date.desc(), ToolRental.id.desc())
                                .all())
        # Combine unique
        seen_rental_ids = set()
        for r in (rentals_external + rentals_internal):
            if int(r.id) not in seen_rental_ids:
                rentals_all.append(r)
                seen_rental_ids.add(int(r.id))
        rentals_all.sort(key=lambda r: (r.rental_date or _pkt_today(), r.id), reverse=True)
    except Exception:
        rentals_external = []
        rentals_internal = []
        rentals_all = []

    # ── Detailed loans for this party ────────────────────────────────────
    loans_all = []
    loans_open = []
    loans_closed = []
    try:
        loans_all = (Loan.query
                     .filter(func.lower(func.trim(Loan.party_name)) == key)
                     .order_by(Loan.created_at.desc(), Loan.id.desc())
                     .all())
        loans_open = [ln for ln in loans_all if (ln.status or '').lower() == 'open']
        loans_closed = [ln for ln in loans_all if (ln.status or '').lower() != 'open']
    except Exception:
        loans_all = []
        loans_open = []
        loans_closed = []

    open_loans = loans_open
    loan_outstanding = sum(float(loan.outstanding_minor or 0) / 100.0
                           for loan in open_loans)

    # ── Supplier stats if party is supplier (optional) ───────────────────
    supplier_stats = None
    try:
        from hdc.models.materials import Supplier
        sup = (Supplier.query
               .filter(func.lower(func.trim(Supplier.name)) == key)
               .first())
        if sup:
            supplier_stats = sup
    except Exception:
        supplier_stats = None

    return {
        'rows': rows,
        'total_in': float(total_in),
        'total_out': float(total_out),
        'balance': float(total_in - total_out),
        'entry_count': len([row for row in rows if not row['is_void']]),
        'worker': worker,
        'rentals': rent.get('count') or len(rentals_external) or 0,
        'rental_due': float(rent.get('due') or 0.0),
        'rentals_external': rentals_external,
        'rentals_internal': rentals_internal,
        'rentals_all': rentals_all,
        'rentals_count': len(rentals_all),
        'loan_outstanding': float(loan_outstanding),
        'open_loans': len(open_loans),
        'loans_all': loans_all,
        'loans_open': loans_open,
        'loans_closed': loans_closed,
        'loans_count': len(loans_all),
        'projects': party_projects,
        'projects_count': int(proj_stats.get('count') or len(party_projects) or 0),
        'projects_contract': float(proj_stats.get('contract_value') or 0.0),
        'projects_received': float(proj_stats.get('received') or 0.0),
        'projects_receivable': float(proj_stats.get('receivable') or 0.0),
        'supplier': supplier_stats,
    }


def type_choice_groups():
    """Add-party <optgroup> structure used by the directory form.

    The optgroups mirror the KPI/filter buckets: every type with a bucket of
    its own is offered under that bucket's name, so choosing "Client / Owner"
    here is what files the party under *Clients / Owners* on the directory.
    """
    return [
        ('loan', 'Loan Parties',
         [(value, label) for value, label in PARTY_TYPES if value in LOAN_PARTY_TYPES]),
        ('rental', 'External Customers (HDC Tools)',
         [(value, label) for value, label in PARTY_TYPES if value in RENTAL_PARTY_TYPES]),
        ('worker', 'Workers',
         [(value, label) for value, label in PARTY_TYPES if value in WORKER_PARTY_TYPES]),
        ('client', 'Clients / Owners',
         [(value, label) for value, label in PARTY_TYPES if value in CLIENT_PARTY_TYPES]),
        ('supplier', 'Suppliers / Vendors',
         [(value, label) for value, label in PARTY_TYPES if value in SUPPLIER_PARTY_TYPES]),
        ('other', 'Other Parties',
         [(value, label) for value, label in PARTY_TYPES
          if value not in BUCKETED_PARTY_TYPES]),
    ]


def rename_owner_client(project, old_client, new_client):
    """Carry an owner's rename through the owner-linked ledger rows (F8).

    Re-points the ``party_name`` of this project's owner rows (owner receipts
    and own-site tool-rental money) from the old client name to the new one,
    so the owner's statement keeps its history under the current name.  Only
    those rows change: amounts, dates, accounts and other parties are left
    alone.  The old client party is deactivated (not deleted) when no other
    project still uses that name.  Returns the number of ledger rows re-filed.
    """
    from sqlalchemy import or_
    from hdc.models.projects import Project
    old_key = party_name_key(old_client)
    new_name = (new_client or '').strip()[:120]
    if not old_key or not new_name or old_key == party_name_key(new_name):
        return 0
    rows = (AccountTransaction.query
            .filter(AccountTransaction.project_id == int(project.id),
                    func.lower(func.trim(func.coalesce(AccountTransaction.party_name, ''))) == old_key,
                    or_(AccountTransaction.type == 'project_income',
                        AccountTransaction.related_entity_type == 'tool_rental'))
            .all())
    for txn in rows:
        txn.party_name = new_name
    still_used = (Project.query
                  .filter(func.lower(func.trim(func.coalesce(Project.client, ''))) == old_key,
                          Project.id != int(project.id))
                  .count())
    if not still_used:
        old_party = (CashFlowParty.query
                     .filter(func.lower(func.trim(CashFlowParty.name)) == old_key,
                             func.lower(CashFlowParty.party_type) == 'client')
                     .first())
        if old_party is not None and old_party.is_active:
            old_party.is_active = False
    return len(rows)
