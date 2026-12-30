#!/usr/bin/env python3
"""Fill the exact paisa twin (``amount_minor``) wherever it is missing.

New postings keep the float ``amount`` and its integer minor twin in step,
but rows posted before that pairing existed (or by direct flows) can carry a
NULL twin, which makes minor-exact reporting fall back to floats.  This
script fills every missing twin from the stored float amount via
:func:`hdc.services.cashflow_register.backfill_amount_minor`; amounts
themselves are never changed.

Dry run is the default and writes nothing::

    python3 scripts/backfill_amount_minor.py

Apply::

    python3 scripts/backfill_amount_minor.py --apply

Run with the same Supabase Postgres environment as the web app.  Take a
PostgreSQL backup first if you want a guaranteed way back.
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from hdc.app import create_app                                     # noqa: E402
from hdc.extensions import db                                      # noqa: E402
from hdc.services.cashflow_register import backfill_amount_minor   # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--apply', action='store_true',
                        help='Write the filled twins (default: dry run).')
    args = parser.parse_args()

    app = create_app()
    with app.app_context():
        from hdc.models.accounts import AccountTransaction
        from hdc.models.cashflow import CashFlowEntry
        pending_txn = AccountTransaction.query.filter(
            AccountTransaction.amount_minor.is_(None),
            AccountTransaction.amount.isnot(None)).count()
        pending_cf = CashFlowEntry.query.filter(
            CashFlowEntry.amount_minor.is_(None),
            CashFlowEntry.amount.isnot(None)).count()
        print(f'missing twins: account_txn={pending_txn} cash_flow_entry={pending_cf}')
        if not args.apply:
            print('result  : dry run -- nothing written. Re-run with --apply.')
            return
        done = backfill_amount_minor()
        db.session.commit()
        print(f'filled      : {done}')


if __name__ == '__main__':
    main()
