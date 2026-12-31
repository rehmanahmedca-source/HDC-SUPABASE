#!/usr/bin/env python3
"""Phase 7 cutover reconciliation CLI — read-only totals report.

    python scripts/cutover_reconciliation.py                  # markdown to stdout
    python scripts/cutover_reconciliation.py --json           # JSON to stdout
    python scripts/cutover_reconciliation.py --output report.md

Pure SELECTs: safe against production at any time. Run it before
the person ETL, after it, and again before flipping
HDC_LEGACY_READONLY — the money/stock groups must not move.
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
    app = Flask('hdc-cutover-cli')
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
                        help='emit JSON instead of markdown')
    parser.add_argument('--output', default=None,
                        help='also write the report to this file')
    args = parser.parse_args(argv)

    _bootstrap(args.database_url)
    from hdc.services.cutover import build_cutover_report, render_markdown

    report = build_cutover_report()
    text = (json.dumps(report, indent=2, sort_keys=True, default=str)
            if args.json else render_markdown(report))
    print(text)
    if args.output:
        with open(args.output, 'w', encoding='utf-8') as fh:
            fh.write(text)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
