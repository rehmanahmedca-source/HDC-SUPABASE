#!/usr/bin/env python3
"""Phase 7 person ETL CLI — legacy masters -> unified Person.

    python scripts/migrate_persons.py                 # preview only (writes nothing)
    python scripts/migrate_persons.py --apply         # execute the previewed plan

Preview-first, Data-Health style: the default run prints exactly
what would be created/merged and changes nothing. --apply executes
in one transaction and is idempotent (provenance on the role rows).
Legacy tables are never written.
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
    app = Flask('hdc-migrate-persons-cli')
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
    parser.add_argument('--apply', action='store_true',
                        help='execute the plan (default: preview only)')
    args = parser.parse_args(argv)

    _bootstrap(args.database_url)
    from hdc.services.person_migration import apply_migration, plan_migration

    if args.apply:
        summary = apply_migration()
        verb = 'APPLIED'
    else:
        summary, _actions = plan_migration()
        verb = 'PREVIEW (nothing written) — re-run with --apply to execute'
    print(f'=== Person migration {verb} ===')
    print(json.dumps(summary, indent=2, sort_keys=True, default=str))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
