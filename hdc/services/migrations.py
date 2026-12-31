"""Versioned SQL migrations — applied at deploy time, never at startup.

Fresh Start Phase 1 replaces the runtime self-heal in
``hdc/extensions.py`` (schema healing + backfills on the request
path, PRD W5) with boring, explicit migrations:

- files named ``NNNN_name.sql`` in a migrations directory, applied
  strictly in name order;
- applied versions recorded in ``schema_migrations`` with the
  SHA-256 of the file, so editing an already-applied migration (or
  deleting its file) fails loudly instead of silently drifting;
- each migration runs in its own transaction; a failure rolls back
  that migration and stops the run;
- ``dry_run`` reports what *would* apply without writing anything.

Run via ``scripts/migrate.py`` before deploying new code. Existing
databases adopt the system by applying ``0001_baseline.sql`` (a
marker recording that the pre-existing healed schema is baseline).
"""

import hashlib
import re
from pathlib import Path

__all__ = [
    'MigrationError',
    'Migration',
    'load_migrations',
    'apply_pending',
    'run_migrations',
]

_FILE_RE = re.compile(r'^(\d{4})_[A-Za-z0-9_]+\.sql$')

_TRACKING_DDL = (
    'CREATE TABLE IF NOT EXISTS schema_migrations ('
    ' version TEXT PRIMARY KEY,'
    ' checksum TEXT NOT NULL,'
    ' applied_at TIMESTAMPTZ NOT NULL DEFAULT now())'
)


class MigrationError(RuntimeError):
    pass


class Migration:
    def __init__(self, path):
        self.path = Path(path)
        self.version = self.path.stem
        raw = self.path.read_bytes()
        self.checksum = hashlib.sha256(raw).hexdigest()
        self.sql = raw.decode('utf-8')

    def __repr__(self):
        return f'<Migration {self.version}>'


def load_migrations(directory):
    """All migrations in ``directory``, ordered by file name."""
    directory = Path(directory)
    if not directory.is_dir():
        raise MigrationError(f'Migrations directory not found: {directory}')
    migrations = []
    for path in sorted(directory.glob('*.sql')):
        if not _FILE_RE.match(path.name):
            raise MigrationError(
                f'{path.name} does not look like NNNN_name.sql; '
                'rename it or remove it — migrations are never skipped silently.')
        migrations.append(Migration(path))
    versions = [m.version for m in migrations]
    if len(set(versions)) != len(versions):
        raise MigrationError(f'Duplicate migration versions in {directory}')
    return migrations


def _applied_versions(conn):
    conn.execute(_TRACKING_DDL)
    rows = conn.execute(
        'SELECT version, checksum FROM schema_migrations ORDER BY version'
    ).fetchall()
    return {version: checksum for version, checksum in rows}


def apply_pending(conn, migrations, dry_run=False):
    """Apply every migration not yet recorded in ``schema_migrations``.

    ``conn`` is a psycopg connection. Each migration commits
    separately. Returns a report dict with applied / pending /
    already_applied version lists.
    """
    by_version = {m.version: m for m in migrations}
    applied = _applied_versions(conn)
    conn.commit()

    for version, checksum in sorted(applied.items()):
        current = by_version.get(version)
        if current is None:
            raise MigrationError(
                f'Applied migration {version} is missing from the '
                'migrations directory; restore the file before deploying.')
        if current.checksum != checksum:
            raise MigrationError(
                f'Migration {version} was edited after being applied '
                '(checksum mismatch). Never edit an applied migration; '
                'add a new one instead.')

    pending = [m for m in migrations if m.version not in applied]
    report = {
        'applied': [],
        'pending': [m.version for m in pending],
        'already_applied': sorted(applied),
    }
    if dry_run:
        return report

    for migration in pending:
        try:
            if migration.sql.strip():
                conn.execute(migration.sql)
            conn.execute(
                'INSERT INTO schema_migrations (version, checksum) '
                'VALUES (%s, %s)', (migration.version, migration.checksum))
            conn.commit()
        except Exception as exc:
            conn.rollback()
            raise MigrationError(
                f'Migration {migration.version} failed and was rolled '
                f'back: {exc}') from exc
        report['applied'].append(migration.version)
        report['pending'].remove(migration.version)
    return report


def normalize_url(url):
    """Accept SQLAlchemy-style URLs; psycopg wants a plain libpq URL."""
    url = (url or '').strip()
    for prefix in ('postgresql+psycopg://', 'postgres://'):
        if url.startswith(prefix):
            return 'postgresql://' + url[len(prefix):]
    return url


def run_migrations(database_url, directory, dry_run=False):
    """Connect, apply pending migrations, return the report dict."""
    import psycopg
    migrations = load_migrations(directory)
    with psycopg.connect(normalize_url(database_url)) as conn:
        return apply_pending(conn, migrations, dry_run=dry_run)
