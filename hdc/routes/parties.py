"""HDC routes: Parties — directory, categories + per-party financial ledger.

  /hdc/parties                 ledger-style list, user-defined category cards
  /hdc/parties/<id>            one party's dated transaction statement

Parties live in ``hdc_cash_flow_party`` — the same table the CF Register and
the New Transaction *Party / Person* picker read.  Money lives in
``hdc_account_txn``: a payment tagged with the party name is one ledger row,
so the party statement and Accounts → All Entries show the same entries.

Categories are **data, not code**: they live in ``hdc_party_category`` and are
created, renamed, recoloured, retired and deleted from this page (see
``hdc.services.party_categories``).  The six buckets the directory shipped
with are seeded rows, so the operator can change them like any other.
"""

from datetime import datetime

from flask import flash, redirect, render_template, request, url_for
from flask_login import login_required
from sqlalchemy import func, or_

from hdc.extensions import _money_write_required, db
from hdc.utils.dates import _pkt_today
from hdc.models.accounts import AccountTransaction
from hdc.models.cashflow import CashFlowParty, PartyCategory
from hdc.models.loans import Loan, LoanMovement
from hdc.models.projects import Project
from hdc.services.cashflow_register import (
    party_type_label, save_cf_party, sync_workers_as_parties,
    update_cf_party,
)
from hdc.services.parties import (
    _txn_direction, build_party_directory, ensure_master_for_party,
    party_category_name, party_ledger, party_name_key,
    sync_all_master_parties, sync_project_clients_as_parties,
    type_choice_groups,
)
from hdc.services.party_categories import (
    PARTY_CATEGORY_COLOURS, PARTY_CATEGORY_ICONS, bulk_assign_category,
    category_by_id, delete_party_category,
    effective_party_category, save_party_category, set_party_category_active,
    update_party_category,
)


def _posted_category(form):
    """``category_id`` from a party form: '' = automatic, None = not posted."""
    if 'category_id' not in form:
        return None
    return (form.get('category_id') or '').strip()


def register(app):
    """Register the Parties directory and the per-party ledger."""

    @app.route('/hdc/parties', methods=['GET', 'POST'])
    @login_required
    @_money_write_required()
    def hdc_parties():
        if request.method == 'POST':
            action = (request.form.get('action') or '').strip().lower()
            try:
                if action == 'add_party':
                    row, created = save_cf_party(
                        (request.form.get('name') or '').strip(),
                        party_type=(request.form.get('party_type') or 'other').strip(),
                        phone=(request.form.get('phone') or '').strip() or None,
                        note=(request.form.get('note') or '').strip() or None,
                        category_id=_posted_category(request.form),
                    )
                    # A supplier / subcontractor / office-staff party made here
                    # is immediately usable in Purchases and payments: file the
                    # matching master record in the same commit.
                    master_label = ensure_master_for_party(row)
                    db.session.commit()
                    label = party_type_label(row.party_type)
                    cat = effective_party_category(row)
                    filed = f' under "{cat.name}"' if cat is not None else ''
                    master_note = (f' A {master_label} record was created too, so '
                                   f'they can be used in Purchases and payments right away.'
                                   if master_label else '')
                    if created:
                        hint = (' Use "New Project" on this ledger to create their first project.'
                                if (row.party_type or '').strip().lower() == 'client' else '')
                        flash(f'Party "{row.name}" added as {label}{filed}. It is now '
                              f'available in the Party / Person pickers.{master_note}{hint}', 'success')
                    else:
                        flash(f'That party already existed — it is listed as '
                              f'{label}{filed}.{master_note}', 'info')
                    return redirect(url_for('hdc_party_ledger', party_id=row.id))

                elif action == 'sync_workers':
                    created, reactivated, total = sync_workers_as_parties()
                    db.session.commit()
                    if created or reactivated:
                        flash(f'Workers synced: {created} added, {reactivated} '
                              f're-activated, out of {total} workers on the books.',
                              'success')
                    else:
                        flash(f'All {total} workers are already in the directory.', 'info')

                elif action == 'sync_clients':
                    created, reactivated, total, linked = sync_project_clients_as_parties()
                    db.session.commit()
                    linked_note = (f' {linked} project(s) gained their direct party link.'
                                   if linked else '')
                    if created or reactivated or linked:
                        flash(f'Project clients synced: {created} added, {reactivated} '
                              f're-activated, out of {total} distinct clients on the books.'
                              f'{linked_note}', 'success')
                    else:
                        flash(f'All {total} project clients are already in the directory.', 'info')

                elif action == 'edit_party':
                    party = db.session.get(
                        CashFlowParty, request.form.get('party_id', type=int) or 0)
                    if party is None:
                        flash('Party not found.', 'danger')
                    else:
                        name = (request.form.get('name') or '').strip()
                        ptype = (request.form.get('party_type') or 'other').strip()
                        update_cf_party(
                            party,
                            name=name,
                            party_type=ptype,
                            phone=(request.form.get('phone') or '').strip(),
                            note=(request.form.get('note') or '').strip(),
                            category_id=_posted_category(request.form),
                            commit=False,
                        )
                        master_label = ensure_master_for_party(party)
                        db.session.commit()
                        _master_note = (f' A {master_label} record was created too.'
                                        if master_label else '')
                        flash(f'Party "{party.name}" updated.{_master_note}', 'success')

                elif action == 'toggle_party':
                    party = db.session.get(
                        CashFlowParty, request.form.get('party_id', type=int) or 0)
                    if party is None:
                        flash('Party not found.', 'danger')
                    else:
                        party.is_active = not bool(party.is_active)
                        db.session.commit()
                        if party.is_active:
                            flash(f'"{party.name}" reactivated — it is offered in the pickers again.',
                                  'success')
                        else:
                            flash(f'"{party.name}" deactivated — hidden from new transactions; '
                                  f'existing entries keep pointing at it.', 'success')

                # ── categories: create / rename / retire / delete ─────────
                elif action == 'add_category':
                    cat = save_party_category(
                        (request.form.get('name') or '').strip(),
                        description=(request.form.get('description') or '').strip() or None,
                        icon=(request.form.get('icon') or '').strip() or None,
                        colour=(request.form.get('colour') or '').strip() or None,
                    )
                    db.session.commit()
                    flash(f'Category "{cat.name}" created — it is now a filter card '
                          f'and an option in every party form.', 'success')

                elif action == 'edit_category':
                    cat = db.session.get(
                        PartyCategory, request.form.get('category_id', type=int) or 0)
                    if cat is None:
                        flash('Category not found.', 'danger')
                    else:
                        old_name = cat.name
                        update_party_category(
                            cat,
                            name=(request.form.get('name') or '').strip(),
                            description=(request.form.get('description') or '').strip(),
                            icon=(request.form.get('icon') or '').strip(),
                            colour=(request.form.get('colour') or '').strip(),
                            commit=False,
                        )
                        db.session.commit()
                        flash(f'Category "{old_name}" updated to "{cat.name}" — '
                              f'the parties filed under it stay put.', 'success')

                elif action == 'toggle_category':
                    cat = db.session.get(
                        PartyCategory, request.form.get('category_id', type=int) or 0)
                    if cat is None:
                        flash('Category not found.', 'danger')
                    else:
                        set_party_category_active(cat, not bool(cat.is_active))
                        db.session.commit()
                        if cat.is_active:
                            flash(f'Category "{cat.name}" is active again — offered in '
                                  f'new party forms.', 'success')
                        else:
                            flash(f'Category "{cat.name}" hidden from new assignments. '
                                  f'Parties already filed under it keep their card.',
                                  'success')

                elif action == 'delete_category':
                    cat = db.session.get(
                        PartyCategory, request.form.get('category_id', type=int) or 0)
                    if cat is None:
                        flash('Category not found.', 'danger')
                    else:
                        delete_party_category(cat)
                        db.session.commit()
                        flash(f'Category "{cat.name}" deleted.', 'success')

                elif action == 'assign_category':
                    raw_ids = request.form.getlist('party_ids')
                    category_id = (request.form.get('category_id') or '').strip()
                    cat = category_by_id(category_id) if category_id else None
                    if category_id and cat is None:
                        raise ValueError('Choose a valid category to assign.')
                    updated, missing = bulk_assign_category(raw_ids, cat)
                    db.session.commit()
                    target = f'"{cat.name}"' if cat is not None else 'Automatic (by type)'
                    note = f' ({missing} row(s) were no longer there)' if missing else ''
                    flash(f'{updated} party(ies) filed under {target}.{note}',
                          'success')

                else:
                    flash('Unknown action.', 'danger')
            except ValueError as exc:
                db.session.rollback()
                flash(str(exc), 'danger')
            except Exception as exc:
                db.session.rollback()
                flash(f'Unable to complete the action: {exc}', 'danger')
            return redirect(url_for('hdc_parties'))

        search = (request.args.get('q') or '').strip()
        category = (request.args.get('category') or '').strip().lower()
        status = (request.args.get('status') or '').strip().lower()
        party_id = request.args.get('party_id', type=int)

        sync_results = sync_all_master_parties()
        auto_added, auto_revived, worker_total = sync_results['workers']
        c_added, c_revived, client_total, c_linked = sync_results['clients']
        if (auto_added or auto_revived or c_added or c_revived or c_linked
                or any(int(v[0] or 0) for v in sync_results.values())):
            db.session.commit()

        directory = build_party_directory(
            search=search, category=category, party_id=party_id, status=status)
        directory['counts']['worker_total'] = worker_total
        directory['counts']['auto_added'] = auto_added
        directory['counts']['client_total'] = client_total
        directory['counts']['client_auto_added'] = c_added
        directory['counts']['client_auto_revived'] = c_revived

        categories = directory['categories']
        active_category = next(
            (c for c in categories if c['key'] == category), None)

        return render_template(
            'parties/parties_directory.html',
            rows=directory['rows'],
            rows_matched=directory.get('rows_matched') or 0,
            rows_truncated=bool(directory.get('rows_truncated')),
            counts=directory['counts'],
            categories=categories,
            category=category,
            category_label=(active_category['name'] if active_category
                            else ('Uncategorised' if category == 'uncategorised'
                                  else 'All Parties')),
            party_options=directory['party_options'],
            name_options=directory['name_options'],
            client_name_options=directory.get('client_name_options') or [],
            type_choices=type_choice_groups(),
            category_colours=PARTY_CATEGORY_COLOURS,
            category_icons=PARTY_CATEGORY_ICONS,
            search=search,
            status=status,
            selected_party_id=party_id or '',
        )

    @app.route('/hdc/parties/<int:party_id>')
    @login_required
    def hdc_party_ledger(party_id):
        party = db.session.get(CashFlowParty, int(party_id or 0))
        if party is None:
            flash('Party not found.', 'danger')
            return redirect(url_for('hdc_parties'))

        include_void = (request.args.get('show_voided') or '').strip() in ('1', 'true', 'yes')
        statement = party_ledger(party, include_void=include_void)
        category = effective_party_category(party)
        # Keep the owner-specific shortcuts tied to the *type* (behaviour), not
        # to the operator's category: a lender filed under "Cement Dealers"
        # must still get the loan links.
        type_bucket = (party.party_type or 'other').strip().lower()
        return render_template(
            'parties/party_ledger.html',
            party=party,
            category=(category.key if category is not None else ''),
            category_label=party_category_name(party),
            type_label=party_type_label(party.party_type),
            is_project_owner=(type_bucket == 'client'),
            statement=statement,
            include_void=include_void,
        )

    @app.route('/hdc/parties/<int:party_id>/story')
    @login_required
    def hdc_party_story(party_id):
        """One person's story, told in sequence (Phase 1).

        Money transactions tagged with this party, plus the movements of
        this party's loans, as plain sentences grouped by date (oldest
        first; ``?order=new`` flips it). The transaction behind a loan
        movement is told once — as the loan event — and excluded from the
        plain transaction list so nothing is double-counted. Tool rentals
        are not in this first version (they remain in the Party Ledger's
        rentals section).
        """
        party = db.session.get(CashFlowParty, int(party_id or 0))
        if party is None:
            flash('Party not found.', 'danger')
            return redirect(url_for('hdc_parties'))
        newest_first = (request.args.get('order') or '').strip().lower() == 'new'
        key = party_name_key(party.name)
        name_key = func.lower(func.trim(func.coalesce(Loan.party_name, '')))

        def _rs(value):
            return f"Rs {float(value or 0.0):,.0f}"

        project_names = {int(p.id): (p.name or '') for p in Project.query.all()}
        events = []
        total_in = 0.0
        total_out = 0.0

        def _add(day, kind, badge, icon, title, detail='', seq=5, ref=0):
            if day is None:
                day = _pkt_today()
            elif isinstance(day, datetime):
                day = day.date()
            events.append({'date': day, 'kind': kind, 'badge': badge, 'icon': icon,
                           'title': title, 'detail': detail,
                           'seq': seq, 'ref': int(ref or 0)})

        # Loans first (their postings are excluded from plain txns below).
        loan_txn_ids = set()
        loans = (Loan.query
                 .filter(Loan.status != 'void',
                         or_(Loan.party_id == int(party.id), name_key == key))
                 .all())
        for loan in loans:
            is_taken = (loan.direction or '').strip().lower() == 'received'
            code = loan.loan_code or f'LN-{loan.id}'
            for m in (loan.movements or []):
                if getattr(m, 'is_void', False):
                    continue
                if m.account_txn_id:
                    loan_txn_ids.add(int(m.account_txn_id))
                amount = float(m.amount or 0.0)
                kind = (m.kind or '').strip().lower()
                detail = code
                if float(m.interest_amount or 0.0) > 0:
                    detail += f" · interest {_rs(m.interest_amount)}"
                if kind == 'disbursement' and is_taken:
                    total_in += amount
                    _add(m.date, 'loan taken', 'bg-primary', 'fa-hand-holding-dollar',
                         f"Loan taken — received {_rs(amount)} from {party.name}", detail, seq=0, ref=m.id)
                elif kind == 'disbursement':
                    total_out += amount
                    _add(m.date, 'loan given', 'bg-dark', 'fa-money-bill-transform',
                         f"Loan given — paid {_rs(amount)} to {party.name}", detail, seq=0, ref=m.id)
                elif kind == 'repayment':
                    total_out += amount
                    _add(m.date, 'loan repaid', 'bg-warning text-dark', 'fa-rotate-left',
                         f"Loan repaid — paid {_rs(amount)} to {party.name}", detail, seq=1, ref=m.id)
                elif kind == 'recovery':
                    total_in += amount
                    _add(m.date, 'loan recovered', 'bg-success', 'fa-rotate-right',
                         f"Loan recovered — received {_rs(amount)} from {party.name}", detail, seq=1, ref=m.id)
                elif kind == 'writeoff':
                    _add(m.date, 'write-off', 'bg-secondary', 'fa-ban',
                         f"Loan written off — {_rs(amount)} ({code})", detail, seq=2, ref=m.id)
                else:
                    _add(m.date, 'loan', 'bg-secondary', 'fa-handshake-angle',
                         f"Loan adjustment — {_rs(amount)} ({code})", detail, seq=2, ref=m.id)

        # Plain money transactions tagged with this party (or receipts of
        # projects this party owns), minus the loan postings told above.
        owned_project_ids = [int(p.id) for p in Project.query.filter(
            or_(Project.client_party_id == int(party.id),
                func.lower(func.trim(func.coalesce(Project.client, ''))) == key)).all()]
        conds = [func.lower(func.trim(func.coalesce(AccountTransaction.party_name, ''))) == key]
        if owned_project_ids:
            conds.append(AccountTransaction.project_id.in_(owned_project_ids))
        txns = (AccountTransaction.query
                .filter(AccountTransaction.is_void == False, or_(*conds))  # noqa: E712
                .order_by(AccountTransaction.date.asc(), AccountTransaction.created_at.asc(),
                          AccountTransaction.id.asc())
                .all())
        for txn in txns:
            if int(txn.id or 0) in loan_txn_ids:
                continue
            amount = float(txn.amount or 0.0)
            direction = (_txn_direction(txn.type) or '').strip().lower()
            detail_parts = [(txn.type or '').replace('_', ' ').title()]
            if txn.from_account:
                detail_parts.append(f"from {txn.from_account.name}")
            if txn.to_account:
                detail_parts.append(f"to {txn.to_account.name}")
            if project_names.get(int(txn.project_id or 0)):
                detail_parts.append(project_names[int(txn.project_id)])
            if txn.note:
                detail_parts.append(str(txn.note))
            detail = ' · '.join(p for p in detail_parts if p)
            if direction == 'receive':
                total_in += amount
                _add(txn.date or txn.created_at, 'received', 'bg-success', 'fa-arrow-down',
                     f"Received {_rs(amount)} from {party.name}", detail, seq=3, ref=txn.id)
            elif direction == 'pay':
                total_out += amount
                _add(txn.date or txn.created_at, 'paid', 'bg-warning text-dark', 'fa-arrow-up',
                     f"Paid {_rs(amount)} to {party.name}", detail, seq=3, ref=txn.id)
            else:
                _add(txn.date or txn.created_at, 'transaction', 'bg-secondary', 'fa-list',
                     f"{_rs(amount)} — {party.name}", detail, seq=3, ref=txn.id)

        events.sort(key=lambda e: (e['date'], e['seq'], e['ref']))
        if newest_first:
            events.reverse()
        grouped_events = []
        for event in events:
            if grouped_events and grouped_events[-1][0] == event['date']:
                grouped_events[-1][1].append(event)
            else:
                grouped_events.append((event['date'], [event]))

        net = total_in - total_out
        badges = [
            {'label': 'Received', 'value_text': _rs(total_in), 'cls': 'bg-success'},
            {'label': 'Paid', 'value_text': _rs(total_out), 'cls': 'bg-warning text-dark'},
            {'label': 'Net received' if net >= 0 else 'Net paid',
             'value_text': _rs(abs(net)), 'cls': 'bg-dark'},
        ]
        return render_template(
            'shared/story_timeline.html',
            page_title=f'Story — {party.name}',
            heading='Person Story',
            entity_name=party.name,
            back_url=url_for('hdc_party_ledger', party_id=party.id),
            back_label='Back to Party Ledger',
            badges=badges,
            grouped_events=grouped_events,
            event_count=len(events),
            newest_first=newest_first,
            order_new_url=url_for('hdc_party_story', party_id=party.id, order='new'),
            order_old_url=url_for('hdc_party_story', party_id=party.id),
            switch_options=[(int(p.id), p.name or '') for p in
                            CashFlowParty.query.filter(CashFlowParty.is_active.isnot(False))
                            .order_by(CashFlowParty.name.asc()).all()],
            switch_base='/hdc/parties/{id}/story',
            current_id=int(party.id),
            empty_text='No story yet for this person — money received/paid and loan movements will appear here in date order.',
            note_text='Tool rentals are not in this story yet — they remain in the Party Ledger rentals section. Loan movements are told once (the transaction behind them is not repeated).',
        )
