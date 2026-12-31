"""Apply database migrations (Fresh Start Phase 1).

Run at deploy time, BEFORE the new code serves traffic — never from
inside the app's startup path. Prints a JSON report and exits 0
only when every pending migration applied cleanly.

    python scripts/migrate.py --database-url "$DATABASE_URL" [--dry-run]
"""

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hdc.services.migrations import MigrationError, run_migrations  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--database-url',
                        default=os.environ.get('DATABASE_URL')
                        or os.environ.get('SUPABASE_DB_URL'),
                        help='database URL (default: $DATABASE_URL)')
    parser.add_argument('--migrations-dir',
                        default=str(Path(__file__).resolve().parents[1] / 'migrations'),
                        help='directory of NNNN_name.sql files')
    parser.add_argument('--dry-run', action='store_true',
                        help='report what would be applied, write nothing')
    args = parser.parse_args(argv)
    if not args.database_url:
        parser.error('--database-url / $DATABASE_URL is required')
    try:
        report = run_migrations(args.database_url, args.migrations_dir,
                                dry_run=args.dry_run)
    except MigrationError as exc:
        print(json.dumps({'ok': False, 'error': str(exc)}))
        return 2
    report = {'ok': True, **report}
    print(json.dumps(report, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
