"""HDC services.cashflow_register — the Cash Flow v2 engine.

Ported from the AMS *accounts + cash flow* model and adapted to HDC.  It adds
the four things AMS has that HDC's accounts layer did not:

1. **A user-facing cash flow register** (``hdc_cash_flow_entry``) with its own
   category / subcategory / party vocabulary, a reference number and a
   description — i.e. the *document*, on top of the ledger *posting*.
2. **Exact money.**  Every amount is stored twice: the legacy ``FLOAT`` column
   and an integer ``*_minor`` paisa mirror that is authoritative for
   arithmetic.  See ``hdc/utils/money.py``.
3. **Immutability.**  A posted entry is never edited or deleted.  *Amend*
   voids the old row and posts a replacement; *void* keeps the row and
   reverses it; *restore* brings a voided row back.  Every state change writes
   an audit row with who / when / why.
4. **Day close / reconciliation.**  Per-account daily positions
   (opening → in → out → expected → counted → difference) with a day lock that
   carries the counted closing forward as the next day's opening.

Balances are **never stored**.  HDC derives them from ``hdc_account_txn``
(``Account.opening_balance`` + incoming − outgoing), so this module only writes
double-entry rows and reads the derived figures back.  A stored balance would
be a second source of truth that can drift away from the ledger; see
``CASHFLOW_MODEL.md``.

Layer: ``services`` — may import models, utils and core.
"""

from __future__ import annotations

import json
import re
import secrets
from decimal import Decimal, InvalidOperation
from datetime import datetime, timedelta

from flask import current_app
from sqlalchemy import and_, case, func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from hdc.extensions import db
from hdc.models.accounts import Account, AccountTransaction
from hdc.models.cashflow import (
    AccountReconciliation,
    CashDayAccountPosition,
    CashDayLock,
    CashFlowCategory,
    CashFlowEntry,
    CashFlowEntryAudit,
    CashFlowEntryItem,
    CashFlowParty,
    CashFlowSubcategory,
)
from hdc.services.party_categories import (
    default_party_category_for_type, ensure_party_has_category,
)
from hdc.utils.dates import _pkt_now_naive, _pkt_today
from hdc.utils.money import from_minor, sync_money_fields, to_minor

__all__ = [
    "CF_DIR_IN",
    "CF_DIR_OUT",
    "CF_DIR_TRANSFER",
    "CF_DIRECTIONS",
    "CF_DIRECTION_LABELS",
    "MAX_CASH_FLOW_ENTRY_ITEMS",
    "SRC_MANUAL",
    "validate_manual_cash_flow",
    "save_manual_cash_flow_entry",
    "amend_manual_cash_flow_entry",
    "void_manual_cash_flow_entry",
    "restore_manual_cash_flow_entry",
    "register_rows",
    "register_row_dicts",
    "register_summary",
    "register_filtered_count",
    "register_summary_for_filters",
    "day_totals",
    "is_day_locked",
    "ensure_cashflow_seed_data",
    "backfill_transaction_minor_units",
    "category_options",
    "subcategory_options",
    "party_options",
    "party_type_label",
    "party_type_options",
    "category_field_rules",
    "category_rules_map",
    "save_cf_party",
    "ensure_party",
    "sync_workers_as_parties",
    "seed_cashflow_party_directory",
    "backfill_amount_minor",
    "save_cf_category",
    "save_cf_subcategory",
    "day_positions",
    "day_lock_state",
    "save_counted_position",
    "lock_cash_day",
    "unlock_cash_day",
    "assert_period_open",
    "reconcile_account",
    "ensure_cashflow_seed_data",
    "PROJECT_EFFECTS",
    "backfill_project_receipt_owner_payments",
]

CF_DIR_IN = 'in'
CF_DIR_OUT = 'out'
CF_DIR_TRANSFER = 'transfer'
CF_DIRECTIONS = (CF_DIR_IN, CF_DIR_OUT, CF_DIR_TRANSFER)

CF_DIRECTION_LABELS = {
    CF_DIR_IN: 'Received',
    CF_DIR_OUT: 'Spent',
    CF_DIR_TRANSFER: 'Transfer',
}

# A single material receipt can describe several material types.  The parent
# cash-flow entry still owns one total amount and one ledger posting.
MAX_CASH_FLOW_ENTRY_ITEMS = 20
_MULTI_ITEM_CATEGORY_NAMES = {'material & purchase', 'material purchase', 'material purchases'}

SRC_MANUAL = 'MANUAL_CASH_FLOW'
SRC_QUICK_ENTRY = 'CASH_FLOW_QUICK_ENTRY'

# Account types that hold real money (cash / bank / company treasury).
_MONEY_ACCOUNT_TYPES = ('company', 'cash', 'bank')

# ---------------------------------------------------------------------------
# party vocabulary — the *criteria* the Party / Person picker is built from
# ---------------------------------------------------------------------------

#: Every ``CashFlowParty.party_type`` the app understands, with the label shown
#: in the pickers.  ``lender`` / ``borrower`` are the loan parties: a lender
#: gives us a loan (we owe them), a borrower takes a loan from us (they owe us).
PARTY_TYPES = (
    ('client', 'Client / Owner'),
    ('supplier', 'Supplier / Vendor'),
    ('worker', 'Worker / Labour'),
    ('staff', 'Office Staff'),
    ('subcontractor', 'Subcontractor'),
    ('lender', 'Loan Giver / Financier'),
    ('borrower', 'Loan Taker / Borrower'),
    ('rental', 'External Customer (HDC Tools)'),
    ('other', 'Other'),
)

PARTY_TYPE_VALUES = tuple(value for value, _label in PARTY_TYPES)

#: Types that mean "this party has a loan with us".
LOAN_PARTY_TYPES = ('lender', 'borrower')

#: Types that mean "this party rents tools from HDC Tools".
RENTAL_PARTY_TYPES = ('rental',)

#: Types that mean "this party is one of our own workers".  Workers are
#: counterparties too -- every advance, payment, tip and settlement is money
#: moving between the company and a person -- so they belong in the same
#: directory as lenders and customers.  They get their own *Workers* bucket on
#: /hdc/parties (hdc.services.parties) so advances and wages are one click away.
WORKER_PARTY_TYPES = ('worker',)

#: Types that mean "this party owns a project we build" -- the project's
#: ``client`` name.  They used to be swept into the catch-all *Other Parties*
#: bucket, which read as "unclassified" on the directory and on their ledger
#: page, so they now have a Clients / Owners bucket of their own.
CLIENT_PARTY_TYPES = ('client',)

#: Types that mean "we buy material, tools or services from this party".
#: Like clients, suppliers are a real, high-volume group (every purchase and
#: every supplier payment is money out to them), so they get their own
#: Suppliers bucket instead of sitting in the catch-all.
SUPPLIER_PARTY_TYPES = ('supplier',)

#: Every party type that has a bucket of its own on /hdc/parties.  Anything
#: outside this set (office staff, subcontractors, one-off names) stays in the
#: *Other Parties* catch-all.
BUCKETED_PARTY_TYPES = (
    LOAN_PARTY_TYPES + RENTAL_PARTY_TYPES + WORKER_PARTY_TYPES
    + CLIENT_PARTY_TYPES + SUPPLIER_PARTY_TYPES
)

#: The four loan movements a category can be tagged with (``loan_effect``).
LOAN_EFFECTS = ('take', 'give', 'repay', 'recover')

#: Project side-effects a category can be tagged with (``project_effect``).
#: ``receipt`` = money received from a project's owner/client, which is mirrored
#: into ``hdc_owner_payment`` so the project's received / outstanding figures
#: follow the register instead of drifting away from it.
PROJECT_EFFECTS = ('receipt',)

LOAN_EFFECT_LABELS = {
    'take': 'Loan taken (money in, we owe)',
    'give': 'Loan given (money out, they owe)',
    'repay': 'Loan repayment (money out, reduces what we owe)',
    'recover': 'Loan recovery (money in, reduces what we are owed)',
}

#: Default party type used when a category is tagged with a loan effect.
LOAN_EFFECT_PARTY_TYPE = {
    'take': 'lender',
    'give': 'borrower',
    'repay': 'lender',
    'recover': 'borrower',
}


def party_type_label(value):
    """Label for a ``party_type`` value (falls back to the raw value)."""
    key = (value or '').strip().lower()
    for candidate, label in PARTY_TYPES:
        if candidate == key:
            return label
    return key or 'Other'


def party_type_options():
    """The ``(value, label)`` pairs every party picker / modal offers."""
    return PARTY_TYPES

# register ledger type used for each register direction
_CF_TX_TYPE = {
    CF_DIR_IN: 'party_receipt',
    CF_DIR_OUT: 'party_payment',
    CF_DIR_TRANSFER: 'transfer',
}


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------

def _cf_actor_name(actor):
    """Best-effort username for ``actor`` (a user object, a string or None)."""
    if actor is None:
        try:
            from flask import has_request_context
            from flask_login import current_user
            if has_request_context() and getattr(current_user, 'is_authenticated', False):
                actor = current_user
        except Exception:
            actor = None
    if actor is None:
        return 'system'
    if isinstance(actor, str):
        return actor.strip() or 'system'
    return (str(getattr(actor, 'username', '') or '').strip() or 'system')


def _cf_normalize_direction(value):
    raw = (value or '').strip().lower()
    aliases = {
        'in': CF_DIR_IN, 'received': CF_DIR_IN, 'receive': CF_DIR_IN, 'receipt': CF_DIR_IN,
        'out': CF_DIR_OUT, 'spent': CF_DIR_OUT, 'spend': CF_DIR_OUT, 'payment': CF_DIR_OUT,
        'transfer': CF_DIR_TRANSFER, 'internal': CF_DIR_TRANSFER,
    }
    return aliases.get(raw, raw)


def _cf_is_money_account(account):
    """True when ``account`` is a live treasury account (cash / bank)."""
    if account is None:
        return False
    if bool(getattr(account, 'is_void', False)):
        return False
    if str(getattr(account, 'status', 'active') or 'active').strip().lower() != 'active':
        return False
    return str(getattr(account, 'type', '') or '').strip().lower() in _MONEY_ACCOUNT_TYPES


def _cf_type_label(direction):
    return CF_DIRECTION_LABELS.get(direction, direction or '')


def _cf_find_exact_reference_duplicate(*, direction, amount, account_id, posted,
                                        reference):
    """Return an active register row matching a document reference exactly.

    A form idempotency key only protects one rendered form.  A reference is the
    operator's document identity (cheque, receipt, voucher, etc.), so the same
    active movement must not be posted twice merely because it was entered from
    two pages.  Voided rows are deliberately ignored: an amendment voids the
    original before posting its replacement and must be able to reuse the same
    document reference.

    The date comparison is calendar-day based because ``CashFlowEntry`` stores a
    timestamp while the ledger and the operator-facing document use a date.
    Amounts are compared in minor units so float representation cannot defeat the
    guard.
    """
    ref = (reference or '').strip()
    if not ref or not account_id:
        return None

    day = posted.date() if isinstance(posted, datetime) else posted
    query = (CashFlowEntry.query
             .filter(CashFlowEntry.is_void == False,  # noqa: E712
                    CashFlowEntry.direction == direction,
                    CashFlowEntry.account_id == int(account_id),
                    CashFlowEntry.reference == ref))
    if day is not None:
        query = query.filter(
            CashFlowEntry.date_posted >= datetime.combine(day, datetime.min.time()),
            CashFlowEntry.date_posted < datetime.combine(day, datetime.min.time()) + timedelta(days=1),
        )

    amount_minor = to_minor(amount)
    for row in query.order_by(CashFlowEntry.id.asc()).all():
        row_minor = (int(row.amount_minor)
                      if row.amount_minor is not None
                      else to_minor(row.amount or 0.0))
        if row_minor == amount_minor:
            return row
    return None


def _cf_snapshot(entry):
    """JSON-serialisable snapshot of an entry for the audit trail."""
    return {
        'id': entry.id,
        'direction': entry.direction,
        'amount': entry.amount,
        'amount_minor': entry.amount_minor,
        'account_id': entry.account_id,
        'destination_account_id': entry.destination_account_id,
        'category_id': entry.category_id,
        'subcategory_id': entry.subcategory_id,
        'items': [
            {
                'subcategory_id': item.subcategory_id,
                'name': item.item_name,
                'sort_order': item.sort_order,
                'quantity': str(item.quantity) if item.quantity is not None else None,
                'unit': item.unit,
                'unit_price_minor': item.unit_price_minor,
                'line_total_minor': item.line_total_minor,
                'specification': item.specification,
            }
            for item in (entry.items or [])
        ],
        'party_id': entry.party_id,
        'party_name': entry.party_name,
        'party_type': entry.party_type,
        'description': entry.description,
        'note': entry.note,
        'reference': entry.reference,
        'date_posted': (entry.date_posted.isoformat() if entry.date_posted else None),
        'project_id': entry.project_id,
        'stage_id': entry.stage_id,
        'is_void': entry.is_void,
        'revision': entry.revision,
    }


def _cf_write_audit(entry, action, before=None, after=None, reason=None, actor=None):
    """Append an immutable audit row for ``entry``."""
    row = CashFlowEntryAudit(
        entry_id=entry.id,
        action=str(action or '')[:20],
        before_json=(json.dumps(before, ensure_ascii=False, default=str) if before else None),
        after_json=(json.dumps(after, ensure_ascii=False, default=str) if after else None),
        reason=(reason or '').strip() or None,
        changed_by=_cf_actor_name(actor),
        changed_at=_pkt_now_naive(),
    )
    db.session.add(row)
    db.session.flush()
    return row


def _cf_find_party(party_id=None, name=None, party_type=None, active_only=True):
    if party_id:
        row = db.session.get(CashFlowParty, int(party_id))
        if row and ((not active_only) or row.is_active):
            return row
    nm = (name or '').strip()
    if not nm:
        return None
    q = CashFlowParty.query.filter(func.lower(func.trim(CashFlowParty.name)) == nm.lower())
    if active_only:
        q = q.filter(CashFlowParty.is_active == True)  # noqa: E712
    if party_type:
        q = q.filter(func.lower(CashFlowParty.party_type) == str(party_type).strip().lower())
    return q.first()


def _cf_resolve_project(project_id, stage_id=None):
    """Validate the optional project / stage a form submitted.

    A project id that does not resolve is rejected rather than dropped: quietly
    posting the money with no project is how a cost ends up attributed to
    nothing, which is worse than asking the user to pick again.  The same goes
    for a stage that is not part of the chosen project.
    """
    if not project_id:
        if stage_id:
            raise ValueError('Select a project before choosing a stage.')
        return None, None
    from hdc.models.projects import Project, Stage
    row = db.session.get(Project, int(project_id))
    if row is None:
        raise ValueError('That project no longer exists. Pick another project.')
    stage = db.session.get(Stage, int(stage_id)) if stage_id else None
    if stage_id and stage is None:
        raise ValueError('That stage no longer exists. Pick another stage.')
    if stage is not None and int(stage.project_id or 0) != int(row.id):
        raise ValueError('That stage does not belong to the selected project.')
    return row, stage


def _cf_resolve_category(direction, category_id=None, category_name=None,
                         required=True, create_if_missing=True):
    """Resolve (or create) the cash-flow category for an entry."""
    cat = None
    if category_id:
        cat = db.session.get(CashFlowCategory, int(category_id))
    if cat is None and (category_name or '').strip():
        nm = category_name.strip()
        cat = CashFlowCategory.query.filter(
            func.lower(func.trim(CashFlowCategory.name)) == nm.lower()
        ).first()
        if cat is None and create_if_missing:
            # ``save_cf_category`` answers ``(row, created)``; returning that
            # tuple here (as this used to) handed the caller a tuple where a
            # category was promised, so anything resolving a *new* category by
            # name — a typed head on the entry form, a module posting its own
            # category — blew up on ``cat.id``.  Both callers of this helper
            # already re-query before this point, which is why it only showed on
            # the first use of a brand-new category name.
            cat, _created = save_cf_category(
                nm, direction=direction if direction != CF_DIR_TRANSFER else 'both')
    if cat is None and required:
        raise ValueError('Select a cash flow category.')
    if cat is not None:
        allowed = (getattr(cat, 'direction', 'both') or 'both').strip().lower()
        if direction != CF_DIR_TRANSFER and allowed not in ('both', direction):
            raise ValueError(
                f'Category "{cat.name}" is not allowed for {_cf_type_label(direction).lower()} entries.'
            )
    return cat


def _cf_resolve_subcategory(category, subcategory_id=None, subcategory_name=None,
                            create_if_missing=True):
    if category is None:
        return None
    sub = None
    if subcategory_id:
        sub = db.session.get(CashFlowSubcategory, int(subcategory_id))
        if sub is None:
            raise ValueError('That subcategory no longer exists. Pick another one.')
        if int(sub.category_id or 0) != int(category.id):
            # A stale Category + Subcategory pair.  Silently dropping it used to
            # save an entry that disagreed with what the user saw on screen, so
            # the mismatch is now rejected outright.
            raise ValueError(
                f'"{sub.name}" is not a subcategory of "{category.name}". '
                'Pick a subcategory from the selected category.'
            )
    if sub is None and (subcategory_name or '').strip():
        nm = subcategory_name.strip()
        sub = CashFlowSubcategory.query.filter(
            CashFlowSubcategory.category_id == int(category.id),
            func.lower(func.trim(CashFlowSubcategory.name)) == nm.lower(),
        ).first()
        if sub is None and create_if_missing:
            sub = save_cf_subcategory(category.id, nm)
    return sub


# ---------------------------------------------------------------------------
# day locks — the "period closed" guard
# ---------------------------------------------------------------------------

def day_lock_state(day):
    """Return the :class:`CashDayLock` for ``day`` (a date), or ``None``."""
    if day is None:
        return None
    return CashDayLock.query.filter(CashDayLock.lock_date == day).first()


def is_day_locked(day):
    from hdc.services.record_permissions import integrity_query
    return integrity_query(db.session.query(CashDayLock.id).filter(CashDayLock.lock_date == day).limit(1)).first() is not None


def assert_period_open(account_id, when, operation='posted'):
    """Raise ``ValueError`` when ``when`` falls on a locked financial day.

    This is the HDC equivalent of AMS's ``_assert_period_open``: once a day has
    been verified and locked on the reconciliation page, its counted totals are
    authoritative, so no mutation may land on or before that date.
    """
    if when is None:
        return
    day = when.date() if isinstance(when, datetime) else when
    from flask_login import current_user
    from hdc.services.record_permissions import exact_access_enabled
    if exact_access_enabled(current_user):
        if is_day_locked(day):
            raise ValueError('Financial day is locked. This change is blocked.')
        return
    lock = day_lock_state(day)
    if lock is None:
        return
    who = (lock.locked_by or '').strip()
    raise ValueError(
        f'Financial day {day.isoformat()} is locked'
        + (f' by {who}' if who else '')
        + f'. Unlock it before this entry can be {operation}.'
    )


# ---------------------------------------------------------------------------
# validation + posting
# ---------------------------------------------------------------------------

def validate_manual_cash_flow(*, direction, amount, account_id, destination_account_id=None,
                              category_id=None, category_name=None, subcategory_id=None,
                              subcategory_name=None, require_category=True,
                              create_missing=True, check_balance=True, skip_balance_account_id=None):
    """Validate a register submission.  Returns ``(direction, amount, account, destination)``.

    Raises ``ValueError`` with a user-facing message on any problem.
    """
    direction = _cf_normalize_direction(direction)
    if direction not in CF_DIRECTIONS:
        raise ValueError('Choose Received, Spent, or Transfer.')

    try:
        amount = float(from_minor(to_minor(amount)))
    except Exception as exc:
        raise ValueError('Amount must be a valid number.') from exc
    if amount <= 0:
        raise ValueError('Amount must be greater than zero.')

    account = db.session.get(Account, int(account_id)) if account_id else None
    if not _cf_is_money_account(account):
        raise ValueError('Select a valid active cash or bank account.')

    destination = None
    if direction == CF_DIR_TRANSFER:
        destination = db.session.get(Account, int(destination_account_id)) if destination_account_id else None
        if not _cf_is_money_account(destination):
            raise ValueError('Select a valid destination cash or bank account.')
        if int(destination.id) == int(account.id):
            raise ValueError('Source and destination accounts cannot be the same.')
    else:
        if require_category:
            _cf_resolve_category(
                direction, category_id, category_name,
                required=True, create_if_missing=create_missing,
            )

    if check_balance and direction in (CF_DIR_OUT, CF_DIR_TRANSFER):
        from hdc.services.accounts import _account_balance_map
        balances = _account_balance_map(integrity=True, account_ids=[int(account_id or 0)])
        available = float((balances or {}).get(int(account.id), 0.0) or 0.0)
        if skip_balance_account_id and int(skip_balance_account_id) == int(account.id):
            # The entry being amended is still posted, so its own amount is
            # counted twice; add it back before comparing.
            available += float(amount)
        if available + 1e-9 < amount:
            raise ValueError(f'Insufficient balance in {account.name}.')
    return direction, amount, account, destination


def _cf_resolve_counterparty_account(party_name, *, project=None, as_client=False):
    """Resolve (or lazily create) the ledger account standing behind a party.

    HDC's ledger is fully double-entry — every row needs both a ``from`` and a
    ``to`` account — so an external counterparty still needs an account to
    balance against.  Named parties get their own ``person`` account (the same
    convention the rest of Accounts uses); an unnamed receipt settles against
    the shared ``Credit/Debit Control`` account.

    ``as_client`` (set for a project-receipt category) changes two things, and
    both matter for the money to end up in the right place:

    * the name defaults to ``project.client`` — the owner of the project being
      paid for is a fact the system already stores, so it is never retyped and
      cannot fork into four spellings of one person;
    * the account is created with type ``client`` rather than ``person``.  That
      is not cosmetic: ``_account_group_mode_for_row`` files ``client`` under
      ``project_in_flow`` (counted by the Receivable KPI) and ``person`` under
      ``credit_debit`` (not counted).  Booking an owner receipt against a
      ``person`` account is what made these receipts invisible to the KPI.

    This is the same resolution the Projects page has always used
    (``_accounts_post_owner_receipt``), so both routes now name the *same*
    ledger account for the same client.
    """
    from hdc.services.accounts import _accounts_default_external_parties, _accounts_party_account
    nm = (party_name or '').strip()
    if as_client:
        # The project's own client wins; a typed name is only a fallback for a
        # project whose client field was never filled in.
        client_name = (getattr(project, 'client', '') or '').strip()
        nm = client_name or nm
        if nm:
            acc = _accounts_party_account(nm, 'client')
            if acc is not None:
                return acc
    elif nm:
        acc = _accounts_party_account(nm, 'person')
        if acc is not None:
            return acc
    return _accounts_default_external_parties()


def _cf_build_tx_payload(direction, amount, account, destination, description, note,
                         posted, project_id=None, stage_id=None, counterparty_account=None,
                         party_name=None, reference=None):
    """Build the :class:`AccountTransaction` payload for a register entry.

    ``executed_by_account_id`` is pinned to the register account so the engine
    always produces exactly **one** ledger row — the register is a 1:1 view of
    a single movement, and an executor split (step 1 / step 2) would break
    that link.

    Direction -> ledger shape::

        in        counterparty/person account  ->  register account
        out       register account             ->  destination or party (may be
                                                   left open and recorded by
                                                   ``party_name`` alone)
        transfer  register account             ->  destination account
    """
    if direction == CF_DIR_IN:
        from_id = int(counterparty_account.id) if counterparty_account is not None else int(account.id)
        to_id = int(account.id)
    elif direction == CF_DIR_TRANSFER:
        from_id = int(account.id)
        to_id = int(destination.id) if destination is not None else None
    else:  # out — the payee may be unnamed, but the ledger still needs a
        # destination row, so fall back to the counterparty/control account.
        from_id = int(account.id)
        to_id = int(destination.id) if destination is not None else (
            int(counterparty_account.id) if counterparty_account is not None else None)
    if from_id == to_id:
        # Guards against a self-referential receipt with no counterparty.
        raise ValueError('Source and destination accounts cannot be the same.')
    return {
        'date': (posted.date().isoformat() if isinstance(posted, datetime) else str(posted)),
        'amount': float(amount),
        'type': _CF_TX_TYPE[direction],
        'from_account_id': from_id,
        'to_account_id': to_id,
        'executed_by_account_id': from_id,
        'category': {
            'party_receipt': 'income',
            'party_payment': 'expense',
            'transfer': 'transfer',
        }[_CF_TX_TYPE[direction]],
        'note': (note or description or '')[:400] or None,
        # The register document and the linked Accounts row must carry the same
        # operator-supplied document number.  Leaving this blank made a cash-flow
        # row impossible to find from the authoritative ledger receipt.
        'reference_id': (reference or '').strip()[:120] or None,
        'party_name': (party_name or '').strip() or None,
        'project_id': (int(project_id) if project_id else None),
        'stage_id': (int(stage_id) if stage_id else None),
    }


def _cf_material_details(items, subcategories, amount):
    """Validate/price every material row before any money is posted.

    Unit prices round half-up to paisa, then each quantity × price rounds once
    to paisa. The sum must match the payment; browser totals are never trusted.
    """
    if not items or not subcategories:
        raise ValueError('Add at least one material with its quantity, unit and unit price.')
    if len(items) != len(subcategories):
        raise ValueError('Each material row needs a material, quantity, unit and unit price.')
    details = []
    total_minor = 0
    for index, item in enumerate(items, 1):
        label = f'Material row {index}'
        raw_quantity = str(item.get('quantity') or '').strip().replace(',', '')
        try:
            if not re.fullmatch(r'\+?(?:\d+(?:\.\d*)?|\.\d+)', raw_quantity):
                raise InvalidOperation
            quantity = Decimal(raw_quantity)
            if (not quantity.is_finite() or quantity <= 0 or quantity > 1_000_000_000
                    or quantity != quantity.quantize(Decimal('0.001'))):
                raise InvalidOperation
        except (InvalidOperation, ValueError):
            raise ValueError(f'{label}: quantity must be greater than zero, with at most '
                             '3 decimal places (maximum 1,000,000,000).') from None
        unit = str(item.get('unit') or '').strip()
        if not unit or len(unit) > 30:
            raise ValueError(f'{label}: enter a unit, such as bags, kg or cft (up to 30 characters).')
        try:
            price_minor = to_minor(item.get('unit_price'))
        except ValueError:
            raise ValueError(f'{label}: unit price must be a valid number.') from None
        if price_minor <= 0 or price_minor > 100_000_000_000_000:
            raise ValueError(f'{label}: unit price must be greater than zero and no more than '
                             '1,000,000,000,000 PKR.')
        line_minor = to_minor(quantity * from_minor(price_minor))
        if line_minor <= 0:
            raise ValueError(f'{label}: line total must be at least 0.01 PKR.')
        total_minor += line_minor
        if total_minor > 100_000_000_000_000:
            raise ValueError('Material total cannot exceed 1,000,000,000,000 PKR.')
        specification = str(item.get('specification') or '').strip()
        if len(specification) > 120:
            raise ValueError(f'{label}: brand / size must be 120 characters or fewer.')
        details.append(dict(quantity=quantity, unit=unit, unit_price_minor=price_minor,
                            line_total_minor=line_minor, specification=specification or None))
    if total_minor != to_minor(amount):
        raise ValueError(f'Amount must match the material total of {from_minor(total_minor):,.2f} PKR. '
                         'Check the quantities and unit prices.')
    return details


def save_manual_cash_flow_entry(*, direction, amount, account_id, destination_account_id=None,
                                category_id=None, category_name=None, subcategory_id=None,
                                subcategory_ids=None, subcategory_name=None, material_items=None,
                                party_id=None, party_name=None,
                                party_type=None, description=None, note=None, reference=None,
                                date_posted=None, idempotency_key=None, actor=None,
                                create_missing=True, project_id=None, stage_id=None,
                                source_type=SRC_MANUAL, source_id=None, commit=True,
                                validate_scope=True, enforce_category_rules=True, attachment=None):
    """Post a new register entry **and** its ledger transaction atomically.

    Returns ``(entry, created)``.  When ``idempotency_key`` matches an existing
    entry the existing row is returned with ``created=False`` — a retried or
    double-clicked form cannot double-post.

    ``validate_scope`` (default on) checks that a submitted ``project_id`` /
    ``stage_id`` actually exists before money is posted.  Amend turns it off for
    the leg it carries forward from the original entry, so an entry whose project
    was removed later can still be corrected.

    ``enforce_category_rules`` (default on) applies the category's own field
    rules — a category that needs a party (or a project) cannot be posted
    without one, and a party whose known type is not allowed on that category is
    refused.  The form hides those fields for a reason; this is the same rule
    enforced where it counts. ``subcategory_ids`` is the optional ordered list
    of item types on one purchase (one amount / one ledger posting); every id
    is resolved and checked against the selected category here. Material
    purchases additionally require ``material_items`` (subcategory_id, quantity,
    unit, unit_price, optional specification), a project and a supplier. Only
    internal wrappers that explicitly disable category rules retain cash-only
    semantics; user-facing entry routes never disable them.
    """
    from hdc.utils.database import begin_write
    begin_write(db.session.connection())
    key = (idempotency_key or '').strip() or None
    if key:
        existing = CashFlowEntry.query.filter(CashFlowEntry.idempotency_key == key).first()
        if existing:
            return existing, False

    direction, amount, account, destination = validate_manual_cash_flow(
        direction=direction, amount=amount, account_id=account_id,
        destination_account_id=destination_account_id, category_id=category_id,
        category_name=category_name, subcategory_id=subcategory_id,
        subcategory_name=subcategory_name, require_category=(direction != CF_DIR_TRANSFER),
        create_missing=create_missing,
    )
    posted = date_posted or _pkt_now_naive()
    # Keep the register document and its linked ledger reference within the
    # schema's 120-character contract before duplicate detection and posting.
    reference = (reference or '').strip()[:120] or None
    assert_period_open(int(account.id), posted, operation='posted')
    # Supporting document first: validate + store (or carry over) before any
    # money is posted, so a bad file can never leave a half-posted entry.
    attachment_uri = attachment_name = None
    if attachment:
        if attachment.get('data') is not None:
            attachment_uri, attachment_name = store_cashflow_attachment(
                attachment.get('data'), attachment.get('filename'),
                attachment.get('content_type'))
        elif attachment.get('uri'):
            attachment_uri = str(attachment['uri'])[:300] or None
            attachment_name = (attachment.get('name') or '')[:200] or None
    duplicate = _cf_find_exact_reference_duplicate(
        direction=direction,
        amount=amount,
        account_id=account.id,
        posted=posted,
        reference=reference,
    )
    if duplicate is not None:
        raise ValueError(
            f'An active {_cf_type_label(direction).lower()} entry with reference '
            f'"{reference}" already exists for {duplicate.amount:,.2f} PKR on '
            f'{duplicate.date_posted.date().isoformat() if duplicate.date_posted else "that date"}.'
        )
    project_row = None
    if validate_scope:
        project_row, stage = _cf_resolve_project(project_id, stage_id)
        project_id = int(project_row.id) if project_row is not None else None
        stage_id = int(stage.id) if stage is not None else None

    cat = None
    sub = None
    selected_subcategories = []
    item_details = []
    if material_items is not None:
        if (not isinstance(material_items, (list, tuple))
                or any(not isinstance(item, dict) for item in material_items)):
            raise ValueError('Material items must be a list of purchase details.')
        if len(material_items) > MAX_CASH_FLOW_ENTRY_ITEMS:
            raise ValueError(f'Choose no more than {MAX_CASH_FLOW_ENTRY_ITEMS} items.')
        if direction == CF_DIR_TRANSFER:
            raise ValueError('Material items are only allowed for a material purchase.')
    if direction != CF_DIR_TRANSFER:
        cat = _cf_resolve_category(direction, category_id, category_name,
                                   required=True, create_if_missing=create_missing)
        raw_item_ids = (list(subcategory_ids) if isinstance(subcategory_ids, (list, tuple))
                        else ([subcategory_ids] if subcategory_ids not in (None, '') else []))
        if material_items is not None:
            if not _supports_multiple_subcategories(cat) or direction != CF_DIR_OUT:
                raise ValueError('Material items are only allowed for a material purchase.')
            material_ids = [str(item.get('subcategory_id') or '').strip() for item in material_items]
            if raw_item_ids and [str(value or '').strip() for value in raw_item_ids] != material_ids:
                raise ValueError('Material names and purchase detail rows must match.')
            raw_item_ids = material_ids
        if raw_item_ids:
            if len(raw_item_ids) > MAX_CASH_FLOW_ENTRY_ITEMS:
                raise ValueError(f'Choose no more than {MAX_CASH_FLOW_ENTRY_ITEMS} items.')
            seen_item_ids = set()
            for row_number, raw_item_id in enumerate(raw_item_ids, 1):
                raw_item_id = str(raw_item_id or '').strip()
                if not raw_item_id:
                    if material_items is not None:
                        raise ValueError(f'Material row {row_number}: choose a material name.')
                    continue
                try:
                    item_id = int(raw_item_id)
                    if item_id <= 0:
                        raise ValueError
                except (TypeError, ValueError) as exc:
                    raise ValueError('Choose an item from the searchable list.') from exc
                if item_id in seen_item_ids:
                    raise ValueError('Choose each material item only once.')
                seen_item_ids.add(item_id)
                item = _cf_resolve_subcategory(
                    cat, subcategory_id=item_id, create_if_missing=False)
                if not item.is_active:
                    raise ValueError(f'"{item.name}" is no longer available. Choose an active item.')
                selected_subcategories.append(item)

            if (len(selected_subcategories) > 1
                    and not category_field_rules(cat)['multiple_subcategories']):
                raise ValueError(f'"{cat.name}" accepts one item at a time.')
            sub = selected_subcategories[0] if selected_subcategories else None
        else:
            sub = _cf_resolve_subcategory(cat, subcategory_id, subcategory_name,
                                          create_if_missing=create_missing)

    # ── a project receipt is about the project, not about a typed name ───────
    # The owner/client is derived from the project, so the same client can never
    # arrive under four spellings and the entry can never name somebody who has
    # nothing to do with the project being paid for.
    is_project_receipt = bool(cat is not None and getattr(cat, 'is_project_receipt', False))
    if is_project_receipt:
        if not project_id:
            raise ValueError(
                f'"{cat.name}" is money received for a project — pick the project.')
        if project_row is None:
            from hdc.models.projects import Project as _Project
            project_row = db.session.get(_Project, int(project_id))
            if project_row is None:
                raise ValueError('That project no longer exists. Pick another project.')
        owner_name = (getattr(project_row, 'client', '') or '').strip()
        typed = (party_name or '').strip()
        if owner_name:
            # The project's own owner always wins over whatever was typed: the
            # contract says who owes this money.
            party_name = owner_name
            party_id = None
            party_type = 'client'
        elif typed:
            # Project master has no client recorded — keep what was typed, but
            # file it as the client it functionally is.
            party_type = 'client'
        _cf_assert_project_receipt_within_pending(
            project_id, amount, stage_id=stage_id)

    ptype = (party_type or 'other').strip().lower() or 'other'
    party = _cf_find_party(party_id=party_id, name=party_name, party_type=ptype)
    if party is None and (party_name or '').strip():
        party, _ = save_cf_party(party_name, ptype)
    if party is not None:
        party_name = party.name
        ptype = party.party_type or ptype

    # ── the category's own field rules ───────────────────────────────────────
    if cat is not None and enforce_category_rules:
        rules = category_field_rules(cat)
        if rules['project_mode'] == 'required' and not project_id:
            raise ValueError(f'"{cat.name}" needs a project — pick one.')
        if rules['party_mode'] == 'required' and not (party_name or '').strip():
            raise ValueError(
                f'"{cat.name}" needs a party — choose who this transaction is for.')
        if not party_type_allowed(rules, ptype):
            wanted = ', '.join(party_type_label(v) for v in rules['party_types'])
            raise ValueError(
                f'"{cat.name}" is for {wanted} — pick that kind of party '
                f'(the selected party is classified as {party_type_label(ptype)}).')

    if (_supports_multiple_subcategories(cat) and direction == CF_DIR_OUT
            and (enforce_category_rules or material_items is not None)):
        item_details = _cf_material_details(material_items, selected_subcategories, amount)

    desc = (description or '').strip()
    if not desc:
        desc = (cat.name if cat is not None else _cf_type_label(direction))
        if (party_name or '').strip():
            desc = f'{desc} — {party_name.strip()}'

    actor_name = _cf_actor_name(actor)
    entry = CashFlowEntry(
        direction=direction,
        amount=float(amount),
        account_id=int(account.id),
        destination_account_id=(int(destination.id) if destination is not None else None),
        category_id=(int(cat.id) if cat is not None else None),
        subcategory_id=(int(sub.id) if sub is not None else None),
        party_id=(int(party.id) if party is not None else None),
        party_name=(party_name or '').strip() or None,
        party_type=ptype,
        description=desc[:200],
        note=(note or '').strip() or None,
        reference=reference,
        date_posted=posted,
        project_id=(int(project_id) if project_id else None),
        stage_id=(int(stage_id) if stage_id else None),
        created_by=actor_name,
        updated_by=actor_name,
        source_type=(source_type or SRC_MANUAL),
        source_id=source_id,
        is_void=False,
        revision=1,
        idempotency_key=key,
        attachment_uri=attachment_uri,
        attachment_name=attachment_name,
        created_at=_pkt_now_naive(),
        updated_at=_pkt_now_naive(),
    )
    sync_money_fields(entry, 'amount', 'amount_minor')

    from hdc.services.accounts import _create_account_transaction

    counterparty = None
    if direction in (CF_DIR_IN, CF_DIR_OUT):
        counterparty = _cf_resolve_counterparty_account(
            party_name, project=project_row, as_client=is_project_receipt)
        if counterparty is None:
            raise ValueError('Unable to resolve the counterparty account for this entry.')

    payload = _cf_build_tx_payload(direction, amount, account, destination, desc, note,
                                   posted, project_id=project_id, stage_id=stage_id,
                                   counterparty_account=counterparty,
                                   party_name=(party_name or '').strip(),
                                   reference=reference)
    ok, msg, rows = _create_account_transaction(payload, commit=False)
    if not ok:
        raise ValueError(msg or 'Unable to post the ledger transaction.')

    tx = (rows or [None])[0]
    if tx is None:
        raise ValueError('Ledger transaction was not created.')

    # Exactness + traceability on the ledger row itself.
    sync_money_fields(tx, 'amount', 'amount_minor')
    tx.idempotency_key = key
    tx.reason = (note or '').strip() or None
    db.session.add(entry)
    db.session.flush()
    entry.account_tx_id = int(tx.id)
    # Back-link the ledger row to this document so Accounts-side voids and the
    # forensic scan can find each other (was missing → register/ledger drift).
    tx.source_type = f'cash_flow_entry_{entry.direction}'
    tx.source_id = int(entry.id)
    db.session.flush()


    # Preserve every selected item as an ordered detail on the same entry.
    # The parent remains the sole cash movement, so this does not split the
    # amount or create extra ledger rows.
    for index, item in enumerate(selected_subcategories):
        entry.items.append(CashFlowEntryItem(
            subcategory_id=int(item.id),
            item_name=(item.name or '')[:120],
            **(item_details[index] if item_details else {}),
            sort_order=index,
            created_at=_pkt_now_naive(),
        ))
    db.session.flush()

    _cf_write_audit(entry, 'Created', after=_cf_snapshot(entry), actor=actor)
    db.session.flush()

    # A loan category (loan_effect on the CashFlowCategory) mirrors the entry
    # into the loan ledger: the four loan movements are what make "who owes
    # whom, and how much is left" answerable per person.  This runs inside the
    # same transaction, so an entry can never exist without its loan movement.
    _cf_apply_loan_effect(entry, cat, actor=actor)

    # The project twin of the above: an owner/client receipt mirrors into
    # hdc_owner_payment, which is what Project.total_received and
    # remaining_receivable are computed from.  Same transaction, so a receipt
    # can never exist without the project knowing it was paid.
    _cf_apply_project_effect(entry, cat, project=project_row)

    # Settlement mirrors (supplier / subcontractor / staff / project cost):
    # the same tagged-mirror pattern as wages, so a Spent entry also settles
    # the payee's ledger in this transaction.  Only the user-facing form path
    # (enforce_category_rules) settles; internal cash-only wrappers never do.
    if enforce_category_rules:
        _cf_apply_settlement_effects(entry, cat, party_name=party_name, party_type=ptype)

    if commit:
        db.session.commit()
    return entry, True


def _cf_apply_loan_effect(entry, category, actor=None):
    """Mirror a register entry into the loan ledger when its category says so."""
    effect = (getattr(category, 'loan_effect', '') or '').strip().lower()
    if not effect:
        return None
    # Imported lazily: hdc.services.loans posts through this module, so a
    # module-level import would be circular.
    from hdc.services.loans import apply_cash_flow_entry
    return apply_cash_flow_entry(entry, effect, actor=actor)


def _cf_owner_payment_for_entry(entry):
    """The ``OwnerPayment`` mirroring this register entry, if any."""
    from hdc.models.accounts import OwnerPayment
    if entry is None or not getattr(entry, 'id', None):
        return None
    return (OwnerPayment.query
            .filter(OwnerPayment.source_entry_id == int(entry.id))
            .first())


def _cf_assert_project_receipt_within_pending(project_id, amount, stage_id=None):
    """Apply the same over-receipt rule as the Accounts project flow.

    A positive, established receivable is capped: once a project has a
    contract value and the submitted receipt is larger than the remaining
    amount, reject it before either the register document or its ledger posting
    is created.  A project whose contract value is still zero has no established
    receivable yet, so it remains permissive just like the existing Accounts
    path (and like historical form behaviour).
    """
    if not project_id:
        return
    from hdc.services.accounts import _account_pending_snapshot
    pending = _account_pending_snapshot(
        'project_income', 'project', int(project_id),
        project_id=int(project_id), stage_id=stage_id,
    )
    remaining = float((pending or {}).get('pending') or 0.0)
    if remaining > 0.0 and float(amount or 0.0) > remaining + 1e-6:
        raise ValueError(
            f'Amount exceeds project receivable pending ({remaining:,.2f} PKR).')


def _cf_apply_project_effect(entry, category, project=None):
    """Mirror an owner/client receipt into ``hdc_owner_payment``.

    ``Project.total_received`` and ``remaining_receivable`` are derived from
    ``OwnerPayment`` rows and from nothing else, so a receipt that does not
    create one leaves the project reading as unpaid no matter how much cash
    actually arrived.  This is the single line of code that connects the two.

    Idempotent (a row already pointing at this entry is returned untouched) and
    deliberately quiet about anything it is not responsible for: the money has
    already been posted by the caller, and this mirror never re-posts it.
    """
    from hdc.models.accounts import OwnerPayment

    if entry is None or category is None:
        return None
    if not getattr(category, 'is_project_receipt', False):
        return None
    if not entry.project_id:
        return None

    existing = _cf_owner_payment_for_entry(entry)
    if existing is not None:
        return existing

    remarks = (entry.description or '').strip() or f'Cash flow entry #{entry.id}'
    row = OwnerPayment(
        project_id=int(entry.project_id),
        amount=float(entry.amount or 0.0),
        date=(entry.date_posted.date() if entry.date_posted else _pkt_today()),
        # The account the money actually landed in, so the project's receipt
        # list and the treasury agree on where it went.
        received_to_account_id=(int(entry.account_id) if entry.account_id else None),
        remarks=remarks[:200],
        activity_at=_pkt_now_naive(),
        is_void=bool(entry.is_void),
        # The back-link that makes this mirror idempotent and lets a void on
        # either side find the other.
        source_entry_id=int(entry.id),
    )
    db.session.add(row)
    db.session.flush()
    return row


def _cf_sync_project_effect_void(entry, *, make_void, reason=None):
    """Keep the mirrored ``OwnerPayment`` in step when an entry is voided.

    A voided receipt must stop counting towards "what this project has been
    paid" — otherwise voiding money in the register would silently leave the
    project's outstanding balance understated.
    """
    row = _cf_owner_payment_for_entry(entry)
    if row is None:
        return None
    row.is_void = bool(make_void)
    if make_void:
        row.void_reason = ((reason or 'Cash flow entry voided'))[:250]
        row.voided_at = _pkt_now_naive()
    else:
        row.void_reason = None
        row.voided_at = None
    db.session.flush()
    return row


def _cf_worker_rows_for_entry(entry):
    """Labour-ledger rows this entry mirrored (tagged ``CF_ENTRY_ID:<id>``)."""
    if entry is None or not getattr(entry, 'id', None):
        return []
    from hdc.models.workforce import LabourLedger
    exact = f'CF_ENTRY_ID:{int(entry.id)}'
    rows = (LabourLedger.query
            .filter(LabourLedger.notes.like(f'%{exact}%'))
            .order_by(LabourLedger.id.asc())
            .all())
    # '%CF_ENTRY_ID:1%' also matches CF_ENTRY_ID:123 — confirm the exact tag.
    return [r for r in rows if exact in re.findall(r'CF_ENTRY_ID:\d+', r.notes or '')]


def _cf_apply_worker_effect(entry, worker, *, payment_part=0.0, tip_part=0.0, advance_part=0.0):
    """Mirror a Labour & Wages register entry into the worker's ledger.

    Record Money posts ONE cash movement (the entry's own ledger
    transaction), so unlike the Accounts payroll flow — which creates one
    transaction per component — this mirror creates only the
    ``LabourLedger`` rows, each tagged ``CF_ENTRY_ID:<entry id>`` in its
    notes.  The tag is the link: void/restore of the entry flips the rows
    (``_cf_sync_worker_effect_void``), and
    ``_accounts_upsert_labour_ledger_txn`` recognises it and never posts a
    second copy of the cash.  A tip also mirrors into ``hdc_expense``
    exactly like the Accounts flow (``TIP_WORKER_ID``/``TIP_EXPENSE_ID``
    tags), so the tip reconciler matches it by id instead of writing a
    second tip.  Components are priced by the caller (the Accounts split
    rule); zero components are skipped.
    """
    from hdc.models.accounts import Expense
    from hdc.models.workforce import LabourLedger
    from hdc.services.lookups import _ensure_expense_category
    from hdc.utils.dates import _pkt_today

    if entry is None or worker is None:
        return []

    tx_date = entry.date_posted.date() if entry.date_posted else _pkt_today()
    project_id = int(entry.project_id) if entry.project_id else None
    stage_id = int(entry.stage_id) if entry.stage_id else None
    base_note = (entry.note or '').strip()
    tag = f'CF_ENTRY_ID:{int(entry.id)}'
    created = []

    def _append(entry_type, component_amount, component_note):
        if component_amount <= 1e-6:
            return None
        row = LabourLedger(
            worker_id=int(worker.id),
            entry_type=entry_type,
            amount=float(component_amount),
            date=tx_date,
            project_id=project_id,
            stage_id=stage_id,
            activity_at=_pkt_now_naive(),
            notes=component_note,
        )
        db.session.add(row)
        db.session.flush()
        created.append(row)
        return row

    _append('payment', payment_part,
            (base_note + ' | ' if base_note else '')
            + f'Record Money wage payment for {worker.name} | {tag}')

    if tip_part > 1e-6:
        if not project_id:
            raise ValueError('A tip needs a project — choose the project this wage is for.')
        tip_note_base = ((base_note + ' | ' if base_note else '')
                         + f'Tip for {worker.name} | TIP_WORKER_ID:{int(worker.id)}')
        tip_cat = _ensure_expense_category('Tip')
        tip_exp = Expense(
            project_id=project_id,
            stage_id=stage_id,
            tip_worker_id=int(worker.id),
            category_id=(tip_cat.id if tip_cat else None),
            amount=float(tip_part),
            date=tx_date,
            activity_at=datetime.combine(tx_date, datetime.min.time()),
            remarks=tip_note_base,
        )
        db.session.add(tip_exp)
        db.session.flush()
        tip_note = tip_note_base + f' | TIP_EXPENSE_ID:{int(tip_exp.id)} | {tag}'
        tip_exp.remarks = tip_note
        _append('tip', tip_part, tip_note)

    _append('advance', advance_part,
            (base_note + ' | ' if base_note else '')
            + f'Advance from Record Money wage payment for {worker.name} | {tag}')

    db.session.flush()
    return created


def _cf_sync_worker_effect_void(entry, *, make_void, reason=None):
    """Keep a wage entry's worker-ledger mirror in step with void/restore.

    The mirror rows carry no transaction of their own (the entry's single
    ledger transaction *is* the cash), so flipping the entry must flip them
    too — otherwise voiding the money would leave the worker still showing
    as paid.  A mirrored tip expense moves with its ledger row, exactly
    like the Accounts-side cascade.
    """
    rows = _cf_worker_rows_for_entry(entry)
    if not rows:
        return []
    changed = []
    reason_txt = ((reason or 'Cash flow entry voided') or '')[:250]
    for row in rows:
        if bool(row.is_void) != bool(make_void):
            row.is_void = bool(make_void)
            row.void_reason = (reason_txt if make_void else None)
            row.voided_at = (_pkt_now_naive() if make_void else None)
            changed.append(row)
        if (row.entry_type or '').strip().lower() == 'tip':
            try:
                from hdc.services.ledger import _linked_expense_for_labour_ledger
                linked_exp = _linked_expense_for_labour_ledger(row)
            except Exception:
                linked_exp = None
            if linked_exp is not None and bool(linked_exp.is_void) != bool(make_void):
                linked_exp.is_void = bool(make_void)
                if hasattr(linked_exp, 'void_reason'):
                    linked_exp.void_reason = (reason_txt if make_void else None)
                if hasattr(linked_exp, 'voided_at'):
                    linked_exp.voided_at = (_pkt_now_naive() if make_void else None)
    if changed:
        db.session.flush()
    return changed


def _cf_entry_tag(entry):
    """The ``CF_ENTRY_ID:<id>`` link tag mirrored ledger rows carry."""
    return f'CF_ENTRY_ID:{int(entry.id)}' if entry is not None and getattr(entry, 'id', None) else ''


def _cf_match_party_entity(model, party_name):
    """The master row (Supplier / Subcontractor / OfficeStaff) a typed party
    name refers to, if any — exact case-insensitive name match, preferring a
    live (non-void, active) row.  A name with no master settles nowhere: the
    cash movement still posts, it just has no ledger to land in."""
    nm = (party_name or '').strip().lower()
    if not nm:
        return None
    rows = (model.query
            .filter(func.lower(func.trim(model.name)) == nm)
            .order_by(model.id.asc()).all())
    if not rows:
        return None

    def _live(row):
        if bool(getattr(row, 'is_void', False)):
            return False
        if str(getattr(row, 'status', 'active') or 'active').strip().lower() != 'active':
            return False
        return bool(getattr(row, 'active_status', True))

    return next((r for r in rows if _live(r)), rows[0])


ATTACHMENT_EXTENSIONS = ('pdf', 'png', 'jpg', 'jpeg', 'webp')
ATTACHMENT_MAX_BYTES = 8 * 1024 * 1024


def store_cashflow_attachment(data, original_name, content_type=None):
    """Validate and store one entry document; return ``(remote_uri, name)``.

    PDF/image only, 8 MB cap.  Raises ``ValueError`` with the operator-facing
    reason on a bad type, an oversize/empty file or a storage failure — the
    caller posts no money when this raises.
    """
    from hdc.services import supabase_storage

    name = (original_name or '').strip()
    ext = name.rsplit('.', 1)[-1].lower() if '.' in name else ''
    if ext not in ATTACHMENT_EXTENSIONS:
        raise ValueError('Document must be a PDF or an image (png, jpg, jpeg, webp).')
    raw = bytes(data or b'')
    if not raw:
        raise ValueError('The attached document is empty.')
    if len(raw) > ATTACHMENT_MAX_BYTES:
        raise ValueError('Document is larger than 8 MB. Attach a smaller file.')
    stored = f'entry/{secrets.token_hex(16)}.{ext}'
    ctype = (content_type or '').strip() or {
        'pdf': 'application/pdf', 'png': 'image/png', 'jpg': 'image/jpeg',
        'jpeg': 'image/jpeg', 'webp': 'image/webp',
    }.get(ext, 'application/octet-stream')
    bucket_name = supabase_storage.bucket('cashflow_docs')
    try:
        supabase_storage.upload(bucket_name, stored, raw,
                                content_type=ctype, upsert=False)
    except Exception as exc:
        raise ValueError('Could not save the attached document. Try again.') from exc
    return supabase_storage.remote_uri(bucket_name, stored), name[:200]


def _cf_apply_settlement_effects(entry, category, *, party_name=None, party_type=None):
    """Mirror a Spent entry into the payee's own ledger — settlement included.

    Record Money posts ONE cash movement (the entry's ledger transaction);
    this mirror adds only the source-ledger row, tagged ``CF_ENTRY_ID:<id>``,
    in the same transaction — exactly the Labour & Wages pattern.  A spend to
    a known supplier credits their ledger (payable falls), a spend to a
    subcontractor records a payment capped at what is payable, a spend to
    office staff records a salary payment, and any other project-linked
    spend becomes project cost (``Expense``).  Material purchases and wage
    payments are excluded: Purchase V2 owns material stock/cost and the wage
    effect already mirrors its tip expense.  The Accounts post functions
    recognise the tag and never post the cash twice.
    """
    if entry is None or category is None:
        return []
    if (entry.direction or '').strip().lower() != CF_DIR_OUT:
        return []
    tag = _cf_entry_tag(entry)
    amount = float(entry.amount or 0.0)
    if not tag or amount <= 0:
        return []
    from hdc.models.materials import Supplier, SupplierLedger
    from hdc.models.office import OfficeStaff, OfficeStaffLedger
    from hdc.models.subcontract import SubcontractPayment, Subcontractor

    ptype = (party_type or entry.party_type or 'other').strip().lower() or 'other'
    tx_date = entry.date_posted.date() if entry.date_posted else _pkt_today()
    base_note = (entry.note or '').strip()
    prefix = (base_note + ' | ' if base_note else '')

    def _note(text, limit=300):
        return (prefix + text + ' | ' + tag)[:limit]

    is_material = _supports_multiple_subcategories(category)
    created = []

    if ptype == 'supplier' and not is_material:
        supplier = _cf_match_party_entity(Supplier, party_name or entry.party_name)
        if supplier is not None:
            row = SupplierLedger(
                supplier_id=int(supplier.id), entry_type='credit',
                amount=amount, reference_type='payment', reference_id=None,
                note=_note(f'Record Money payment to {supplier.name}'),
                is_void=False)
            db.session.add(row); created.append(row)
    elif ptype == 'subcontractor' and not is_material:
        sub = _cf_match_party_entity(Subcontractor, party_name or entry.party_name)
        if sub is not None:
            due = max(0.0, float(sub.payable_balance or 0.0))
            pay = min(amount, due)
            if pay > 1e-6:
                row = SubcontractPayment(
                    subcontractor_id=int(sub.id),
                    project_id=entry.project_id, stage_id=entry.stage_id,
                    entry_type='payment', amount=float(pay), date=tx_date,
                    notes=_note(f'Record Money payment to {sub.name}', 200))
                db.session.add(row); created.append(row)
    elif ptype == 'staff' and not is_material:
        member = _cf_match_party_entity(OfficeStaff, party_name or entry.party_name)
        if member is not None:
            row = OfficeStaffLedger(
                staff_id=int(member.id), date=tx_date, entry_type='payment',
                amount=amount,
                notes=_note(f'Record Money salary payment to {member.name}'))
            db.session.add(row); created.append(row)

    if (not created and entry.project_id and not is_material
            and not _cf_category_is_worker_wage(category)
            and not (category.loan_effect or '').strip()):
        from hdc.models.accounts import Expense
        from hdc.services.lookups import _ensure_expense_category
        exp_cat = _ensure_expense_category(category.name or 'Expense')
        row = Expense(
            project_id=int(entry.project_id),
            stage_id=(int(entry.stage_id) if entry.stage_id else None),
            category_id=(exp_cat.id if exp_cat else None),
            amount=amount, date=tx_date,
            remarks=_note(f'Record Money expense - {category.name}', 200))
        db.session.add(row); created.append(row)
    if created:
        db.session.flush()
    return created


def _cf_settlement_rows_for_entry(entry):
    """Mirror rows this entry's settlement effect created (CF_ENTRY_ID tag)."""
    tag = _cf_entry_tag(entry)
    if not tag:
        return []
    from hdc.models.accounts import Expense
    from hdc.models.materials import SupplierLedger
    from hdc.models.office import OfficeStaffLedger
    from hdc.models.subcontract import SubcontractPayment

    def _exact(text):
        return tag in re.findall(r'CF_ENTRY_ID:\d+', text or '')

    found = []
    for model, attr in ((SupplierLedger, 'note'), (SubcontractPayment, 'notes'),
                        (OfficeStaffLedger, 'notes'), (Expense, 'remarks')):
        column = getattr(model, attr)
        for row in model.query.filter(column.like(f'%{tag}%')).all():
            if _exact(getattr(row, attr)):
                found.append(row)
    return found


def _cf_sync_settlement_effects_void(entry, *, make_void, reason=None):
    """Keep settlement mirrors in step with entry void/restore (as wages do);
    a voided spend must give the payable back, a restored one take it again."""
    rows = _cf_settlement_rows_for_entry(entry)
    if not rows:
        return []
    reason_txt = ((reason or 'Cash flow entry voided') or '')[:250]
    changed = []
    for row in rows:
        if bool(row.is_void) != bool(make_void):
            row.is_void = bool(make_void)
            row.void_reason = (reason_txt if make_void else None)
            if hasattr(row, 'voided_at'):
                row.voided_at = (_pkt_now_naive() if make_void else None)
            changed.append(row)
    if changed:
        db.session.flush()
    return changed


def amend_manual_cash_flow_entry(entry, *, direction=None, amount=None, account_id=None,
                                 destination_account_id=None, category_id=None, category_name=None,
                                 subcategory_id=None, subcategory_ids=None,
                                 subcategory_name=None, material_items=None, party_id=None,
                                 party_name=None, party_type=None, description=None, note=None,
                                 reference=None, date_posted=None, reason=None, actor=None,
                                 project_id=None, stage_id=None, create_missing=True, commit=True):
    """Correct an entry the immutable way: void + replace.

    The original row and its ledger posting are kept (flagged void with the
    reason) and a brand-new entry is posted.  Returns ``(new_entry, old_entry)``.
    """
    if entry is None:
        raise ValueError('Entry not found.')
    if entry.is_void:
        raise ValueError('A voided entry cannot be amended. Restore it first.')

    old_snapshot = _cf_snapshot(entry)
    reason_txt = (reason or '').strip() or 'Amended'
    replacement_subcategory_ids = subcategory_ids
    if material_items is not None and replacement_subcategory_ids is None:
        if (not isinstance(material_items, (list, tuple))
                or any(not isinstance(item, dict) for item in material_items)):
            raise ValueError('Material items must be a list of purchase details.')
        replacement_subcategory_ids = [item.get('subcategory_id') for item in material_items]
    if replacement_subcategory_ids is None and entry.items:
        # The existing correction form edits one category/subcategory pair. If
        # it leaves the legacy first item selected, retain the complete item
        # list rather than quietly dropping the additional material details.
        try:
            unchanged_first = (subcategory_id is None or
                               int(subcategory_id) == int(entry.subcategory_id or 0))
        except (TypeError, ValueError):
            unchanged_first = False
        unchanged_category = category_id is None or int(category_id) == int(entry.category_id or 0)
        if unchanged_first and unchanged_category:
            replacement_subcategory_ids = [item.subcategory_id for item in entry.items]
    if (material_items is None and replacement_subcategory_ids
            and [str(value) for value in replacement_subcategory_ids]
            == [str(item.subcategory_id) for item in entry.items]
            and all(item.quantity is not None for item in entry.items)):
        material_items = [dict(subcategory_id=item.subcategory_id, quantity=str(item.quantity),
                               unit=item.unit, unit_price=str(from_minor(item.unit_price_minor)),
                               specification=item.specification) for item in entry.items]

    # Older amount-only history may still have its date/reference/description
    # corrected without inventing purchase quantities. A monetary or category
    # change is a new purchase and must supply the full details.
    legacy_metadata_correction = (
        _supports_multiple_subcategories(entry.category)
        and material_items is None
        and not any(item.quantity is not None for item in entry.items)
        and (amount is None or to_minor(amount) == to_minor(entry.amount))
        and (category_id is None or int(category_id) == int(entry.category_id or 0))
        and (subcategory_id is None or int(subcategory_id) == int(entry.subcategory_id or 0))
        and subcategory_ids is None
    )

    # A Labour & Wages entry carries a worker-ledger mirror.  Capture its
    # components before voiding so the replacement can re-mirror them, and
    # refuse an amount change here: a new amount re-splits against the
    # worker's payable, which only the Record Money form can present.
    _worker_parts = {}
    _worker_row = None
    _existing_worker_rows = _cf_worker_rows_for_entry(entry)
    if _existing_worker_rows:
        if amount is not None and to_minor(amount) != to_minor(entry.amount):
            raise ValueError(
                'This Labour & Wages entry is tied to a worker. To change its '
                'amount, void it and record a new transaction.')
        from hdc.models.workforce import Worker as _WorkerRow
        for _wr in _existing_worker_rows:
            if _wr.is_void:
                continue
            _kind = (_wr.entry_type or '').strip().lower()
            _worker_parts[_kind] = _worker_parts.get(_kind, 0.0) + float(_wr.amount or 0.0)
        if _worker_parts:
            _worker_row = db.session.get(
                _WorkerRow, int(_existing_worker_rows[0].worker_id or 0))

    # 1. Reverse the old posting.
    void_manual_cash_flow_entry(
        entry,
        reason=f'Amended — {reason_txt}',
        actor=actor,
        commit=False,
        allow_locked_period=False,
    )

    # 2. Post the corrected replacement.
    new_entry, _ = save_manual_cash_flow_entry(
        direction=(direction or entry.direction),
        amount=(amount if amount is not None else entry.amount),
        account_id=(account_id or entry.account_id),
        destination_account_id=(destination_account_id if destination_account_id is not None
                                else entry.destination_account_id),
        category_id=(category_id if category_id is not None else entry.category_id),
        category_name=category_name,
        subcategory_id=(subcategory_id if subcategory_id is not None else entry.subcategory_id),
        subcategory_ids=replacement_subcategory_ids,
        subcategory_name=subcategory_name,
        material_items=material_items,
        party_id=(party_id if party_id is not None else entry.party_id),
        party_name=(party_name if party_name is not None else entry.party_name),
        party_type=(party_type or entry.party_type),
        description=(description if description is not None else entry.description),
        note=(note if note is not None else entry.note),
        reference=(reference if reference is not None else entry.reference),
        date_posted=(date_posted or entry.date_posted),
        actor=actor,
        project_id=(project_id if project_id is not None else entry.project_id),
        stage_id=(stage_id if stage_id is not None else entry.stage_id),
        source_type=entry.source_type,
        attachment=({'uri': entry.attachment_uri, 'name': entry.attachment_name}
                    if entry.attachment_uri else None),
        create_missing=create_missing,
        commit=False,
        # The project / stage carried over from the original row is trusted
        # as-is; a deliberately re-picked one still goes through the normal
        # form path (and therefore through scope validation).
        validate_scope=(project_id is not None),
        enforce_category_rules=not legacy_metadata_correction,
    )
    new_entry.amends_entry_id = int(entry.id)
    db.session.flush()

    # Carry the worker-ledger mirror onto the replacement (same worker, same
    # components — the amount guard above kept the split valid).
    if (_worker_parts and _worker_row is not None
            and _cf_category_is_worker_wage(new_entry.category)):
        _cf_apply_worker_effect(
            new_entry, _worker_row,
            payment_part=_worker_parts.get('payment', 0.0),
            tip_part=_worker_parts.get('tip', 0.0),
            advance_part=_worker_parts.get('advance', 0.0))

    # 3. Link both ends so the paper trail reads in either direction.
    entry.superseded_by_entry_id = int(new_entry.id)
    entry.void_reason = f'Amended by entry #{new_entry.id} — {reason_txt}'[:300]
    db.session.flush()

    _cf_write_audit(new_entry, 'Amended', before=old_snapshot, after=_cf_snapshot(new_entry),
                    reason=reason_txt, actor=actor)
    db.session.flush()
    if commit:
        db.session.commit()
    return new_entry, entry


def void_manual_cash_flow_entry(entry, reason=None, actor=None, commit=True,
                                allow_locked_period=False):
    """Void an entry and its ledger posting.  The rows are kept, never deleted."""
    if entry is None:
        raise ValueError('Entry not found.')
    if entry.is_void:
        raise ValueError('This entry is already voided.')

    reason_txt = (reason or '').strip() or None
    actor_name = _cf_actor_name(actor)
    if not allow_locked_period:
        assert_period_open(entry.account_id, entry.date_posted, operation='voided')

    before = _cf_snapshot(entry)
    tx = db.session.get(AccountTransaction, entry.account_tx_id) if entry.account_tx_id else None
    if tx is not None and not tx.is_void:
        tx.is_void = True
        tx.voided_at = _pkt_now_naive()
        tx.voided_by = actor_name
        tx.void_reason = (reason_txt or 'Cash flow entry voided')[:300]

    entry.is_void = True
    entry.voided_at = _pkt_now_naive()
    entry.voided_by = actor_name
    entry.void_reason = (reason_txt or 'Voided')[:300]
    entry.updated_by = actor_name
    entry.updated_at = _pkt_now_naive()
    entry.revision = int(entry.revision or 1) + 1
    db.session.flush()

    _cf_write_audit(entry, 'Voided', before=before, after=_cf_snapshot(entry),
                    reason=reason_txt, actor=actor)
    db.session.flush()

    # Keep the loan ledger in step: a voided entry must stop counting towards
    # "how much is still owed" (and say so, rather than disappearing silently).
    try:
        from hdc.services.loans import void_movement_for_entry
        void_movement_for_entry(entry, reason=reason_txt, actor=actor_name, commit=False)
    except ImportError:  # pragma: no cover - loans module always present
        pass

    # Same for the project side: a voided owner receipt must stop counting
    # towards what the project has been paid, or voiding the money would leave
    # the client's outstanding balance understated.
    _cf_sync_project_effect_void(entry, make_void=True, reason=reason_txt)

    # Same for a Labour & Wages entry: its worker-ledger mirror must stop
    # counting as paid when the money is voided.
    _cf_sync_worker_effect_void(entry, make_void=True, reason=reason_txt)
    _cf_sync_settlement_effects_void(entry, make_void=True, reason=reason_txt)

    if commit:
        db.session.commit()
    return entry


def restore_manual_cash_flow_entry(entry, actor=None, commit=True):
    """Bring a voided entry back (only while its financial day is open)."""
    if entry is None:
        raise ValueError('Entry not found.')
    if not entry.is_void:
        raise ValueError('This entry is not voided.')

    assert_period_open(entry.account_id, entry.date_posted, operation='restored')
    actor_name = _cf_actor_name(actor)
    before = _cf_snapshot(entry)

    tx = db.session.get(AccountTransaction, entry.account_tx_id) if entry.account_tx_id else None
    if tx is not None and tx.is_void:
        tx.is_void = False
        tx.voided_at = None
        tx.voided_by = None
        tx.void_reason = None

    entry.is_void = False
    entry.voided_at = None
    entry.voided_by = None
    entry.void_reason = None
    entry.updated_by = actor_name
    entry.updated_at = _pkt_now_naive()
    entry.revision = int(entry.revision or 1) + 1
    db.session.flush()

    _cf_write_audit(entry, 'Restored', before=before, after=_cf_snapshot(entry), actor=actor)
    db.session.flush()

    try:
        from hdc.services.loans import restore_movement_for_entry
        restore_movement_for_entry(entry, commit=False)
    except ImportError:  # pragma: no cover - loans module always present
        pass

    _cf_sync_project_effect_void(entry, make_void=False)
    _cf_sync_worker_effect_void(entry, make_void=False)
    _cf_sync_settlement_effects_void(entry, make_void=False)

    if commit:
        db.session.commit()
    return entry


# ---------------------------------------------------------------------------
# register reads
# ---------------------------------------------------------------------------

def _register_filtered_query(*, date_from=None, date_to=None, account_id=None, direction=None,
                             category_id=None, party_name=None, project_id=None, search=None,
                             include_void=True):
    """The shared register filter set as a query (no ordering/limit applied).

    ``date_from`` / ``date_to`` are inclusive calendar dates; ``date_to`` is
    widened to the end of that day so a same-day entry is never cut off.
    """
    q = CashFlowEntry.query
    if not include_void:
        q = q.filter(CashFlowEntry.is_void == False)  # noqa: E712
    if date_from is not None:
        q = q.filter(CashFlowEntry.date_posted >= datetime.combine(date_from, datetime.min.time()))
    if date_to is not None:
        q = q.filter(CashFlowEntry.date_posted < datetime.combine(date_to, datetime.min.time()) + timedelta(days=1))
    if account_id:
        q = q.filter(or_(CashFlowEntry.account_id == int(account_id),
                         CashFlowEntry.destination_account_id == int(account_id)))
    if direction:
        q = q.filter(CashFlowEntry.direction == _cf_normalize_direction(direction))
    if category_id:
        q = q.filter(CashFlowEntry.category_id == int(category_id))
    if project_id:
        q = q.filter(CashFlowEntry.project_id == int(project_id))
    if party_name:
        like = f'%{party_name.strip()}%'
        q = q.filter(CashFlowEntry.party_name.ilike(like))
    if search:
        like = f'%{search.strip()}%'
        q = q.filter(or_(CashFlowEntry.description.ilike(like),
                         CashFlowEntry.note.ilike(like),
                         CashFlowEntry.reference.ilike(like),
                         CashFlowEntry.party_name.ilike(like),
                         CashFlowEntry.items.any(or_(CashFlowEntryItem.item_name.ilike(like),
                                                     CashFlowEntryItem.specification.ilike(like)))))
    return q


def register_rows(*, date_from=None, date_to=None, account_id=None, direction=None,
                  category_id=None, party_name=None, project_id=None, search=None,
                  include_void=True, limit=500, offset=0):
    """Query the register with the shared filter set, newest first."""
    q = _register_filtered_query(
        date_from=date_from, date_to=date_to, account_id=account_id,
        direction=direction, category_id=category_id, party_name=party_name,
        project_id=project_id, search=search, include_void=include_void)
    q = q.options(
        selectinload(CashFlowEntry.items),
        selectinload(CashFlowEntry.account),
        selectinload(CashFlowEntry.destination_account),
        selectinload(CashFlowEntry.category),
        selectinload(CashFlowEntry.subcategory),
        selectinload(CashFlowEntry.project),
        selectinload(CashFlowEntry.stage))
    q = q.order_by(CashFlowEntry.date_posted.desc(), CashFlowEntry.id.desc())
    if limit:
        q = q.limit(int(limit))
    if offset:
        q = q.offset(int(offset))
    return q.all()


def register_filtered_count(*, date_from=None, date_to=None, account_id=None, direction=None,
                            category_id=None, party_name=None, project_id=None, search=None,
                            include_void=True):
    """How many entries match the register filters (SQL COUNT, no rows loaded)."""
    q = _register_filtered_query(
        date_from=date_from, date_to=date_to, account_id=account_id,
        direction=direction, category_id=category_id, party_name=party_name,
        project_id=project_id, search=search, include_void=include_void)
    return int(q.with_entities(func.count(CashFlowEntry.id)).scalar() or 0)


def register_summary_for_filters(*, date_from=None, date_to=None, account_id=None, direction=None,
                                 category_id=None, party_name=None, project_id=None, search=None):
    """SQL twin of ``register_summary(register_rows(...))`` for the same filters.

    The register page totals a whole filtered history; doing that in Python
    meant loading every entry on every view (the page got slower forever and
    eventually timed out).  Aggregates keep the exact same dict shape and
    semantics: void rows count towards ``count``/``void_count`` but never
    towards money totals, and any non-in/non-out direction is a transfer.
    Amounts prefer the ``amount_minor`` mirror, falling back to rounding the
    legacy float exactly like ``register_summary`` does.
    """
    from sqlalchemy import BigInteger, cast
    minor = cast(func.coalesce(CashFlowEntry.amount_minor,
                               func.round(CashFlowEntry.amount * 100)), BigInteger)
    live = CashFlowEntry.is_void == False  # noqa: E712
    q = _register_filtered_query(
        date_from=date_from, date_to=date_to, account_id=account_id,
        direction=direction, category_id=category_id, party_name=party_name,
        project_id=project_id, search=search, include_void=True)
    count_all, void_count, total_in, total_out, live_total = (
        q.with_entities(
            func.count(CashFlowEntry.id),
            func.coalesce(func.sum(case((CashFlowEntry.is_void == True, 1), else_=0)), 0),  # noqa: E712
            func.coalesce(func.sum(case((and_(live, CashFlowEntry.direction == CF_DIR_IN), minor), else_=0)), 0),
            func.coalesce(func.sum(case((and_(live, CashFlowEntry.direction == CF_DIR_OUT), minor), else_=0)), 0),
            func.coalesce(func.sum(case((live, minor), else_=0)), 0),
        ).one())
    total_in = int(total_in or 0)
    total_out = int(total_out or 0)
    total_transfer = int(live_total or 0) - total_in - total_out
    return {
        'total_in_minor': total_in,
        'total_out_minor': total_out,
        'total_transfer_minor': total_transfer,
        'net_minor': total_in - total_out,
        'total_in': float(from_minor(total_in)),
        'total_out': float(from_minor(total_out)),
        'total_transfer': float(from_minor(total_transfer)),
        'net': float(from_minor(total_in - total_out)),
        'count': int(count_all or 0),
        'void_count': int(void_count or 0),
    }


def register_summary(rows):
    """Totals for a set of register rows (exact, in minor units)."""
    total_in = total_out = total_transfer = 0
    for r in rows or []:
        if r.is_void:
            continue
        minor = int(r.amount_minor if r.amount_minor is not None else to_minor(r.amount or 0))
        if r.direction == CF_DIR_IN:
            total_in += minor
        elif r.direction == CF_DIR_OUT:
            total_out += minor
        else:
            total_transfer += minor
    return {
        'total_in_minor': total_in,
        'total_out_minor': total_out,
        'total_transfer_minor': total_transfer,
        'net_minor': total_in - total_out,
        'total_in': float(from_minor(total_in)),
        'total_out': float(from_minor(total_out)),
        'total_transfer': float(from_minor(total_transfer)),
        'net': float(from_minor(total_in - total_out)),
        'count': len(rows or []),
        'void_count': sum(1 for r in (rows or []) if r.is_void),
    }


def cash_flow_item_dicts(items):
    """Item snapshots for history, export and printable receipts (legacy-safe)."""
    return [dict(subcategory_id=item.subcategory_id, name=item.item_name,
                 quantity=(format(item.quantity, '.3f').rstrip('0').rstrip('.')
                           if item.quantity is not None else ''),
                 unit=item.unit or '',
                 unit_price=(from_minor(item.unit_price_minor)
                             if item.unit_price_minor is not None else None),
                 line_total=(from_minor(item.line_total_minor)
                             if item.line_total_minor is not None else None),
                 specification=item.specification or '') for item in (items or [])]


def register_row_dicts(rows):
    """Rows shaped for templates / CSV (amounts resolved from the minor mirror)."""
    out = []
    for r in rows or []:
        amount = float(from_minor(r.amount_minor)) if r.amount_minor is not None else float(r.amount or 0.0)
        item_names = [str(item.item_name or '').strip()
                      for item in (r.items or []) if str(item.item_name or '').strip()]
        if not item_names and r.subcategory is not None:
            item_names = [(r.subcategory.name or '').strip()] if r.subcategory.name else []
        out.append({
            # lets the list template tag the row for "entered by" lookup
            '_hdc_entity': 'hdc_cash_flow_entry',
            '_hdc_id': r.id,
            'id': r.id,
            'date': (r.date_posted.date() if r.date_posted else None),
            'date_posted': r.date_posted,
            'direction': r.direction,
            'direction_label': CF_DIRECTION_LABELS.get(r.direction, r.direction),
            'amount': amount,
            'amount_minor': r.amount_minor,
            'account': (r.account.name if r.account else ''),
            'account_id': r.account_id,
            'destination_account': (r.destination_account.name if r.destination_account else ''),
            'destination_account_id': r.destination_account_id,
            'category': (r.category.name if r.category else ''),
            'category_id': r.category_id,
            'is_material_purchase': r.direction == CF_DIR_OUT and _supports_multiple_subcategories(r.category),
            'subcategory': ' · '.join(item_names),
            'subcategories': item_names,
            'material_items': cash_flow_item_dicts(r.items),
            'party_name': (r.party_name or ''),
            'party_type': (r.party_type or ''),
            'description': (r.description or ''),
            'note': (r.note or ''),
            'reference': (r.reference or ''),
            'attachment_name': (r.attachment_name or ''),
            'has_attachment': bool(r.attachment_uri),
            'project': (r.project.name if r.project else ''),
            'project_id': r.project_id,
            'stage': (r.stage.name if r.stage else ''),
            'created_by': (r.created_by or ''),
            'is_void': bool(r.is_void),
            'void_reason': (r.void_reason or ''),
            'voided_by': (r.voided_by or ''),
            'amends_entry_id': r.amends_entry_id,
            'superseded_by_entry_id': r.superseded_by_entry_id,
            'revision': r.revision,
            'account_tx_id': r.account_tx_id,
        })
    return out


# ---------------------------------------------------------------------------
# vocabulary (categories / subcategories / parties)
# ---------------------------------------------------------------------------

def category_options(direction=None, active_only=True):
    # selectinload: entry-form templates render each category's subcategories;
    # without this every form render paid one query per category.
    q = CashFlowCategory.query.options(selectinload(CashFlowCategory.subcategories))
    if active_only:
        q = q.filter(CashFlowCategory.is_active == True)  # noqa: E712
    rows = q.order_by(CashFlowCategory.sort_order.asc(), CashFlowCategory.name.asc()).all()
    if direction:
        d = _cf_normalize_direction(direction)
        rows = [r for r in rows if (r.direction or 'both').strip().lower() in ('both', d)]
    return rows


def subcategory_options(category_id, active_only=True):
    q = CashFlowSubcategory.query.filter(CashFlowSubcategory.category_id == int(category_id))
    if active_only:
        q = q.filter(CashFlowSubcategory.is_active == True)  # noqa: E712
    return q.order_by(CashFlowSubcategory.name.asc()).all()


def party_options(active_only=True):
    q = CashFlowParty.query
    if active_only:
        q = q.filter(CashFlowParty.is_active == True)  # noqa: E712
    return q.order_by(CashFlowParty.name.asc()).all()


def _cf_category_is_worker_wage(category):
    """Whether a category pays workers (Labour & Wages) and so needs one.

    A category is a wage category when it is spendable (``out``/``both``) and
    workers are its *only* kind of party — the shipped *Labour & Wages* head.
    Money booked on such a category is a worker payment/advance, so the entry
    must name a real worker and mirror into the labour ledger (see
    ``_cf_apply_worker_effect``).  A category that merely *allows* workers
    among other party types is an ordinary expense head and stays untouched.
    """
    if category is None:
        return False
    direction = (getattr(category, 'direction', '') or '').strip().lower()
    if direction not in ('out', 'both'):
        return False
    return tuple(getattr(category, 'allowed_party_types', ()) or ()) == ('worker',)


def _supports_multiple_subcategories(category):
    """Whether a category's entry can list several named item types."""
    name = ' '.join(str(getattr(category, 'name', '') or '').strip().lower().split())
    return bool(category is not None and name in _MULTI_ITEM_CATEGORY_NAMES)


#: Categories whose money only reaches Project Costs when both a Project and
#: a Stage are picked. The entry form reads this as a *hint* (``cost_hint``)
#: and nudges the operator to pick both — it never blocks the entry.
_COST_HINT_CATEGORIES = frozenset({
    'Fuel & Transport', 'Equipment & Machinery', 'Miscellaneous', 'General Expense',
})


def _category_cost_hint(category):
    """True when booking under this category without Project+Stage would keep
    the amount out of the stage-wise Project Costs view."""
    if category is None:
        return False
    name = (getattr(category, 'name', '') or '').strip()
    direction = (getattr(category, 'direction', '') or 'both').strip().lower()
    return name in _COST_HINT_CATEGORIES and direction in ('out', 'both')


def category_field_rules(category):
    """The field rules a category carries, as a plain dict.

    This is *the* single answer to "which fields does this kind of transaction
    need?" — the entry form renders it as data attributes, the picker filters
    its party options with it and the engine enforces it on POST, so the three
    can never disagree.
    """
    if category is None:
        return {
            'party_mode': 'optional',
            'project_mode': 'optional',
            'party_types': (),
            'loan_effect': '',
            'project_effect': '',
            'worker_wage': False,
            'multiple_subcategories': False,
            'cost_hint': False,
        }
    effect = category.project_effect_value
    material_purchase = _supports_multiple_subcategories(category)
    return {
        'party_mode': ('required' if material_purchase else category.party_mode_value),
        # Required on both receipts and material purchases, even if an older
        # database still has the previous optional/hidden field settings.
        'project_mode': ('required' if effect == 'receipt' or material_purchase else category.project_mode_value),
        'party_types': ('supplier',) if material_purchase else tuple(category.allowed_party_types),
        'loan_effect': (category.loan_effect or '').strip().lower(),
        'project_effect': effect,
        'worker_wage': _cf_category_is_worker_wage(category),
        'multiple_subcategories': material_purchase,
        'cost_hint': _category_cost_hint(category),
    }


def category_rules_map(active_only=True):
    """``{category_id: rules}`` for every category (used by the entry form)."""
    return {int(row.id): category_field_rules(row)
            for row in category_options(active_only=active_only)}


def party_type_allowed(rules, party_type):
    """Is ``party_type`` acceptable for a category carrying ``rules``?

    An empty ``party_types`` means "any".  ``other`` (the type a name typed by
    hand gets) is always acceptable: the restriction is guidance about who this
    kind of transaction is for, never a trap for a name that is not classified
    yet.
    """
    allowed = tuple((rules or {}).get('party_types') or ())
    if not allowed:
        return True
    ptype = (party_type or 'other').strip().lower() or 'other'
    return ptype in allowed or ptype == 'other'


def save_cf_party(name, party_type='other', phone=None, note=None,
                  category_id=None):
    """Get-or-create a party by name (case-insensitive).  Returns ``(row, created)``.

    A generic ``other`` never overwrites a specific classification.  The entry
    form posts the name the user picked and only carries a type when the picker
    could supply one, so treating that default as an instruction would quietly
    re-file a known supplier as "other" every time a payment was recorded
    against them.  An explicit type still wins (that is how a party is
    reclassified), and ``other`` still applies to a party that has none.

    ``category_id`` is the operator's own directory filing (see
    :mod:`hdc.services.party_categories`).  When it is omitted a new party is
    filed under the category that matches its type, so the automatic syncs
    keep landing in the shipped buckets; passing it files the party exactly
    where the form asked.
    """
    nm = (name or '').strip()
    if not nm:
        raise ValueError('Party name is required.')
    ptype = (party_type or 'other').strip().lower() or 'other'
    row = CashFlowParty.query.filter(func.lower(func.trim(CashFlowParty.name)) == nm.lower()).first()
    if row:
        if not row.is_active:
            row.is_active = True
        current = (row.party_type or 'other').strip().lower() or 'other'
        if ptype and ptype != current and (ptype != 'other' or current == 'other'):
            row.party_type = ptype
        if category_id not in (None, ''):
            from hdc.services.party_categories import category_by_id
            cat = category_by_id(category_id)
            if cat is None:
                raise ValueError('Choose a valid party category.')
            row.category_id = int(cat.id)
            row.category_auto = False
        else:
            ensure_party_has_category(row)
        db.session.flush()
        return row, False
    cat = None
    explicit_category = category_id not in (None, '')
    if explicit_category:
        from hdc.services.party_categories import category_by_id
        cat = category_by_id(category_id)
        if cat is None:
            raise ValueError('Choose a valid party category.')
    if cat is None:
        cat = default_party_category_for_type(ptype)
    row = CashFlowParty(name=nm[:160], party_type=ptype, phone=(phone or '').strip() or None,
                        note=(note or '').strip() or None, is_active=True,
                        category_id=(int(cat.id) if cat is not None else None),
                        category_auto=not explicit_category)
    db.session.add(row)
    db.session.flush()
    return row, True


def ensure_party(name, party_type='other', phone=None, note=None, *, reactivate=True):
    """Get-or-create a party for *automatic* syncs (HDC Tools → Parties).

    Like :func:`save_cf_party` but never **reclassifies** a party that
    already has a specific type: an external tool rental whose customer is
    already filed as (say) a lender must not silently become a rental
    customer — and vice versa.  A missing party is created with the given
    type, a party typed ``other`` is upgraded to it, and a deactivated row
    is reactivated by default when new activity happens. Directory-only syncs
    should pass ``reactivate=False`` so an explicit deactivation sticks.
    Returns ``(row, created)``.

    A party's **category** is only ever changed while it is automatic: an
    unfiled row (or one still following its type) is kept in step with the
    type bucket, but once the operator has filed a party by hand (say a lender
    into *Cement Dealers*), a rental sync must not drag it back.
    """
    nm = (name or '').strip()
    if not nm:
        raise ValueError('Party name is required.')
    ptype = (party_type or 'other').strip().lower() or 'other'
    if ptype not in PARTY_TYPE_VALUES:
        ptype = 'other'
    row = CashFlowParty.query.filter(func.lower(func.trim(CashFlowParty.name)) == nm.lower()).first()
    if row:
        # A hidden row is revived only by real activity (reactivate=True).
        # Directory syncs pass reactivate=False so a user's Deactivate sticks.
        if reactivate and not row.is_active:
            row.is_active = True
        current = (row.party_type or 'other').strip().lower() or 'other'
        if current == 'other' and ptype != 'other':
            row.party_type = ptype
        ensure_party_has_category(row)
        db.session.flush()
        return row, False
    cat = default_party_category_for_type(ptype)
    row = CashFlowParty(name=nm[:160], party_type=ptype, phone=(phone or '').strip() or None,
                        note=(note or '').strip() or None, is_active=True,
                        category_id=(int(cat.id) if cat is not None else None),
                        category_auto=True)
    db.session.add(row)
    db.session.flush()
    return row, True


def _ensure_parties_bulk(specs, *, reactivate=True):
    """Batched :func:`ensure_party` for directory sync passes.

    ``specs`` is a list of ``{name, party_type, phone, note}`` dicts.  Returns
    ``[(row, created, was_hidden), ...]`` aligned with ``specs``, with the
    exact ensure/revive/retype/category semantics of :func:`ensure_party` —
    but one name-map query + one category query for the whole batch instead
    of 2-3 queries per name.  The Parties page syncs on every load, so the
    per-name version added ~220 queries to a plain GET.
    """
    from hdc.services.parties import party_category
    from hdc.services.party_categories import category_maps

    by_name = {}
    for row in CashFlowParty.query.all():
        by_name.setdefault((row.name or '').strip().lower(), row)
    _by_id, by_key = category_maps()

    def _cat_for(ptype):
        key = (party_category(ptype) or '').strip().lower()
        return by_key.get(key) if key else None

    out = []
    for spec in specs or []:
        nm = (spec.get('name') or '').strip()
        if not nm:
            out.append((None, False, False))
            continue
        ptype = (spec.get('party_type') or 'other').strip().lower() or 'other'
        if ptype not in PARTY_TYPE_VALUES:
            ptype = 'other'
        row = by_name.get(nm.lower())
        was_hidden = bool(row and not row.is_active)
        if row is not None:
            if reactivate and not row.is_active:
                row.is_active = True
            current = (row.party_type or 'other').strip().lower() or 'other'
            if current == 'other' and ptype != 'other':
                row.party_type = ptype
            cat = _cat_for(row.party_type)
            if cat is not None:
                if row.category_id is None:
                    row.category_id = int(cat.id)
                    row.category_auto = True
                elif row.category_auto is not False:
                    row.category_id = int(cat.id)
            out.append((row, False, was_hidden))
            continue
        cat = _cat_for(ptype)
        row = CashFlowParty(name=nm[:160], party_type=ptype,
                            phone=(spec.get('phone') or '').strip() or None,
                            note=(spec.get('note') or '').strip() or None,
                            is_active=True,
                            category_id=(int(cat.id) if cat is not None else None),
                            category_auto=True)
        db.session.add(row)
        by_name[nm.lower()] = row
        out.append((row, True, False))
    db.session.flush()
    return out


def sync_workers_as_parties(worker_ids=None, *, only_active=False, reactivate=False):
    """File every Worker in the Parties directory as a ``worker`` party.

    Workers were missing from the directory even though advances, payments,
    tips and settlements are all money moving between the company and a named
    person -- so a worker could not be picked on a Party / Person field and the
    Party list never answered "who did we pay this month?".

    Deliberately conservative:

    * **idempotent** — safe to call on every page load; only creates what is
      missing;
    * **non-destructive** — a name that is already filed as (say) a lender is
      left alone (``ensure_party`` never reclassifies a specific type);
    * **reviving** — a deactivated row is reactivated, because the worker is
      still on the books;
    * **renames follow** — when a worker is renamed the *new* name is added,
      and the old party row is left for the entries that already point at it
      (the ledger is immutable, so a rename must not rewrite history).

    Returns ``(created, reactivated, total_workers)``.
    """
    from hdc.models.workforce import Worker

    q = Worker.query
    if worker_ids:
        ids = [int(w) for w in worker_ids if str(w).strip()]
        q = q.filter(Worker.id.in_(ids)) if ids else q.filter(Worker.id == 0)
    if only_active:
        q = q.filter(Worker.active_status == True)  # noqa: E712
    workers = q.order_by(Worker.name.asc()).all()

    specs = []
    for w in workers:
        nm = (w.name or '').strip()
        if not nm:
            continue
        specs.append({
            'name': nm,
            'party_type': 'worker',
            'note': (f"Worker {w.worker_code}" + (f" — {w.role_type}" if w.role_type else ""))[:300],
        })
    created = 0
    reactivated = 0
    for _party, is_new, was_hidden in _ensure_parties_bulk(specs, reactivate=reactivate):
        if is_new:
            created += 1
        elif was_hidden and reactivate:
            reactivated += 1
    return created, reactivated, len(workers)


def seed_cashflow_party_directory(*, include_txn_names=True):
    """Populate the (possibly empty) party directory from the app's own data.

    The Record Money party picker is fed from ``hdc_cash_flow_party``; a fresh
    or imported database can have years of money history but an empty
    directory, which leaves every entry starting from "+ Add New Party" and
    forks one person across spellings.  This idempotent seed fills the
    directory from the masters that already exist — workers (the shared
    sync), project clients, suppliers, subcontractors, office staff — and,
    optionally, the distinct party names already carried on ledger
    transactions.  Returns per-source creation counts; the caller commits.
    """
    from hdc.models.materials import Supplier
    from hdc.models.office import OfficeStaff
    from hdc.models.projects import Project as _Project
    from hdc.models.subcontract import Subcontractor

    counts = {}
    _created, _revived, _total = sync_workers_as_parties()
    counts['workers'] = int(_created or 0)

    def _add(name, ptype, phone=None):
        nm = (name or '').strip()
        if len(nm) < 2 or nm.startswith('#'):
            return 0
        _row, made = ensure_party(nm, ptype, phone=phone)
        return 1 if made else 0

    made = 0
    for (client,) in (db.session.query(_Project.client)
                      .filter(_Project.client.isnot(None)).distinct().all()):
        made += _add(client, 'client')
    counts['clients'] = made

    made = 0
    for sup in Supplier.query.all():
        made += _add(sup.name, 'supplier', phone=sup.phone)
    counts['suppliers'] = made

    made = 0
    for sub in Subcontractor.query.all():
        made += _add(sub.name, 'subcontractor', phone=sub.phone)
    counts['subcontractors'] = made

    made = 0
    for member in OfficeStaff.query.all():
        made += _add(member.name, 'staff', phone=member.phone)
    counts['staff'] = made

    counts['txn_names'] = 0
    if include_txn_names:
        type_by_related = {
            'worker': 'worker', 'supplier': 'supplier',
            'subcontractor': 'subcontractor', 'office_staff': 'staff',
            'project': 'client', 'client': 'client',
        }
        made = 0
        seen = set()
        for pname, related in (
                db.session.query(AccountTransaction.party_name,
                                 AccountTransaction.related_entity_type)
                .filter(AccountTransaction.party_name.isnot(None),
                        AccountTransaction.type.in_(
                            ('party_receipt', 'party_payment', 'payroll',
                             'advance_to_person', 'purchase',
                             'expense_subcontractor',
                             'office_management_payment', 'project_income',
                             'client_payment')))
                .distinct().all()):
            nm = (pname or '').strip()
            ptype = type_by_related.get((related or '').strip().lower(), 'other')
            key = (nm.lower(), ptype)
            if not nm or key in seen or nm.startswith('#'):
                continue
            seen.add(key)
            made += _add(nm, ptype)
        counts['txn_names'] = made
    counts['total'] = int(sum(counts.values()))
    return counts


def backfill_amount_minor(*, limit=None):
    """Fill the exact paisa twin (``amount_minor``) wherever it is missing.

    New engine posts keep the float and its integer minor twin in step
    (:func:`~hdc.utils.money.sync_money_fields`); rows posted before that
    pairing existed — or by direct flows — can carry a NULL twin, which makes
    minor-exact reporting fall back to floats.  This fills every missing twin
    from the stored float amount; amounts themselves are never changed.
    Returns per-table counts; the caller commits.
    """
    done = {}
    for label, model in (('account_txn', AccountTransaction),
                         ('cash_flow_entry', CashFlowEntry)):
        q = model.query.filter(model.amount_minor.is_(None),
                               model.amount.isnot(None))
        if limit:
            q = q.limit(int(limit))
        n = 0
        for row in q.all():
            sync_money_fields(row, 'amount', 'amount_minor')
            n += 1
        db.session.flush()
        done[label] = n
    return done


def save_cf_category(name, direction='both', notes=None, sort_order=0,
                     party_mode=None, project_mode=None, party_types=None,
                     loan_effect=None, project_effect=None):
    """Get-or-create a category by name (case-insensitive).

    ``party_mode`` / ``project_mode`` / ``party_types`` / ``loan_effect`` /
    ``project_effect`` are the field rules (see
    :class:`~hdc.models.cashflow.CashFlowCategory`).  They are applied only on
    create — an existing category keeps the rules the operator set in Settings,
    exactly like ``save_cf_party`` never downgrades a known supplier to
    ``other``.
    """
    nm = (name or '').strip()
    if not nm:
        raise ValueError('Category name is required.')
    d = _cf_normalize_direction(direction)
    if d not in CF_DIRECTIONS:
        d = 'both'
    row = CashFlowCategory.query.filter(func.lower(func.trim(CashFlowCategory.name)) == nm.lower()).first()
    if row:
        if not row.is_active:
            row.is_active = True
        db.session.flush()
        return row, False
    row = CashFlowCategory(name=nm[:120], direction=d, is_active=True,
                           sort_order=int(sort_order or 0), notes=(notes or '').strip() or None,
                           party_mode=_clean_field_mode(party_mode),
                           project_mode=_clean_field_mode(project_mode),
                           party_types=_clean_party_types(party_types),
                           loan_effect=_clean_loan_effect(loan_effect),
                           project_effect=_clean_project_effect(project_effect))
    db.session.add(row)
    db.session.flush()
    return row, True


def _clean_field_mode(value, default=None):
    """Normalise a field mode; ``None`` means "leave it unset".

    Unset is not the same as ``optional``: the shipped defaults are applied once
    to a database using this, and they must never overwrite a rule an operator
    chose in Settings.  The model reads NULL back as ``optional`` for the form.
    """
    mode = (value or '').strip().lower()
    if not mode:
        return default
    return mode if mode in ('none', 'optional', 'required') else default


def _clean_party_types(value):
    if isinstance(value, (list, tuple, set)):
        items = [str(v or '').strip().lower() for v in value]
    else:
        items = [chunk.strip().lower() for chunk in str(value or '').replace(';', ',').split(',')]
    seen = []
    for item in items:
        if item and item not in seen:
            seen.append(item)
    return ','.join(seen) or None


def _clean_loan_effect(value):
    effect = (value or '').strip().lower()
    return effect if effect in LOAN_EFFECTS else None


def _clean_project_effect(value):
    effect = (value or '').strip().lower()
    return effect if effect in PROJECT_EFFECTS else None


def update_cf_category(category, *, name=None, direction=None, notes=None, sort_order=None,
                       party_mode=None, project_mode=None, party_types=None, loan_effect=None,
                       project_effect=None, is_active=None, commit=True):
    """Edit an existing category and its field rules (Settings → Cash Flow).

    Only the keyword arguments actually passed are touched, so the settings
    form can post one panel at a time without clearing the others.
    """
    if category is None:
        raise ValueError('Category not found.')
    if name is not None:
        nm = (name or '').strip()
        if not nm:
            raise ValueError('Category name is required.')
        clash = (CashFlowCategory.query
                 .filter(func.lower(func.trim(CashFlowCategory.name)) == nm.lower(),
                         CashFlowCategory.id != int(category.id))
                 .first())
        if clash is not None:
            raise ValueError(f'A category named "{nm}" already exists.')
        category.name = nm[:120]
    if direction is not None:
        d = _cf_normalize_direction(direction)
        category.direction = d if d in CF_DIRECTIONS else 'both'
    if notes is not None:
        category.notes = (notes or '').strip() or None
    if sort_order is not None:
        try:
            category.sort_order = int(sort_order or 0)
        except (TypeError, ValueError):
            raise ValueError('Sort order must be a whole number.')
    if party_mode is not None:
        category.party_mode = _clean_field_mode(party_mode)
    if project_mode is not None:
        category.project_mode = _clean_field_mode(project_mode)
    if party_types is not None:
        category.party_types = _clean_party_types(party_types)
    if loan_effect is not None:
        category.loan_effect = _clean_loan_effect(loan_effect)
    if project_effect is not None:
        category.project_effect = _clean_project_effect(project_effect)
    if is_active is not None:
        category.is_active = bool(is_active)
    db.session.flush()
    if commit:
        db.session.commit()
    return category


def update_cf_party(party, *, name=None, party_type=None, phone=None, note=None,
                    is_active=None, category_id=None, commit=True):
    """Edit a register party (Settings → Cash Flow).  Only passed fields change.

    ``category_id`` follows the same rule as the other fields — ``None`` keeps
    the current filing — except that an empty string **clears** it, which the
    Party form uses for "Automatic (from the party type)".
    """
    if party is None:
        raise ValueError('Party not found.')
    if name is not None:
        nm = (name or '').strip()
        if not nm:
            raise ValueError('Party name is required.')
        clash = (CashFlowParty.query
                 .filter(func.lower(func.trim(CashFlowParty.name)) == nm.lower(),
                         CashFlowParty.id != int(party.id))
                 .first())
        if clash is not None:
            raise ValueError(f'A party named "{nm}" already exists.')
        party.name = nm[:160]
    if party_type is not None:
        ptype = (party_type or 'other').strip().lower() or 'other'
        if ptype not in PARTY_TYPE_VALUES:
            raise ValueError('Choose a valid party type.')
        party.party_type = ptype
    if phone is not None:
        party.phone = (phone or '').strip()[:40] or None
    if note is not None:
        party.note = (note or '').strip()[:300] or None
    if is_active is not None:
        party.is_active = bool(is_active)
    if category_id is not None:
        from hdc.services.party_categories import category_by_id
        if str(category_id).strip() == '':
            party.category_id = None
            party.category_auto = True
        else:
            cat = category_by_id(category_id)
            if cat is None:
                raise ValueError('Choose a valid party category.')
            party.category_id = int(cat.id)
            party.category_auto = False
    db.session.flush()
    if commit:
        db.session.commit()
    return party


def update_cf_subcategory(subcategory, *, name=None, is_active=None, commit=True):
    """Rename or (de)activate a subcategory (Settings → Cash Flow)."""
    if subcategory is None:
        raise ValueError('Subcategory not found.')
    if name is not None:
        nm = (name or '').strip()
        if not nm:
            raise ValueError('Subcategory name is required.')
        clash = (CashFlowSubcategory.query
                 .filter(CashFlowSubcategory.category_id == int(subcategory.category_id),
                         func.lower(func.trim(CashFlowSubcategory.name)) == nm.lower(),
                         CashFlowSubcategory.id != int(subcategory.id))
                 .first())
        if clash is not None:
            raise ValueError(f'A subcategory named "{nm}" already exists here.')
        subcategory.name = nm[:120]
    if is_active is not None:
        subcategory.is_active = bool(is_active)
    db.session.flush()
    if commit:
        db.session.commit()
    return subcategory


def save_cf_subcategory(category_id, name, notes=None):
    nm = (name or '').strip()
    if not nm:
        raise ValueError('Subcategory name is required.')
    if not category_id:
        raise ValueError('Select a parent category first.')
    row = CashFlowSubcategory.query.filter(
        CashFlowSubcategory.category_id == int(category_id),
        func.lower(func.trim(CashFlowSubcategory.name)) == nm.lower(),
    ).first()
    if row:
        if not row.is_active:
            row.is_active = True
        db.session.flush()
        return row, False
    row = CashFlowSubcategory(category_id=int(category_id), name=nm[:120], is_active=True,
                              notes=(notes or '').strip() or None)
    db.session.add(row)
    db.session.flush()
    return row, True


# ---------------------------------------------------------------------------
# daily reconciliation
# ---------------------------------------------------------------------------

def _money_accounts():
    return [a for a in Account.query.filter(Account.is_void == False).all()  # noqa: E712
            if _cf_is_money_account(a)]


def _tx_minor_expr(column=None):
    """SQL expression giving a transaction's amount in exact minor units.

    Reads must tolerate a row whose ``amount_minor`` mirror is still NULL —
    a database upgraded in place has historical rows written before the
    mirror existed, and the mirror is an optimisation for exact arithmetic,
    not a required field.  When it is absent the value is derived from the
    legacy float column in SQL, so reconciliation is correct on old and new
    data alike without needing a backfill pass.
    """
    from sqlalchemy import Integer, cast

    model = AccountTransaction
    col = column or model.amount_minor
    return func.coalesce(col, cast(func.round(model.amount * 100), Integer))


def _minor_opening_for(account, day):
    """Opening minor balance for ``account`` on ``day``.

    Uses the previous locked day's counted figure when available (that is the
    whole point of the day lock); otherwise falls back to the ledger-derived
    balance at midnight before ``day``.
    """
    prev_day = day - timedelta(days=1)
    prev_pos = (CashDayAccountPosition.query
                .filter(CashDayAccountPosition.account_id == int(account.id),
                        CashDayAccountPosition.position_date <= prev_day,
                        CashDayAccountPosition.is_locked == True)  # noqa: E712
                .order_by(CashDayAccountPosition.position_date.desc())
                .first())
    if prev_pos is not None:
        if prev_pos.counted_minor is not None:
            return int(prev_pos.counted_minor)
        if prev_pos.expected_closing_minor is not None:
            return int(prev_pos.expected_closing_minor)

    opening_minor = int(getattr(account, 'opening_balance_minor', None) or to_minor(account.opening_balance or 0))
    minor_expr = _tx_minor_expr()
    in_sum = db.session.query(func.coalesce(func.sum(minor_expr), 0)).filter(
        AccountTransaction.to_account_id == int(account.id),
        AccountTransaction.is_void == False,  # noqa: E712
        AccountTransaction.date < day,
    ).scalar() or 0
    out_sum = db.session.query(func.coalesce(func.sum(minor_expr), 0)).filter(
        AccountTransaction.from_account_id == int(account.id),
        AccountTransaction.is_void == False,  # noqa: E712
        AccountTransaction.date < day,
    ).scalar() or 0
    return opening_minor + int(in_sum) - int(out_sum)


def _day_movement(account, day):
    """(in, out, transfer_in, transfer_out) in minor units for one account/day."""
    money_ids = {int(a.id) for a in _money_accounts()}

    def _sum(field, extra=None):
        q = db.session.query(func.coalesce(func.sum(_tx_minor_expr()), 0)).filter(
            field == int(account.id),
            AccountTransaction.is_void == False,  # noqa: E712
            AccountTransaction.date == day,
        )
        if extra is not None:
            q = q.filter(extra)
        return int(q.scalar() or 0)

    amount_in = _sum(AccountTransaction.to_account_id,
                     AccountTransaction.type != 'transfer')
    amount_out = _sum(AccountTransaction.from_account_id,
                      AccountTransaction.type != 'transfer')
    t_in = _sum(AccountTransaction.to_account_id,
                AccountTransaction.type == 'transfer')
    t_out = _sum(AccountTransaction.from_account_id,
                 AccountTransaction.type == 'transfer')
    # A transfer between two treasury accounts is internal; when both ends are
    # money accounts the pair nets to zero for the group but still shows per
    # account, which is what the reconciliation grid needs.
    _ = money_ids
    return amount_in, amount_out, t_in, t_out


def day_positions(day, *, refresh=False):
    """Per-account positions for ``day`` (creates the rows on first view)."""
    from flask import has_request_context, request
    from flask_login import current_user
    from types import SimpleNamespace
    from hdc.services.record_permissions import exact_access_enabled
    readonly = (has_request_context() and exact_access_enabled(current_user) and
                request.method in ('GET', 'HEAD', 'OPTIONS'))
    accounts = _money_accounts()
    account_ids = [int(a.id) for a in accounts]
    prev_day = day - timedelta(days=1)

    # Batched inputs — the per-account path this replaced ran ~8 queries per
    # account (position, previous-locked, two opening sums over all history,
    # four movement sums) plus a full account-table load inside every
    # movement call, which made the Accounts hub (yesterday's expected
    # closing) and the day-close screen slower the longer the ledger grew.
    # The arithmetic below is the same per-account logic grouped: opening
    # falls back to each account's latest locked position, else the ledger
    # balance before ``day``; movements split transfer vs ordinary in SQL.
    existing = {}
    prev_locked = {}
    in_before, out_before = {}, {}
    move_in, move_out, move_tin, move_tout = {}, {}, {}, {}
    if account_ids:
        existing = {int(p.account_id): p for p in
                    CashDayAccountPosition.query
                    .filter(CashDayAccountPosition.position_date == day,
                            CashDayAccountPosition.account_id.in_(account_ids))
                    .all()}
        latest_locked = (db.session.query(
                             CashDayAccountPosition.account_id.label('account_id'),
                             func.max(CashDayAccountPosition.position_date).label('max_date'))
                         .filter(CashDayAccountPosition.account_id.in_(account_ids),
                                 CashDayAccountPosition.position_date <= prev_day,
                                 CashDayAccountPosition.is_locked == True)  # noqa: E712
                         .group_by(CashDayAccountPosition.account_id)
                         .subquery())
        for _aid, _counted, _expected in (
                db.session.query(CashDayAccountPosition.account_id,
                                 CashDayAccountPosition.counted_minor,
                                 CashDayAccountPosition.expected_closing_minor)
                .join(latest_locked,
                      and_(CashDayAccountPosition.account_id == latest_locked.c.account_id,
                           CashDayAccountPosition.position_date == latest_locked.c.max_date))
                .filter(CashDayAccountPosition.is_locked == True)  # noqa: E712
                .all()):
            prev_locked[int(_aid)] = (_counted, _expected)

        minor_expr = _tx_minor_expr()
        in_before = {int(a): int(v or 0) for a, v in db.session.query(
            AccountTransaction.to_account_id,
            func.coalesce(func.sum(minor_expr), 0))
            .filter(AccountTransaction.to_account_id.in_(account_ids),
                    AccountTransaction.is_void == False,  # noqa: E712
                    AccountTransaction.date < day)
            .group_by(AccountTransaction.to_account_id).all()}
        out_before = {int(a): int(v or 0) for a, v in db.session.query(
            AccountTransaction.from_account_id,
            func.coalesce(func.sum(minor_expr), 0))
            .filter(AccountTransaction.from_account_id.in_(account_ids),
                    AccountTransaction.is_void == False,  # noqa: E712
                    AccountTransaction.date < day)
            .group_by(AccountTransaction.from_account_id).all()}
        for _aid, _amt, _tfr in (db.session.query(
                AccountTransaction.to_account_id,
                func.coalesce(func.sum(case(
                    (AccountTransaction.type != 'transfer', minor_expr), else_=0)), 0),
                func.coalesce(func.sum(case(
                    (AccountTransaction.type == 'transfer', minor_expr), else_=0)), 0))
            .filter(AccountTransaction.to_account_id.in_(account_ids),
                    AccountTransaction.is_void == False,  # noqa: E712
                    AccountTransaction.date == day)
            .group_by(AccountTransaction.to_account_id).all()):
            move_in[int(_aid)] = int(_amt or 0)
            move_tin[int(_aid)] = int(_tfr or 0)
        for _aid, _amt, _tfr in (db.session.query(
                AccountTransaction.from_account_id,
                func.coalesce(func.sum(case(
                    (AccountTransaction.type != 'transfer', minor_expr), else_=0)), 0),
                func.coalesce(func.sum(case(
                    (AccountTransaction.type == 'transfer', minor_expr), else_=0)), 0))
            .filter(AccountTransaction.from_account_id.in_(account_ids),
                    AccountTransaction.is_void == False,  # noqa: E712
                    AccountTransaction.date == day)
            .group_by(AccountTransaction.from_account_id).all()):
            move_out[int(_aid)] = int(_amt or 0)
            move_tout[int(_aid)] = int(_tfr or 0)

    def _opening_for(acc):
        prev = prev_locked.get(int(acc.id))
        if prev is not None:
            counted, expected_prev = prev
            if counted is not None:
                return int(counted)
            if expected_prev is not None:
                return int(expected_prev)
        opening_minor = int(
            getattr(acc, 'opening_balance_minor', None)
            or to_minor(acc.opening_balance or 0))
        return (opening_minor
                + in_before.get(int(acc.id), 0)
                - out_before.get(int(acc.id), 0))

    positions = []
    for acc in accounts:
        pos = existing.get(int(acc.id))
        opening = _opening_for(acc)
        amount_in = move_in.get(int(acc.id), 0)
        amount_out = move_out.get(int(acc.id), 0)
        t_in = move_tin.get(int(acc.id), 0)
        t_out = move_tout.get(int(acc.id), 0)
        expected = opening + amount_in + t_in - amount_out - t_out

        if readonly:
            saved = pos
            values = {column.key: getattr(saved, column.key) if saved else None
                      for column in CashDayAccountPosition.__table__.columns}
            values.update(position_date=day, account_id=int(acc.id), account=acc, _hdc_row=saved)
            pos = SimpleNamespace(**values)
        elif pos is None:
            # Two operators (or two tabs) opening the same day at the same
            # moment both see "no position yet" and both try to insert one.
            # The unique index on (position_date, account_id) rejects the
            # loser — which must adopt the row the winner wrote, not fail the
            # whole day-close screen with a 500.
            try:
                with db.session.begin_nested():
                    pos = CashDayAccountPosition(position_date=day, account_id=int(acc.id))
                    db.session.add(pos)
            except IntegrityError:
                pos = (CashDayAccountPosition.query
                       .filter(CashDayAccountPosition.position_date == day,
                               CashDayAccountPosition.account_id == int(acc.id))
                       .first())
                if pos is None:
                    raise
        pos.account_name = acc.name
        pos.opening_minor = opening
        pos.amount_in_minor = amount_in
        pos.amount_out_minor = amount_out
        pos.transfer_in_minor = t_in
        pos.transfer_out_minor = t_out
        pos.expected_closing_minor = expected
        if pos.counted_minor is not None:
            pos.difference_minor = int(pos.counted_minor) - expected
        else:
            pos.difference_minor = None
        # keep the float mirrors readable for legacy reports
        for pair in (('opening', opening), ('amount_in', amount_in), ('amount_out', amount_out),
                     ('transfer_in', t_in), ('transfer_out', t_out), ('expected_closing', expected)):
            setattr(pos, pair[0], float(from_minor(pair[1])))
        if pos.counted_minor is not None:
            pos.counted = float(from_minor(pos.counted_minor))
            pos.difference = float(from_minor(pos.difference_minor or 0))
        positions.append(pos)
    if not readonly:
        db.session.flush()
    return positions


def day_totals(positions):
    """Group totals for the reconciliation grid."""
    def s(attr):
        return sum(int(getattr(p, attr) or 0) for p in (positions or []))
    return {
        'opening_minor': s('opening_minor'),
        'amount_in_minor': s('amount_in_minor'),
        'amount_out_minor': s('amount_out_minor'),
        'transfer_in_minor': s('transfer_in_minor'),
        'transfer_out_minor': s('transfer_out_minor'),
        'expected_closing_minor': s('expected_closing_minor'),
        'counted_minor': sum(int(p.counted_minor or 0) for p in (positions or [])
                             if p.counted_minor is not None),
        'difference_minor': sum(int(p.difference_minor or 0) for p in (positions or [])
                                if p.difference_minor is not None),
        'counted_accounts': sum(1 for p in (positions or []) if p.counted_minor is not None),
    }


def save_counted_position(day, account_id, counted, actor=None, commit=True):
    """Enter (or clear) the physically counted closing for one account/day."""
    if is_day_locked(day):
        raise ValueError(f'Financial day {day.isoformat()} is locked. Unlock it first.')
    acc = db.session.get(Account, int(account_id)) if account_id else None
    if not _cf_is_money_account(acc):
        raise ValueError('Select a valid active cash or bank account.')
    positions = day_positions(day)
    pos = next((p for p in positions if int(p.account_id) == int(acc.id)), None)
    if pos is None:
        raise ValueError('Unable to resolve the account position.')
    raw = (str(counted).strip() if counted is not None else '')
    if raw == '':
        pos.counted = None
        pos.counted_minor = None
        pos.difference = None
        pos.difference_minor = None
    else:
        minor = to_minor(raw)
        if minor < 0:
            raise ValueError('Counted amount cannot be negative.')
        pos.counted = float(from_minor(minor))
        pos.counted_minor = int(minor)
        pos.difference_minor = int(minor) - int(pos.expected_closing_minor or 0)
        pos.difference = float(from_minor(pos.difference_minor))
    pos.updated_by = _cf_actor_name(actor)
    pos.updated_at = _pkt_now_naive()
    db.session.flush()
    if commit:
        db.session.commit()
    return pos


def _is_dormant(pos):
    """True when an account had nothing to count: no balance and no movement."""
    return all(int(getattr(pos, attr) or 0) == 0 for attr in (
        'opening_minor', 'amount_in_minor', 'amount_out_minor',
        'transfer_in_minor', 'transfer_out_minor', 'expected_closing_minor',
    ))


def _day_close_difference_threshold():
    """PKR threshold above which a day-close variance needs a reason."""
    try:
        return float(current_app.config.get('HDC_DAY_CLOSE_DIFFERENCE_THRESHOLD', 5000) or 0)
    except Exception:
        return 5000.0


def lock_cash_day(day, actor=None, note=None, confirm_difference=False, commit=True):
    """Verify & lock a financial day; each counted closing carries forward.

    Every money account must have a counted figure.  Where the counted figure
    differs from the ledger-computed closing, an immutable
    :class:`AccountReconciliation` snapshot is written per account so the
    discrepancy is on the record rather than silently absorbed.

    A total variance larger than ``HDC_DAY_CLOSE_DIFFERENCE_THRESHOLD`` (5,000
    PKR by default) is not allowed to be locked until the caller both confirms
    it and writes a reason — the fix for audit 5.6, where a -492,000 PKR
    difference could be locked silently.
    """
    if is_day_locked(day):
        raise ValueError(f'Financial day {day.isoformat()} is already locked.')
    positions = day_positions(day)
    if not positions:
        raise ValueError('No cash or bank accounts to reconcile.')

    # A dormant account (no opening, no movement, nothing expected) has nothing
    # to count, so it is settled at zero instead of blocking the close.  Every
    # account that actually held or moved money still must be counted.
    for pos in positions:
        if pos.counted_minor is None and _is_dormant(pos):
            pos.counted_minor = 0
            pos.counted = 0.0
            pos.difference_minor = 0
            pos.difference = 0.0
    db.session.flush()

    missing = [p.account_name or f'#{p.account_id}' for p in positions if p.counted_minor is None]
    if missing:
        raise ValueError('Enter the counted closing for: ' + ', '.join(missing))

    actor_name = _cf_actor_name(actor)
    now = _pkt_now_naive()
    totals = day_totals(positions)

    # Large-variance gate (audit 5.6 / decision 15.2).  Checked on the totals
    # before anything is written, so a refused close leaves no partial state.
    threshold = _day_close_difference_threshold()
    variance = float(from_minor(int(totals.get('difference_minor') or 0)))
    if threshold > 0 and abs(variance) > threshold:
        if not confirm_difference:
            raise ValueError(
                f'Day difference is {variance:,.2f} PKR, which is more than the '
                f'{threshold:,.0f} PKR threshold. Confirm the difference before locking.'
            )
        if not (note or '').strip():
            raise ValueError(
                f'Day difference is {variance:,.2f} PKR (above the {threshold:,.0f} PKR '
                'threshold) — a written reason is required to lock this day.'
            )

    for pos in positions:
        pos.is_locked = True
        pos.locked_by = actor_name
        pos.locked_at = now
        expected = int(pos.expected_closing_minor or 0)
        counted = int(pos.counted_minor or 0)
        diff = counted - expected
        if diff != 0:
            rec = AccountReconciliation(
                account_id=int(pos.account_id),
                reconciliation_date=day,
                period_start_at=datetime.combine(day, datetime.min.time()),
                period_end_at=datetime.combine(day, datetime.max.time()),
                previous_balance=float(from_minor(int(pos.opening_minor or 0))),
                opening_balance=float(from_minor(int(pos.opening_minor or 0))),
                transaction_in=float(from_minor(int(pos.amount_in_minor or 0) + int(pos.transfer_in_minor or 0))),
                transaction_out=float(from_minor(int(pos.amount_out_minor or 0) + int(pos.transfer_out_minor or 0))),
                expected_balance=float(from_minor(expected)),
                actual_balance=float(from_minor(counted)),
                difference=float(from_minor(diff)),
                final_reconciled_balance=float(from_minor(counted)),
                previous_balance_minor=int(pos.opening_minor or 0),
                opening_balance_minor=int(pos.opening_minor or 0),
                transaction_in_minor=int(pos.amount_in_minor or 0) + int(pos.transfer_in_minor or 0),
                transaction_out_minor=int(pos.amount_out_minor or 0) + int(pos.transfer_out_minor or 0),
                expected_balance_minor=expected,
                actual_balance_minor=counted,
                difference_minor=diff,
                final_reconciled_balance_minor=counted,
                difference_type=('Matched' if diff == 0 else ('Excess' if diff > 0 else 'Loss')),
                status='Reconciled',
                note=(note or '').strip() or f'Day close {day.isoformat()}',
                created_by=actor_name,
                created_at=now,
            )
            db.session.add(rec)
            db.session.flush()

    lock = CashDayLock(
        lock_date=day,
        total_expected=float(from_minor(totals['expected_closing_minor'])),
        total_counted=float(from_minor(totals['counted_minor'])),
        difference=float(from_minor(totals['difference_minor'])),
        note=(note or '').strip() or None,
        locked_by=actor_name,
        locked_at=now,
        updated_at=now,
    )
    db.session.add(lock)
    db.session.flush()
    if commit:
        db.session.commit()
    return lock


def unlock_cash_day(day, commit=True):
    """Re-open a locked day (the reconciliation snapshots are kept)."""
    lock = day_lock_state(day)
    if lock is None:
        raise ValueError(f'Financial day {day.isoformat()} is not locked.')
    for pos in (CashDayAccountPosition.query
                .filter(CashDayAccountPosition.position_date == day).all()):
        pos.is_locked = False
        pos.locked_by = None
        pos.locked_at = None
    db.session.delete(lock)
    db.session.flush()
    if commit:
        db.session.commit()
    return True


def reconcile_account(account_id, day, counted=None, note=None, actor=None, commit=True):
    """Reconcile a single account on ``day`` and return the snapshot row."""
    acc = db.session.get(Account, int(account_id)) if account_id else None
    if not _cf_is_money_account(acc):
        raise ValueError('Select a valid active cash or bank account.')
    if counted is not None:
        save_counted_position(day, acc.id, counted, actor=actor, commit=False)
    positions = day_positions(day)
    pos = next((p for p in positions if int(p.account_id) == int(acc.id)), None)
    if pos is None:
        raise ValueError('Unable to resolve the account position.')
    expected = int(pos.expected_closing_minor or 0)
    counted_minor = int(pos.counted_minor if pos.counted_minor is not None else expected)
    diff = counted_minor - expected
    rec = AccountReconciliation(
        account_id=int(acc.id),
        reconciliation_date=day,
        previous_balance_minor=int(pos.opening_minor or 0),
        opening_balance_minor=int(pos.opening_minor or 0),
        transaction_in_minor=int(pos.amount_in_minor or 0) + int(pos.transfer_in_minor or 0),
        transaction_out_minor=int(pos.amount_out_minor or 0) + int(pos.transfer_out_minor or 0),
        expected_balance_minor=expected,
        actual_balance_minor=counted_minor,
        difference_minor=diff,
        final_reconciled_balance_minor=counted_minor,
        previous_balance=float(from_minor(int(pos.opening_minor or 0))),
        opening_balance=float(from_minor(int(pos.opening_minor or 0))),
        transaction_in=float(from_minor(int(pos.amount_in_minor or 0) + int(pos.transfer_in_minor or 0))),
        transaction_out=float(from_minor(int(pos.amount_out_minor or 0) + int(pos.transfer_out_minor or 0))),
        expected_balance=float(from_minor(expected)),
        actual_balance=float(from_minor(counted_minor)),
        difference=float(from_minor(diff)),
        final_reconciled_balance=float(from_minor(counted_minor)),
        difference_type=('Matched' if diff == 0 else ('Excess' if diff > 0 else 'Loss')),
        status='Reconciled',
        note=(note or '').strip() or None,
        created_by=_cf_actor_name(actor),
        created_at=_pkt_now_naive(),
    )
    db.session.add(rec)
    db.session.flush()
    if commit:
        db.session.commit()
    return rec


# ---------------------------------------------------------------------------
# seed data
# ---------------------------------------------------------------------------

_DEFAULT_CATEGORIES = [
    ('Owner / Client Receipt', 'in', 10),
    ('Scrap & Salvage Sale', 'in', 20),
    ('Loan Received', 'in', 30),
    ('Loan Recovery', 'in', 40),
    ('Other Income', 'in', 50),
    ('Material & Purchase', 'out', 60),
    ('Labour & Wages', 'out', 70),
    ('Subcontractor Payment', 'out', 80),
    ('Fuel & Transport', 'out', 90),
    ('Equipment & Machinery', 'out', 100),
    ('General Expense', 'out', 105),
    ('Office Expense', 'out', 110),
    ('Staff Salary', 'out', 120),
    ('Personal Expense', 'out', 130),
    ('Loan Given', 'out', 140),
    ('Loan Repayment', 'out', 150),
    ('Miscellaneous', 'out', 160),
]

#: Field rules for the seeded categories: ``name -> (party_mode, project_mode,
#: allowed party types, loan effect, project effect)``.  Only ever applied where
#: the column is still empty — an operator's own rule always wins.
_DEFAULT_CATEGORY_RULES = {
    # The four loan movements are the only categories that *require* a party:
    # "Loan Given" to nobody is not a loan.  Everything else keeps the app's
    # existing behaviour (party/project optional) except project receipts and
    # itemised material purchases. Irrelevant context is hidden; the mandatory
    # purchase/receipt rules also apply to older databases via category_field_rules.
    'Owner / Client Receipt': ('optional', 'required', 'client', '', 'receipt'),
    'Scrap & Salvage Sale': ('none', 'none', '', '', ''),
    'Loan Received': ('required', 'none', 'lender', 'take', ''),
    'Loan Recovery': ('required', 'none', 'borrower', 'recover', ''),
    'Other Income': ('optional', 'none', '', '', ''),
    'Material & Purchase': ('required', 'required', 'supplier', '', ''),
    'Labour & Wages': ('optional', 'optional', 'worker', '', ''),
    'Subcontractor Payment': ('optional', 'optional', 'subcontractor', '', ''),
    'Fuel & Transport': ('optional', 'optional', '', '', ''),
    'Equipment & Machinery': ('optional', 'optional', '', '', ''),
    'Office Expense': ('none', 'none', '', '', ''),
    'Staff Salary': ('optional', 'none', 'staff', '', ''),
    'Personal Expense': ('none', 'none', '', '', ''),
    'Loan Given': ('required', 'none', 'borrower', 'give', ''),
    'Loan Repayment': ('required', 'none', 'lender', 'repay', ''),
    'Miscellaneous': ('optional', 'optional', '', '', ''),
    'General Expense': ('optional', 'optional', '', '', ''),
}

_DEFAULT_SUBCATEGORIES = {
    'Material & Purchase': ['Cement', 'Steel / Saria', 'Sand / Crush', 'Bricks / Blocks',
                            'Plumbing', 'Electrical', 'Paint & Finish', 'Other Material'],
    'Labour & Wages': ['Mason', 'Labor', 'Carpenter', 'Steel Fixer', 'Electrician',
                       'Plumber', 'Painter', 'Tile Fixer'],
    'Fuel & Transport': ['Diesel / Petrol', 'Vehicle Rent', 'Freight / Cartage', 'Toll & Parking'],
    'Office Expense': ['Rent', 'Utilities', 'Stationery', 'Internet & Phone', 'Tea / Refreshment'],
    'Owner / Client Receipt': ['Project Payment', 'Advance Received', 'Final Settlement'],
    'Loan Received': ['Bank Loan', 'Personal Loan', 'Director Loan'],
    'Loan Given': ['Personal Loan', 'Business Loan'],
    'Loan Repayment': ['Principal', 'Principal + Interest'],
    'Loan Recovery': ['Principal', 'Principal + Interest'],
}


def _ensure_general_expense_category():
    """Add the shipped ``General Expense`` category to a database that already
    has categories (the early-return in :func:`ensure_cashflow_seed_data`
    means the create-list never runs again there).

    Additive only: skipped entirely when a row with that name exists in any
    state, so an operator who deactivated the category keeps it deactivated.
    Returns True when a row was created."""
    existing = CashFlowCategory.query.filter(
        func.lower(func.trim(CashFlowCategory.name)) == 'general expense').first()
    if existing is not None:
        return False
    save_cf_category('General Expense', direction='out', sort_order=105,
                     party_mode='optional', project_mode='optional')
    return True


def ensure_cashflow_seed_data(commit=True):
    """Seed the register's default category / subcategory vocabulary.

    Idempotent: existing names are never duplicated or renamed.  Only runs the
    (slightly more expensive) subcategory pass when the tables are empty, so
    startup cost stays negligible.  The field-rule pass is separate
    (:func:`ensure_category_field_rules`) because it also has to reach a
    database whose categories already exist.
    """
    created = 0
    try:
        if CashFlowCategory.query.first() is not None:
            _ensure_general_expense_category()
            ensure_category_field_rules(commit=False)
            if commit:
                db.session.commit()
            return 0
        for name, direction, order in _DEFAULT_CATEGORIES:
            row, is_new = save_cf_category(name, direction=direction, sort_order=order)
            created += 1 if is_new else 0
            for sub_name in _DEFAULT_SUBCATEGORIES.get(name, []):
                save_cf_subcategory(row.id, sub_name)
        ensure_category_field_rules(commit=False)
        if commit:
            db.session.commit()
    except Exception:
        try:
            db.session.rollback()
        except Exception:
            pass
        return 0
    return created


def ensure_category_field_rules(commit=True):
    """Apply the default field rules to the shipped categories, once.

    A category that already has any rule (party/project mode, allowed types or a
    loan effect) is left exactly as it is — the operator's settings are the
    source of truth and a deploy must never quietly reset them.
    """
    touched = 0
    try:
        for row in CashFlowCategory.query.all():
            (party_mode, project_mode, party_types,
             loan_effect, project_effect) = _DEFAULT_CATEGORY_RULES.get(
                (row.name or '').strip(), (None, None, None, None, None))
            if (party_mode is None and project_mode is None and party_types is None
                    and loan_effect is None and project_effect is None):
                continue
            dirty = False
            if party_mode is not None and (row.party_mode or '').strip() == '':
                row.party_mode = party_mode
                dirty = True
            if project_mode is not None and (row.project_mode or '').strip() == '':
                row.project_mode = project_mode
                dirty = True
            if party_types is not None and not (row.party_types or '').strip():
                row.party_types = party_types
                dirty = True
            if loan_effect is not None and not (row.loan_effect or '').strip() and loan_effect:
                row.loan_effect = loan_effect
                dirty = True
            # project_effect is behaviour, not preference: an existing database
            # whose owner-receipt category predates this column must still get
            # it, or its receipts keep bypassing the project ledger.
            if project_effect and not (row.project_effect or '').strip():
                row.project_effect = project_effect
                dirty = True
            if dirty:
                touched += 1
        if commit:
            db.session.commit()
    except Exception:
        try:
            db.session.rollback()
        except Exception:
            pass
        return 0
    return touched


def _ensure_cashflow_seed_data():
    """Bootstrap alias (kept separate so the public name stays descriptive)."""
    return ensure_cashflow_seed_data()


def backfill_project_receipt_owner_payments(commit=True, dry_run=False):
    """Create the missing ``OwnerPayment`` for owner receipts posted before the fix.

    Every register entry on a ``project_effect='receipt'`` category that carries
    a project but has no mirrored payment row gets one, so projects recorded
    through the New Transaction form stop reading as unpaid.

    Safe to re-run (each entry is matched by ``source_entry_id``) and safe
    alongside the other two entry surfaces: rows written by the Projects page /
    Accounts quick-post have ``source_entry_id IS NULL`` and their own
    ``owner_payment`` ledger source, so they are never touched and nothing is
    double-counted.  Voided entries are mirrored as voided rows, which keeps the
    two sides consistent rather than quietly resurrecting cancelled money.

    Returns ``{'scanned', 'created', 'skipped'}``; ``dry_run`` reports without
    writing.
    """
    from hdc.models.accounts import OwnerPayment

    receipt_ids = [int(c.id) for c in CashFlowCategory.query
                   .filter(func.lower(func.coalesce(CashFlowCategory.project_effect, '')) == 'receipt')
                   .all()]
    stats = {'scanned': 0, 'created': 0, 'skipped': 0}
    if not receipt_ids:
        return stats

    entries = (CashFlowEntry.query
               .filter(CashFlowEntry.category_id.in_(receipt_ids),
                       CashFlowEntry.project_id.isnot(None))
               .order_by(CashFlowEntry.id.asc())
               .all())
    linked = {int(r.source_entry_id) for r in OwnerPayment.query
              .filter(OwnerPayment.source_entry_id.isnot(None)).all()}

    for entry in entries:
        stats['scanned'] += 1
        if int(entry.id) in linked:
            stats['skipped'] += 1
            continue
        if dry_run:
            stats['created'] += 1
            continue
        row = OwnerPayment(
            project_id=int(entry.project_id),
            amount=float(entry.amount or 0.0),
            date=(entry.date_posted.date() if entry.date_posted else _pkt_today()),
            received_to_account_id=(int(entry.account_id) if entry.account_id else None),
            remarks=((entry.description or '').strip()
                     or f'Cash flow entry #{entry.id}')[:200],
            activity_at=_pkt_now_naive(),
            is_void=bool(entry.is_void),
            void_reason=((entry.void_reason or 'Cash flow entry voided')[:250]
                         if entry.is_void else None),
            voided_at=(entry.voided_at if entry.is_void else None),
            source_entry_id=int(entry.id),
        )
        db.session.add(row)
        stats['created'] += 1

    if stats['created'] and not dry_run:
        db.session.flush()
        if commit:
            db.session.commit()
    return stats


def backfill_transaction_minor_units(batch_commit=True, limit=None):
    """Fill ``AccountTransaction.amount_minor`` for rows that predate the mirror.

    Safe to re-run: rows that already carry a minor value are skipped.
    """
    q = AccountTransaction.query.filter(AccountTransaction.amount_minor.is_(None))
    if limit:
        q = q.limit(int(limit))
    rows = q.all()
    for row in rows:
        sync_money_fields(row, 'amount', 'amount_minor')
    if rows and batch_commit:
        db.session.commit()
    return len(rows)
