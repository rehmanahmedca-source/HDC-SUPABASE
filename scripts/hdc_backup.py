#!/usr/bin/env python3
"""Create, verify, list, prune, and report on Supabase Postgres backups.

Persistent archives are stored in the Supabase backups bucket.  The CLI uses a
PostgreSQL advisory lock and short-lived local scratch files only while building
or verifying an archive.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from sqlalchemy import text  # noqa: E402

from hdc.config import load_settings  # noqa: E402
from hdc.services import backups  # noqa: E402
from hdc.services.backups import (  # noqa: E402
    DEFAULT_KEEP_DAILY, DEFAULT_KEEP_MONTHLY, DEFAULT_KEEP_RECENT,
    DEFAULT_KEEP_WEEKLY, DEFAULT_MAX_AGE_HOURS, DEFAULT_MAX_BYTES,
)

_LOCK_KEY = 0x4844435f4241434B


def human_bytes(value):
    size = float(value or 0)
    for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
        if size < 1024.0 or unit == 'TB':
            return f'{size:,.1f} {unit}' if unit != 'B' else f'{int(size)} B'
        size /= 1024.0
    return f'{size:,.1f} TB'


def resolve(args):
    """Initialize only the Postgres engine; never run web bootstrap."""
    settings = load_settings(instance_dir=args.instance, database_uri=args.database_url)
    from flask import Flask
    from hdc.config import get_flask_config, validate_supabase_configuration
    from hdc.extensions import db
    app = Flask('hdc-backup-cli')
    app.config.update(get_flask_config(settings))
    validate_supabase_configuration(app.config)
    app.extensions['hdc_settings'] = settings
    db.init_app(app)
    app.app_context().push()
    return settings


def emit(payload, as_json):
    if as_json:
        print(json.dumps(payload, indent=2, sort_keys=True, default=str))
    return payload


class BackupLock:
    """Non-blocking PostgreSQL advisory lock shared by scheduled invocations."""

    def __enter__(self):
        from hdc.extensions import db
        self.connection = db.engine.connect()
        acquired = self.connection.execute(
            text('SELECT pg_try_advisory_lock(:lock_key)'), {'lock_key': _LOCK_KEY}
        ).scalar()
        if not acquired:
            self.connection.close()
            self.connection = None
            return None
        return self

    def __exit__(self, *_exc):
        if self.connection is not None:
            try:
                self.connection.execute(
                    text('SELECT pg_advisory_unlock(:lock_key)'), {'lock_key': _LOCK_KEY})
                self.connection.commit()
            finally:
                self.connection.close()
        return False


def _retention_kwargs(args):
    def pick(name, default):
        value = getattr(args, name, None)
        return default if value is None else value
    return {
        'keep_recent': pick('keep_recent', DEFAULT_KEEP_RECENT),
        'keep_daily': pick('keep_daily', DEFAULT_KEEP_DAILY),
        'keep_weekly': pick('keep_weekly', DEFAULT_KEEP_WEEKLY),
        'keep_monthly': pick('keep_monthly', DEFAULT_KEEP_MONTHLY),
        'max_bytes': pick('max_bytes', DEFAULT_MAX_BYTES),
    }


def cmd_create(args):
    settings = resolve(args)
    with BackupLock() as lock:
        if lock is None:
            payload = {'ok': True, 'skipped': True, 'reason': 'another backup is already running'}
            emit(payload, args.json)
            if not args.json:
                print('Backup skipped: another backup is already running.')
            return 0
        name = args.name or backups._backup_filename()
        destination = backups.backup_location(name, settings)
        started = time.time()
        try:
            created = backups._create_backup_zip(
                destination, settings=settings, include_xlsx=not args.no_xlsx,
                include_files=not args.no_files, kind=args.kind)
        except Exception as exc:
            payload = {'ok': False, 'error': str(exc), 'path': destination}
            emit(payload, args.json)
            print(f'Backup FAILED: {exc}', file=sys.stderr)
            return 1
        report = backups._verify_backup_zip(created, settings=settings)
        payload = {
            'ok': bool(report['ok']), 'name': name, 'path': created,
            'bytes': backups.backup_size(created), 'seconds': round(time.time() - started, 2),
            'kind': args.kind, 'tables': report['table_count'],
            'files': report['file_count'], 'errors': report['errors'],
        }
        if not report['ok']:
            emit(payload, args.json)
            print('Backup created but FAILED verification: ' + '; '.join(report['errors']), file=sys.stderr)
            return 1
        if args.prune:
            payload['prune'] = backups._prune_saved_backups_policy(
                settings=settings, **_retention_kwargs(args))
    emit(payload, args.json)
    if not args.json:
        print(f"Backup OK: {payload['name']} ({human_bytes(payload['bytes'])}, "
              f"{payload['tables']} tables, {payload['files']} file(s), {payload['seconds']}s)")
        if payload.get('prune'):
            print(f"  pruned: kept {payload['prune']['kept']}, deleted {payload['prune']['deleted']}")
    return 0


def cmd_prune(args, quiet=False):
    settings = resolve(args)
    info = backups._prune_saved_backups_policy(settings=settings, **_retention_kwargs(args))
    if not quiet:
        emit(info, args.json)
        if not args.json:
            print(f"Retention: kept {info['kept']}, deleted {info['deleted']}, "
                  f"errors {info['errors']} ({human_bytes(info['bytes_before'])} -> "
                  f"{human_bytes(info['bytes_after'])})")
    return 1 if info['errors'] else 0


def cmd_list(args):
    settings = resolve(args)
    rows = backups._list_backups(settings)
    if args.json:
        emit([{k: v for k, v in row.items() if k != 'path'} for row in rows], True)
    elif not rows:
        print('No backups in Supabase Storage')
    else:
        print(f'{len(rows)} backup(s) in Supabase Storage\n')
        print(f"{'name':<52} {'size':>10}  {'taken (PKT)':<20} origin")
        for row in rows:
            print(f"{row['name'][:51]:<52} {human_bytes(row['size']):>10}  "
                  f"{row['moment'].strftime('%Y-%m-%d %H:%M:%S'):<20} "
                  f"{'auto' if row['preflight'] else 'manual'}")
    return 0


def cmd_verify(args):
    worst = 0
    reports = []
    for target in args.paths:
        report = backups._verify_backup_zip(target)
        reports.append(report)
        if not report['ok']:
            worst = 1
    if args.json:
        emit(reports, True)
    else:
        for report in reports:
            if report['ok']:
                note = ' (archive has no checksum manifest)' if report['legacy'] else ''
                print(f"OK   {report['name']} — {report['table_count']} tables, "
                      f"{len(report['entries'])} member(s) checksummed"
                      f"{', taken ' + report['created_at_pkt'] if report['created_at_pkt'] else ''}{note}")
            else:
                print(f"FAIL {report['name']}: " + '; '.join(report['errors']))
            for warning in report['warnings']:
                print(f'       warning: {warning}')
    return worst


def cmd_status(args):
    settings = resolve(args)
    health = backups._backup_health(settings, max_age_hours=args.max_age_hours)
    if args.json:
        emit(health, True)
    else:
        print(f"Backups      : {health['count']} ({human_bytes(health['total_bytes'])})")
        print(f"Newest       : {health['newest'] or '—'}"
              f"{' (' + str(health['age_hours']) + ' h ago)' if health['age_hours'] is not None else ''}")
        print(f"Expected     : every {args.max_age_hours:g} h")
        print(f"Storage      : {health['location']}")
        for warning in health['warnings']:
            print(f'  WARNING    : {warning}')
        print('Status       : ' + ('OK' if health['ok'] else 'NEEDS ATTENTION'))
    return 0 if args.exit_zero or not health['warnings'] else 1


def build_parser():
    parser = argparse.ArgumentParser(prog='hdc_backup.py', description='Supabase Postgres backup operations')
    parser.add_argument('--instance', help='scratch directory override')
    parser.add_argument('--database-url', help='PostgreSQL URL override')
    parser.add_argument('--json', action='store_true', help='machine-readable output')
    subparsers = parser.add_subparsers(dest='command', required=True)
    create = subparsers.add_parser('create', help='take a backup now')
    create.add_argument('--name', help='archive file name (default: generated)')
    create.add_argument('--kind', default='scheduled')
    create.add_argument('--no-xlsx', action='store_true')
    create.add_argument('--no-files', action='store_true')
    create.add_argument('--prune', action='store_true')
    create.set_defaults(func=cmd_create)
    prune = subparsers.add_parser('prune', help='apply retention')
    prune.add_argument('--keep-recent', type=int)
    prune.add_argument('--keep-daily', type=int)
    prune.add_argument('--keep-weekly', type=int)
    prune.add_argument('--keep-monthly', type=int)
    prune.add_argument('--max-bytes', type=int)
    prune.set_defaults(func=cmd_prune)
    listing = subparsers.add_parser('list', help='list saved backups')
    listing.set_defaults(func=cmd_list)
    verify = subparsers.add_parser('verify', help='prove archives are restorable')
    verify.add_argument('paths', nargs='+')
    verify.set_defaults(func=cmd_verify)
    status = subparsers.add_parser('status', help='freshness report')
    status.add_argument('--max-age-hours', type=float, default=DEFAULT_MAX_AGE_HOURS)
    status.add_argument('--exit-zero', action='store_true')
    status.set_defaults(func=cmd_status)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        result = args.func(args)
    except KeyboardInterrupt:  # pragma: no cover - interactive
        print('interrupted', file=sys.stderr)
        return 130
    return result if isinstance(result, int) else 0


if __name__ == '__main__':
    sys.exit(main())
