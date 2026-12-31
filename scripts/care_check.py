#!/usr/bin/env python3
"""Phase 8 care check — quarterly Data-Health-style review, read-only.

    python scripts/care_check.py

Prints the hypercare verdicts (stale usage costs, negative scopes,
over-deliveries, duplicate idempotency keys). When "Stale usage
costs" reads 0 at two consecutive quarterly checks, set
HDC_SKIP_STARTUP_REPAIRS=1 permanently — startup then never rewrites
data (see FRESH_START_PHASE8_DECOMMISSION.md).

Pure SELECTs: safe against production at any time.
"""

import argparse
import json
import os
import sys


def _bootstrap(database_url=None):
    """Initialize only the Postgres engine; never run web bootstrap."""
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
    from hdc.config import load_settings
    from hdc.extensions import db
    from flask import Flask
    from hdc.config import get_flask_config, validate_supabase_configuration

    settings = load_settings(database_uri=database_url
                             or os.environ.get('DATABASE_URL')
                             or os.environ.get('SUPABASE_DB_URL'))
    app = Flask('hdc-care-cli')
    app.config.update(get_flask_config(settings))
    validate_supabase_configuration(app.config)
    app.extensions['hdc_settings'] = settings
    db.init_app(app)
    app.app_context().push()
    import hdc.models  # noqa: F401  (register all mappers)
    return app


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database-url', default=None,
                        help='database URL (default: $DATABASE_URL)')
    parser.add_argument('--json', action='store_true',
                        help='emit JSON instead of text')
    args = parser.parse_args(argv)

    _bootstrap(args.database_url)
    from hdc.services.care import care_summary

    summary = care_summary()
    if args.json:
        print(json.dumps(summary, indent=2, sort_keys=True, default=str))
        return 0

    print('=== HDC care check (read-only) ===')
    for label, value, status in summary['checks']:
        print(f'[{status.upper():9s}] {label}: {value}')
    if summary['stale_sample']:
        print('\nStale usage sample (first rows a repair would re-price):')
        for row in summary['stale_sample']:
            print(f"  usage #{row['usage_id']} (PO #{row['po_id']}), "
                  f"qty {row['quantity']}: stored Rs "
                  f"{row['stored_minor'] / 100:,.2f} vs expected Rs "
                  f"{row['expected_minor'] / 100:,.2f}")
    ready = ('READY to set HDC_SKIP_STARTUP_REPAIRS=1'
             if summary['heal_retirement_ready']
             else 'NOT ready — startup repair still has rows to fix; '
                  'leave HDC_SKIP_STARTUP_REPAIRS unset')
    print(f"\nStartup-heal retirement: {ready}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
