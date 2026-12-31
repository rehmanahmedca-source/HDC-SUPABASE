"""Fresh Start Phase 0 — automated restore rehearsal (scripts/restore_drill.py).

BACKUPS.md's drill was manual; this proves the one-command version:
dump the fixture database (the app's full 95-table schema), restore
into a scratch database on the same disposable server, and require
every table's row count to match exactly. Also pins the safety
guards: never the source database, never a non-scratch target name.
"""

import unittest

from tests.qa_support import IsolatedAppTest


def _source_uri(test):
    from scripts.restore_drill import normalize_url
    uri = (test.app.config.get('SQLALCHEMY_DATABASE_URI') or '')
    if not uri.startswith('postgresql'):
        from tests import qa_support
        uri = qa_support._TEST_URI or qa_support._start_postgres()
    return normalize_url(uri)


def _scratch(test, source_uri):
    """Create (once) and return a scratch database URL on the same server."""
    import psycopg
    from scripts.restore_drill import with_db_name
    name = 'hdc_restore_drill_testdb'
    maintenance = with_db_name(source_uri, 'postgres')
    with psycopg.connect(maintenance, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
            cur.execute(f'CREATE DATABASE "{name}"')
    test.addCleanup(_drop_scratch, maintenance, name)
    return with_db_name(source_uri, name)


def _drop_scratch(maintenance_url, name):
    import psycopg
    try:
        with psycopg.connect(maintenance_url, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
    except Exception:
        pass


class RestoreDrillTest(IsolatedAppTest):
    def test_drill_round_trips_every_table_count(self):
        from hdc.extensions import db
        from hdc.models import Project
        from scripts.restore_drill import run_drill, table_counts

        with self.app.app_context():
            db.session.add(Project(name='Drill Site', project_code='DRILL-01'))
            db.session.commit()

        source = _source_uri(self)
        scratch = _scratch(self, source)
        self.assertGreaterEqual(table_counts(source)['hdc_project'], 1)

        report = run_drill(source, scratch)
        self.assertTrue(report['ok'], report['mismatched_tables'])
        self.assertEqual(report['mismatched_tables'], {})
        self.assertGreaterEqual(report['tables_compared'], 90)
        self.assertEqual(report['source_rows_total'],
                         report['restored_rows_total'])
        self.assertGreater(report['source_rows_total'], 0)
        self.assertEqual(len(report['dump_sha256']), 64)

    def test_guards_refuse_unsafe_targets(self):
        from scripts.restore_drill import DrillError, run_drill, with_db_name

        source = _source_uri(self)
        # Never over the source itself.
        with self.assertRaises(DrillError):
            run_drill(source, source)
        # Never a target whose name does not say "scratch".
        with self.assertRaises(DrillError):
            run_drill(source, with_db_name(source, 'hdc_production'))
        with self.assertRaises(DrillError):
            run_drill(source, with_db_name(source, 'postgres'))


if __name__ == '__main__':
    unittest.main()
