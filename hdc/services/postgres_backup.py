"""Postgres logical backup helpers used by the admin backup service.

Logical custom-format dumps are the portable backup unit here; the surrounding
ZIP/manifest format stays familiar to operators.  The PostgreSQL client tools must be installed on the app host
(or supplied by the deployment image).
"""

from __future__ import annotations

import os
import shutil
import subprocess

from sqlalchemy.engine import make_url

from hdc.extensions import db


class PostgresBackupError(RuntimeError):
    pass


def _database_url():
    raw = db.engine.url.render_as_string(hide_password=False)
    url = make_url(raw)
    # Do not put a password in a process argument.  libpq reads PGPASSWORD.
    password = url.password
    url = url.set(drivername='postgresql', password=None)
    return url.render_as_string(hide_password=False), password


def _run(command, *, password=None, input_data=None):
    env = os.environ.copy()
    if password is not None:
        env['PGPASSWORD'] = password
    try:
        result = subprocess.run(
            command, input=input_data, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, env=env, check=False,
        )
    except FileNotFoundError as exc:
        if os.environ.get('VERCEL'):
            raise PostgresBackupError(
                f'PostgreSQL client tool not found: {command[0]}. Vercel '
                'serverless functions cannot run pg_dump/pg_restore; take '
                'backups with scripts/hdc_backup.py from a machine that has '
                'postgresql-client, or use Supabase point-in-time recovery.') from exc
        raise PostgresBackupError(
            f'PostgreSQL client tool not found: {command[0]}. Install '
            'postgresql-client in the deployment image.') from exc
    if result.returncode:
        message = result.stderr.decode('utf-8', errors='replace').strip()
        raise PostgresBackupError(message or f'{command[0]} failed.')
    return result.stdout


def create_dump(path):
    """Write a consistent custom-format dump of the active public schema."""
    url, password = _database_url()
    _run(['pg_dump', '--format=custom', '--schema=public', '--no-owner',
          '--no-privileges', '--file', str(path), url], password=password)
    if not os.path.isfile(path) or os.path.getsize(path) == 0:
        raise PostgresBackupError('pg_dump did not produce a non-empty dump.')
    return path


def dump_table_names(path):
    """Return table names from ``pg_restore --list`` for integrity gating."""
    output = _run(['pg_restore', '--list', str(path)]).decode('utf-8', errors='replace')
    names = set()
    for line in output.splitlines():
        # Custom dump TOC entries look like: 123; 0 12345 TABLE public hdc_user postgres
        parts = line.split()
        if 'TABLE' in parts and 'public' in parts:
            index = parts.index('public')
            if index + 1 < len(parts):
                names.add(parts[index + 1])
    return names


def validate_dump(path, required_tables=()):
    if not os.path.isfile(path):
        raise PostgresBackupError('Backup database dump is missing.')
    names = dump_table_names(path)
    missing = sorted(set(required_tables) - names)
    if missing:
        raise PostgresBackupError(
            'Backup database dump is missing required HDC tables: ' + ', '.join(missing))
    return names


def restore_dump(path):
    """Restore a validated dump into the active Supabase Postgres database."""
    url, password = _database_url()
    _run(['pg_restore', '--exit-on-error', '--clean', '--if-exists',
          '--schema=public', '--no-owner', '--no-privileges',
          '--dbname', url, str(path)], password=password)


def postgres_table_count():
    from sqlalchemy import text
    with db.engine.connect() as connection:
        return int(connection.execute(text("""
            SELECT COUNT(*) FROM information_schema.tables
            WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
        """)).scalar() or 0)
