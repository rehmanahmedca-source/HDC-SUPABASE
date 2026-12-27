"""PostgreSQL dump / Storage backup restore safety gates.

Persistent archives live in the fake private Storage transport; local files
here are only scratch inputs for corrupt-dump and unsafe-archive checks.
Every rejected restore must leave the live target database untouched.
"""
import io
import zipfile
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import text

from qa_support import IsolatedAppTest
from hdc.core.admin import _restore_from_backup_zip, _restore_from_paths
from hdc.extensions import db
from hdc.models.projects import Project
from hdc.services.backups import (
    BACKUP_MANIFEST_ARCNAME,
    BACKUP_PG_ARCNAME,
    BACKUP_XLSX_ARCNAME,
    _backup_filename,
    _create_backup_zip,
    backup_location,
    materialize_backup,
)


class RecoveryTest(IsolatedAppTest):
    def setUp(self):
        super().setUp()
        with self.app.app_context():
            db.session.add(Project(project_code='SAFE', name='Must survive', client='Owner'))
            db.session.commit()

    def assert_target_survives(self, expected_name='Must survive'):
        with self.app.app_context():
            self.assertEqual(
                Project.query.filter_by(project_code='SAFE').one().name, expected_name)
            self.assertEqual(db.session.execute(text(
                "SELECT COUNT(*) FROM pg_constraint WHERE contype = 'f' AND NOT convalidated"
            )).scalar(), 0)

    def test_corrupt_and_wrong_extension_dumps_rejected_before_replacement(self):
        corrupt = Path(self.tmp.name) / 'corrupt.dump'
        corrupt.write_bytes(b'not a postgresql dump')
        wrong_extension = Path(self.tmp.name) / 'corrupt.db'
        wrong_extension.write_bytes(b'not a postgresql dump')
        empty = Path(self.tmp.name) / 'empty.dump'
        empty.write_bytes(b'')
        for path in (corrupt, wrong_extension, empty):
            with self.subTest(path=path.name), self.app.app_context():
                with self.assertRaises(ValueError):
                    _restore_from_paths(str(path))
                self.assert_target_survives()

    def test_archive_paths_missing_dump_and_corruption_do_not_replace_target(self):
        for name in ('../escape', '/absolute', 'nested/../../escape', '..\\escape', 'no_database.txt'):
            with self.subTest(name=name):
                path = Path(self.tmp.name) / 'bad.zip'
                with zipfile.ZipFile(path, 'w') as archive:
                    archive.writestr(name, b'bad')
                with self.app.app_context():
                    with self.assertRaises(ValueError):
                        _restore_from_backup_zip(str(path))
                self.assert_target_survives()
        manifest_only = Path(self.tmp.name) / 'manifest-only.zip'
        with zipfile.ZipFile(manifest_only, 'w') as archive:
            archive.writestr(BACKUP_MANIFEST_ARCNAME, b'{}')
        with self.app.app_context():
            with self.assertRaises(ValueError):
                _restore_from_backup_zip(str(manifest_only))
        self.assert_target_survives()

    def test_storage_backup_roundtrip_restores_database_changes(self):
        destination = backup_location(_backup_filename())
        with self.app.app_context():
            _create_backup_zip(destination)
        local = Path(self.tmp.name) / 'roundtrip.zip'
        materialize_backup(destination, str(local))
        with zipfile.ZipFile(local) as archive:
            self.assertIn(BACKUP_PG_ARCNAME, archive.namelist())
            self.assertIn(BACKUP_MANIFEST_ARCNAME, archive.namelist())
            self.assertIn(BACKUP_XLSX_ARCNAME, archive.namelist())
            import openpyxl
            workbook = openpyxl.load_workbook(
                io.BytesIO(archive.read(BACKUP_XLSX_ARCNAME)), read_only=True)
            self.assertIn('hdc_project', workbook.sheetnames)
            workbook.close()
        with self.app.app_context():
            Project.query.filter_by(project_code='SAFE').one().name = 'Changed after backup'
            db.session.commit()
            _restore_from_backup_zip(destination)
        self.assert_target_survives()
        self.client = self.app.test_client()
        self.login()
        for page in ('/hdc/projects', '/hdc/workers', '/hdc/accounts',
                     '/hdc/expenses', '/hdc/purchase-v2', '/hdc/reports'):
            self.assertEqual(self.client.get(page).status_code, 200, page)

    def test_backup_names_do_not_collide_within_same_second(self):
        with patch('hdc.services.backups._pkt_now_naive') as now:
            from datetime import datetime
            now.return_value = datetime(2026, 9, 27, 12, 0, 0)
            self.assertNotEqual(_backup_filename(), _backup_filename())
