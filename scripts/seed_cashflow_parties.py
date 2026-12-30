#!/usr/bin/env python3
"""Fill the Record Money party directory from the app's existing masters.

The Person / Business picker on Record Money is fed from
``hdc_cash_flow_party``.  A database that has money history but no party
directory (fresh install, imported backup, directory never synced) leaves
every entry starting from "+ Add New Party" and forks one person across
spellings.  This script runs the same idempotent seed the entry form runs
when it finds the directory empty
(:func:`hdc.services.cashflow_register.seed_cashflow_party_directory`):
workers, project clients, suppliers, subcontractors, office staff, and the
distinct party names already on ledger transactions.

Dry run is the default and writes nothing::

    python3 scripts/seed_cashflow_parties.py

Apply::

    python3 scripts/seed_cashflow_parties.py --apply

Run with the same Supabase Postgres environment as the web app.
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from hdc.app import create_app                                     # noqa: E402
from hdc.extensions import db                                      # noqa: E402
from hdc.services.cashflow_register import (                       # noqa: E402
    seed_cashflow_party_directory,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--apply', action='store_true',
                        help='Write the new parties (default: dry run).')
    args = parser.parse_args()

    app = create_app()
    with app.app_context():
        from hdc.models.cashflow import CashFlowParty
        before = CashFlowParty.query.count()
        print(f'parties before: {before}')
        if not args.apply:
            print('result  : dry run -- nothing written. Re-run with --apply.')
            return
        counts = seed_cashflow_party_directory()
        db.session.commit()
        after = CashFlowParty.query.count()
        print(f'created     : {counts}')
        print(f'parties now : {after} (+{after - before})')


if __name__ == '__main__':
    main()
