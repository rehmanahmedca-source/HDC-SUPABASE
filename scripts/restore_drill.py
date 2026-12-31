"""Automated restore rehearsal for HDC backups (Fresh Start Phase 0).

BACKUPS.md §6 drills restores by hand: a backup you have not restored
is a hypothesis. This script makes the drill one command and proves
the round trip end to end:

    SUPABASE_DB_URL=postgresql://... \
        .venv/bin/python scripts/restore_drill.py \
        --target-url postgresql://.../hdc_restore_drill

It dumps the source database (pg_dump, custom format), restores it
into a *scratch* database (pg_restore), then compares per-table row
counts between source and restored copies. Exit 0 only when every
table matches exactly. The JSON report (with the dump's SHA-256) is
printed to stdout — save it with each quarterly drill.

Safety guards (all enforced before anything runs):
- the target database name must look like a scratch database
  (``drill`` / ``scratch`` / ``rehearsal`` / ``restore_test``);
- the target must not be the source database;
- there is deliberately no flag to bypass these checks.

The scratch database must already exist (created empty). The script
never touches the source beyond a read-only dump.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

__all__ = [
    'DrillError',
    'normalize_url',
    'db_name',
    'with_db_name',
    'table_counts',
    'run_drill',
    'main',
]

_SCRATCH_RE = re.compile(r'(drill|scratch|rehearsal|restore_?test)', re.I)


class DrillError(RuntimeError):
    pass


def _pg_binary(name):
    found = shutil.which(name)
    if found:
        return found
    # Fall back to the PostgreSQL binaries bundled with the pgserver
    # test dependency (same resolution qa_support uses for tests).
    try:
        import pgserver
        candidate = Path(pgserver.__file__).parent / 'pginstall' / 'bin' / name
        if candidate.exists():
            return str(candidate)
    except Exception:
        pass
    raise DrillError(f'Could not find {name}; install postgresql-client tools.')


def normalize_url(url):
    """Accept SQLAlchemy-style URLs; return a libpq-clean postgresql:// URL."""
    url = (url or '').strip()
    for prefix in ('postgresql+psycopg://', 'postgres://', 'postgresql://'):
        if url.startswith(prefix):
            return 'postgresql://' + url[len(prefix):]
    return url


def db_name(url):
    path = urlsplit(normalize_url(url)).path
    return path.lstrip('/').split('/')[0]


def with_db_name(url, name):
    parts = urlsplit(normalize_url(url))
    return urlunsplit((parts.scheme, parts.netloc, '/' + name,
                       parts.query, parts.fragment))


def _server_key(url):
    """Identity of the server+dbname pair, for the same-database guard."""
    parts = urlsplit(normalize_url(url))
    return (parts.netloc, parts.path, parts.query)


def table_counts(url):
    """{table_name: row_count} for every BASE TABLE in schema public."""
    import psycopg
    counts = {}
    with psycopg.connect(normalize_url(url)) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_type = 'BASE TABLE' "
                "ORDER BY table_name")
            tables = [row[0] for row in cur.fetchall()]
            for table in tables:
                cur.execute(f'SELECT count(*) FROM "{table}"')
                counts[table] = int(cur.fetchone()[0])
    return counts


def _run(cmd, what):
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or '').strip().splitlines()[-5:]
        raise DrillError(f'{what} failed (exit {proc.returncode}): '
                         + ' | '.join(tail))
    return proc


def _check_guards(source_url, target_url):
    source_url, target_url = normalize_url(source_url), normalize_url(target_url)
    if not db_name(source_url) or not db_name(target_url):
        raise DrillError('Both URLs must name a database.')
    if _server_key(source_url) == _server_key(target_url):
        raise DrillError('Target is the source database — refusing to restore over it.')
    if not _SCRATCH_RE.search(db_name(target_url)):
        raise DrillError(
            f'Target database "{db_name(target_url)}" does not look like a '
            'scratch database (needs drill/scratch/rehearsal/restore_test '
            'in the name). Refusing.')
    return source_url, target_url


def run_drill(source_url, target_url, workdir=None):
    """Dump source, restore into scratch target, compare row counts.

    Returns the report dict; ``ok`` is True only when every table's
    count matches exactly. pg_restore's own exit code is advisory —
    the counts are the verdict (restore emits benign warnings when
    --clean drops objects that do not exist yet on a fresh scratch).
    """
    source_url, target_url = _check_guards(source_url, target_url)
    workdir = Path(workdir) if workdir else Path(tempfile.mkdtemp(prefix='hdc-drill-'))
    workdir.mkdir(parents=True, exist_ok=True)
    dump_path = workdir / 'hdc_drill.dump'

    _run([_pg_binary('pg_dump'), '-Fc', '-f', str(dump_path), source_url],
         'pg_dump')
    sha256 = hashlib.sha256(dump_path.read_bytes()).hexdigest()

    source_counts = table_counts(source_url)

    proc = subprocess.run(
        [_pg_binary('pg_restore'), '--clean', '--if-exists', '--no-owner',
         '-d', target_url, str(dump_path)],
        capture_output=True, text=True, timeout=1800)
    target_counts = table_counts(target_url)

    mismatches = {}
    for table in sorted(set(source_counts) | set(target_counts)):
        s, t = source_counts.get(table), target_counts.get(table)
        if s != t:
            mismatches[table] = {'source': s, 'restored': t}

    return {
        'ok': not mismatches,
        'dump_sha256': sha256,
        'dump_bytes': dump_path.stat().st_size,
        'tables_compared': len(set(source_counts) | set(target_counts)),
        'source_rows_total': sum(source_counts.values()),
        'restored_rows_total': sum(target_counts.values()),
        'mismatched_tables': mismatches,
        'pg_restore_exit': proc.returncode,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--database-url',
                        default=os.environ.get('SUPABASE_DB_URL')
                        or os.environ.get('DATABASE_URL'),
                        help='source database URL (default: SUPABASE_DB_URL)')
    parser.add_argument('--target-url', required=True,
                        help='scratch database URL (must look like a drill DB)')
    parser.add_argument('--workdir', default=None,
                        help='where to write the temporary dump (default: temp dir)')
    args = parser.parse_args(argv)
    if not args.database_url:
        parser.error('--database-url / SUPABASE_DB_URL is required')
    try:
        report = run_drill(args.database_url, args.target_url, args.workdir)
    except DrillError as exc:
        print(json.dumps({'ok': False, 'error': str(exc)}))
        return 2
    print(json.dumps(report, indent=2))
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
