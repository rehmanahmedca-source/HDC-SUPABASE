"""Fresh Start Phase 1 — versioned migration runner (hdc.services.migrations).

Pins the deploy-time migration contract that replaces startup heals:
ordered application, per-migration transactions, idempotent re-runs,
dry-run reporting, and hard failure on checksum drift or a missing
applied-migration file. Runs against scratch databases on the same
disposable PostgreSQL the app fixture uses.
"""

import tempfile
from pathlib import Path

import psycopg

from hdc.services.migrations import (
    MigrationError, apply_pending, load_migrations,
)
from tests.qa_support import IsolatedAppTest


def _scratch(test, name):
    from scripts.restore_drill import with_db_name
    from tests import qa_support
    source = (test.app.config.get('SQLALCHEMY_DATABASE_URI') or '')
    if not source.startswith('postgresql'):
        source = qa_support._TEST_URI or qa_support._start_postgres()
    from hdc.services.migrations import normalize_url
    source = normalize_url(source)
    maintenance = with_db_name(source, 'postgres')
    with psycopg.connect(maintenance, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
            cur.execute(f'CREATE DATABASE "{name}"')

    def _drop():
        try:
            with psycopg.connect(maintenance, autocommit=True) as conn:
                with conn.cursor() as cur:
                    cur.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        except Exception:
            pass
    test.addCleanup(_drop)
    return with_db_name(source, name)


class MigrationsTest(IsolatedAppTest):
    def test_apply_rerun_dryrun_and_drift_guards(self):
        scratch = _scratch(self, 'hdc_mig_testdb')
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        mdir = Path(tmp.name)
        (mdir / '0001_create_widgets.sql').write_text(
            'CREATE TABLE widgets (id INT PRIMARY KEY, name TEXT);')
        (mdir / '0002_seed_widgets.sql').write_text(
            "INSERT INTO widgets VALUES (1, 'a'), (2, 'b');")

        migrations = load_migrations(mdir)
        self.assertEqual([m.version for m in migrations],
                         ['0001_create_widgets', '0002_seed_widgets'])

        with psycopg.connect(scratch) as conn:
            # Dry-run first: reports pending, creates nothing but tracking.
            report = apply_pending(conn, migrations, dry_run=True)
            self.assertEqual(report['applied'], [])
            self.assertEqual(report['pending'],
                             ['0001_create_widgets', '0002_seed_widgets'])
            exists = conn.execute(
                "SELECT to_regclass('public.widgets')").fetchone()[0]
            self.assertIsNone(exists)

            # Real run applies in order; seeded rows are present.
            report = apply_pending(conn, migrations)
            self.assertEqual(report['applied'],
                             ['0001_create_widgets', '0002_seed_widgets'])
            count = conn.execute('SELECT count(*) FROM widgets').fetchone()[0]
            self.assertEqual(count, 2)
            conn.commit()

            # Re-run is a no-op (idempotent).
            report = apply_pending(conn, migrations)
            self.assertEqual(report['applied'], [])
            self.assertEqual(report['already_applied'],
                             ['0001_create_widgets', '0002_seed_widgets'])

            # Editing an applied migration is a hard error.
            (mdir / '0001_create_widgets.sql').write_text(
                'CREATE TABLE widgets (id INT PRIMARY KEY, name TEXT);\n-- tampered')
            with self.assertRaises(MigrationError):
                apply_pending(conn, load_migrations(mdir))

            # Deleting an applied migration file is a hard error too.
            (mdir / '0002_seed_widgets.sql').unlink()
            with self.assertRaises(MigrationError):
                apply_pending(conn, load_migrations(mdir))

    def test_bad_filenames_are_refused(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        Path(tmp.name, 'notes.sql').write_text('SELECT 1;')
        with self.assertRaises(MigrationError):
            load_migrations(tmp.name)

    def test_repo_baseline_migration_applies_cleanly(self):
        scratch = _scratch(self, 'hdc_mig_baselinedb')
        # Production prerequisite: 0002 FK-references hdc_project.
        # The scratch DB starts empty, so stand in a minimal stub.
        with psycopg.connect(scratch, autocommit=True) as conn:
            conn.execute('CREATE TABLE hdc_project (id BIGINT PRIMARY KEY)')
        repo_migrations = Path(__file__).resolve().parents[1] / 'migrations'
        migrations = load_migrations(repo_migrations)
        self.assertEqual([m.version for m in migrations],
                         ['0001_baseline', '0002_persons',
                          '0003_person_source'])
        with psycopg.connect(scratch) as conn:
            report = apply_pending(conn, migrations)
            tables = conn.execute(
                "SELECT count(*) FROM information_schema.tables "
                "WHERE table_schema='public' AND table_name IN "
                "('hdc_person','hdc_person_role','hdc_project_team')"
            ).fetchone()[0]
        self.assertEqual(report['applied'],
                         ['0001_baseline', '0002_persons',
                          '0003_person_source'])
        self.assertEqual(tables, 3)
        with psycopg.connect(scratch) as conn:
            cols = conn.execute(
                "SELECT count(*) FROM information_schema.columns "
                "WHERE table_name='hdc_person_role' AND "
                "column_name IN ('source_legacy_table', "
                "'source_legacy_id')"
            ).fetchone()[0]
        self.assertEqual(cols, 2)
