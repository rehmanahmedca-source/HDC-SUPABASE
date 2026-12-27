"""Safety checks for the explicit SQLite-to-Supabase migration."""

import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from hdc.models.auth import HDCUser
from hdc.models.materials import Supplier
from hdc.models.projects import Project
from scripts.migrate_sqlite_to_supabase import (
    _check_required_legacy_columns,
    columns_to_copy,
    copy_database,
    migration_columns_to_copy,
    migration_value,
)


class MigrationColumnTests(unittest.TestCase):
    def test_user_password_material_is_never_copied(self):
        source_columns = {column.name for column in HDCUser.__table__.columns}
        copied = {column.name for column in columns_to_copy(HDCUser.__table__, source_columns)}
        self.assertNotIn('password_hash', copied)
        self.assertNotIn('password_vault', copied)
        self.assertIn('username', copied)
        self.assertIn('role', copied)
        self.assertIn('permissions_json', copied)

    def test_business_columns_are_preserved(self):
        source_columns = {column.name for column in Project.__table__.columns}
        copied = {column.name for column in columns_to_copy(Project.__table__, source_columns)}
        self.assertEqual(copied, source_columns)
        self.assertIn('project_code', copied)

    def test_legacy_supplier_contact_fields_are_migrated(self):
        source_columns = {column.name for column in Supplier.__table__.columns}
        copied = {column.name for column in columns_to_copy(Supplier.__table__, source_columns)}
        self.assertIn('address', copied)
        self.assertIn('email', copied)

    def test_missing_legacy_defaults_are_supplied_without_copying_credentials(self):
        table = HDCUser.__table__
        source_columns = {'id', 'username', 'password_hash', 'password_vault'}
        columns = migration_columns_to_copy(table, source_columns)
        names = {column.name for column in columns}
        self.assertIn('is_active', names)
        self.assertIn('auth_version', names)
        self.assertNotIn('password_hash', names)
        self.assertNotIn('password_vault', names)
        row = {'id': 7, 'username': 'legacy', 'password_hash': 'secret', 'password_vault': 'secret'}
        values = {column.name: migration_value(column, row, source_columns) for column in columns}
        self.assertIs(values['is_active'], True)
        self.assertEqual(values['auth_version'], 0)

    def test_copy_database_handles_sqlite_cursors_and_empty_legacy_tables(self):
        import sqlite3
        import tempfile
        from unittest.mock import patch
        from sqlalchemy import create_engine
        from hdc.extensions import db

        with tempfile.TemporaryDirectory(prefix='hdc-migration-test-') as tmp:
            source_path = os.path.join(tmp, 'source.db')
            target_path = os.path.join(tmp, 'target.db')
            source = sqlite3.connect(source_path)
            source.execute('CREATE TABLE hdc_user ('
                           'id INTEGER PRIMARY KEY, username VARCHAR(80) NOT NULL, '
                           'password_hash VARCHAR(200), password_vault TEXT)')
            source.executemany(
                'INSERT INTO hdc_user(id, username, password_hash, password_vault) '
                'VALUES (?, ?, ?, ?)',
                [(1, 'legacy-one', 'hash-one', 'vault-one'),
                 (2, 'legacy-two', 'hash-two', 'vault-two')])
            # This table has no rows and lacks required business columns.  It
            # must not trigger the nonempty-table backfill validation.
            source.execute('CREATE TABLE hdc_project (id INTEGER PRIMARY KEY)')
            source.commit()
            source.close()

            target_engine = create_engine(f'sqlite:///{target_path}')
            db.metadata.create_all(target_engine)
            target_engine.dispose()
            with patch('scripts.migrate_sqlite_to_supabase.drop_foreign_keys', return_value=[]), \
                 patch('scripts.migrate_sqlite_to_supabase.restore_foreign_keys'), \
                 patch('scripts.migrate_sqlite_to_supabase.reset_sequences'):
                copied = copy_database(source_path, f'sqlite:///{target_path}', batch_size=1)

            target = sqlite3.connect(target_path)
            self.assertEqual(copied.get('hdc_user'), 2)
            self.assertEqual(target.execute('SELECT COUNT(*) FROM hdc_user').fetchone()[0], 2)
            self.assertEqual(target.execute('SELECT COUNT(*) FROM hdc_project').fetchone()[0], 0)
            self.assertEqual(target.execute(
                'SELECT COUNT(*) FROM hdc_user WHERE password_hash IS NOT NULL '
                'OR password_vault IS NOT NULL').fetchone()[0], 0)
            target.close()

    def test_required_column_without_a_default_fails_before_copy(self):
        table = Project.__table__
        with self.assertRaisesRegex(ValueError, 'hdc_project.project_code'):
            _check_required_legacy_columns(table, {'id', 'name'})


if __name__ == '__main__':
    unittest.main()
