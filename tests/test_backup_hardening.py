"""PostgreSQL dump, Supabase Storage backup, retention and CLI regression tests.

Every persistent archive in these tests lives in the fake private Storage
transport. Local ZIP files are scratch inputs for corruption/safety checks only.
"""

import io
import json
import os
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from qa_support import IsolatedAppTest

from hdc.core.admin import _restore_from_backup_zip
from hdc.extensions import db
from hdc.services import backups, supabase_storage
from hdc.services.backups import (
    BACKUP_JSON_ARCNAME,
    BACKUP_MANIFEST_ARCNAME,
    BACKUP_PG_ARCNAME,
    BACKUP_STAGE_DRAWINGS_ARC,
    BACKUP_TOOL_PHOTOS_ARC,
    PREFLIGHT_PREFIX,
    _backup_health,
    _create_backup_zip,
    _create_preflight_backup,
    _prune_saved_backups_policy,
    _verify_backup_zip,
    backup_location,
)
from hdc.utils.dates import _pkt_now_naive


def _stamp(moment):
    return f"hdc_backup_{moment.strftime('%Y%m%d_%H%M%S')}_t{moment.strftime('%H%M%S')}.zip"


class StorageBackupTest(IsolatedAppTest):
    def _create(self, name='test.zip', **kwargs):
        destination = backup_location(name)
        with self.app.app_context():
            _create_backup_zip(destination, **kwargs)
        return destination

    def _members(self, destination):
        data = supabase_storage.download_remote_uri(destination)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            return {name: archive.read(name) for name in archive.namelist()}

    def _put_backup(self, name, moment=None, size=64):
        del moment  # the archive name is the retention timestamp
        destination = backup_location(name)
        supabase_storage.upload(supabase_storage.bucket('backups'),
                                Path(destination).name, b'x' * size)
        return destination

    def test_archive_records_a_manifest_and_verifies(self):
        destination = self._create(include_xlsx=False, include_files=False)
        members = self._members(destination)
        self.assertIn(BACKUP_PG_ARCNAME, members)
        self.assertIn(BACKUP_MANIFEST_ARCNAME, members)
        report = _verify_backup_zip(destination)
        self.assertTrue(report['ok'], report['errors'])
        self.assertFalse(report['legacy'])
        self.assertIn(BACKUP_PG_ARCNAME, report['entries'])
        self.assertGreater(report['table_count'], 10)
        self.assertEqual(report['kind'], 'manual')

    def test_operator_files_are_backed_up_and_restored_to_storage(self):
        photo_bucket = supabase_storage.bucket('tool_photos')
        drawing_bucket = supabase_storage.bucket('drawings')
        supabase_storage.upload(photo_bucket, 'tool-images/tool-1.webp', b'PHOTO-BYTES')
        supabase_storage.upload(drawing_bucket, 'plan.pdf', b'PDF-BYTES')
        destination = self._create(include_xlsx=False)
        names = set(self._members(destination))
        self.assertIn(f'{BACKUP_TOOL_PHOTOS_ARC}/tool-1.webp', names)
        self.assertIn(f'{BACKUP_STAGE_DRAWINGS_ARC}/plan.pdf', names)

        supabase_storage.delete(photo_bucket, 'tool-images/tool-1.webp')
        supabase_storage.delete(drawing_bucket, 'plan.pdf')
        with self.app.app_context():
            report = _restore_from_backup_zip(destination)
        self.assertEqual(report['copied'], 2, report)
        self.assertEqual(supabase_storage.download(photo_bucket, 'tool-images/tool-1.webp'),
                         b'PHOTO-BYTES')
        self.assertEqual(supabase_storage.download(drawing_bucket, 'plan.pdf'), b'PDF-BYTES')
        self.assertEqual(report['errors'], [])

    def test_remote_destination_removes_temporary_zip(self):
        destination = backup_location('remote-test.zip')
        with self.app.app_context():
            created = _create_backup_zip(destination, include_xlsx=False, include_files=False)
        self.assertEqual(created, destination)
        self.assertTrue(supabase_storage.object_exists(
            supabase_storage.bucket('backups'), 'remote-test.zip'))
        instance_dir = Path(self.app.extensions['hdc_settings'].instance_dir)
        self.assertEqual(list(instance_dir.glob('hdc_remote_backup_*.zip')), [])

    def test_tampered_archive_fails_verification(self):
        destination = self._create(include_xlsx=False, include_files=False)
        members = self._members(destination)
        members[BACKUP_PG_ARCNAME] += b'corruption-after-the-fact'
        tampered = Path(self.tmp.name) / 'tampered.zip'
        with zipfile.ZipFile(tampered, 'w') as output:
            for name, data in members.items():
                output.writestr(name, data)
        report = _verify_backup_zip(str(tampered))
        self.assertFalse(report['ok'])
        self.assertTrue(any('Checksum mismatch' in error for error in report['errors']),
                        report['errors'])

    def test_archive_without_manifest_is_reported_as_legacy(self):
        destination = self._create(include_xlsx=False, include_files=False)
        members = self._members(destination)
        members.pop(BACKUP_MANIFEST_ARCNAME)
        legacy = Path(self.tmp.name) / 'legacy.zip'
        with zipfile.ZipFile(legacy, 'w') as output:
            for name, data in members.items():
                output.writestr(name, data)
        report = _verify_backup_zip(str(legacy))
        self.assertTrue(report['ok'], report['errors'])
        self.assertTrue(report['legacy'])

    def test_unsafe_archives_are_rejected(self):
        bad = Path(self.tmp.name) / 'escape.zip'
        with zipfile.ZipFile(bad, 'w') as archive:
            archive.writestr('../escape.dump', b'nope')
        with self.app.app_context():
            with self.assertRaises(ValueError):
                _restore_from_backup_zip(str(bad))


class BackupRetentionTest(IsolatedAppTest):
    def _put_backup(self, name, size=64):
        supabase_storage.upload(supabase_storage.bucket('backups'), name, b'x' * size)

    def test_ladder_keeps_history_instead_of_only_the_newest(self):
        now = datetime(2026, 3, 31, 2, 0, 0)
        for day in range(60):
            self._put_backup(_stamp(now - timedelta(days=day)))
        with self.app.app_context():
            info = _prune_saved_backups_policy(keep_recent=3, keep_daily=5,
                                               keep_weekly=3, keep_monthly=2)
        remaining = {item['path'].rsplit('/', 1)[-1]
                     for item in supabase_storage.list_objects(supabase_storage.bucket('backups'))}
        self.assertGreater(info['kept'], 5, info)
        self.assertLessEqual(info['kept'], 13, info)
        self.assertEqual(len(remaining), info['kept'])
        self.assertIn(_stamp(now), remaining)
        self.assertTrue(any(_stamp(now - timedelta(days=day)) in remaining
                            for day in range(30, 60)), remaining)

    def test_byte_cap_never_deletes_the_newest_backup(self):
        for day in range(5):
            self._put_backup(_stamp(datetime(2026, 3, 1 + day, 2, 0, 0)), size=1000)
        with self.app.app_context():
            info = _prune_saved_backups_policy(max_bytes=1500)
        remaining = [item['path'].rsplit('/', 1)[-1]
                     for item in supabase_storage.list_objects(supabase_storage.bucket('backups'))]
        self.assertEqual(info['kept'], 1, info)
        self.assertLessEqual(info['bytes_after'], 1500)
        self.assertEqual(remaining, [_stamp(datetime(2026, 3, 5, 2, 0, 0))])

    def test_prune_is_a_no_op_when_there_is_nothing_to_prune(self):
        with self.app.app_context():
            info = _prune_saved_backups_policy()
        self.assertEqual(info['kept'], 0)
        self.assertEqual(info['deleted'], 0)


class BackupPreflightTest(IsolatedAppTest):
    def test_preflight_backup_is_fast_marked_and_remotely_stored(self):
        with self.app.app_context():
            info = _create_preflight_backup('restore')
        self.assertTrue(info['ok'], info)
        self.assertTrue(info['name'].startswith(PREFLIGHT_PREFIX + 'restore_'), info)
        self.assertTrue(info['path'].startswith('supabase://'))
        members = {}
        data = supabase_storage.download_remote_uri(info['path'])
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            members = archive.namelist()
        self.assertNotIn('hdc_data_export.xlsx', members)

    def test_preflight_never_raises(self):
        with self.app.app_context(), patch.object(
                backups, '_create_backup_zip', side_effect=RuntimeError('boom')):
            failed = _create_preflight_backup('wipe')
        self.assertFalse(failed['ok'])
        self.assertIn('boom', failed['error'])

    def test_settings_screen_reports_backup_health(self):
        page = self.client.get('/hdc/settings').get_data(as_text=True)
        self.assertIn('Backup status', page)
        self.assertIn('Needs attention', page)
        fresh = 'hdc_backup_' + _pkt_now_naive().strftime('%Y%m%d_%H%M%S') + '_abc.zip'
        supabase_storage.upload(supabase_storage.bucket('backups'), fresh, b'not-a-real-zip')
        page = self.client.get('/hdc/settings').get_data(as_text=True)
        self.assertIn('Up to date', page)

    def test_health_flags_missing_and_stale_backups(self):
        with self.app.app_context():
            health = _backup_health()
        self.assertEqual(health['count'], 0)
        self.assertTrue(health['stale'])
        self.assertTrue(any('No backups' in warning for warning in health['warnings']))
        name = _stamp(datetime(2026, 1, 1, 2, 0, 0))
        supabase_storage.upload(supabase_storage.bucket('backups'), name, b'x' * 64)
        with self.app.app_context():
            health = _backup_health(now=datetime(2026, 1, 5, 2, 0, 0))
        self.assertEqual(health['count'], 1)
        self.assertTrue(health['stale'])
        self.assertAlmostEqual(health['age_hours'], 96.0, places=1)


class BackupCliTest(IsolatedAppTest):
    def _cli(self, *argv, expect=0):
        from scripts import hdc_backup
        args = hdc_backup.build_parser().parse_args(['--instance', self.tmp.name, *argv])
        stdout, stderr = io.StringIO(), io.StringIO()
        with self.app.app_context(), patch.object(
                hdc_backup, 'resolve', return_value=self.app.extensions['hdc_settings']), \
                redirect_stdout(stdout), redirect_stderr(stderr):
            result = args.func(args)
        self.assertEqual(result, expect, f'stdout:\n{stdout.getvalue()}\nstderr:\n{stderr.getvalue()}')
        return stdout.getvalue()

    def test_create_verifies_and_reports(self):
        payload = json.loads(self._cli('--json', 'create', '--prune', '--no-xlsx', '--no-files'))
        self.assertTrue(payload['ok'], payload)
        self.assertEqual(payload['errors'], [])
        self.assertEqual(payload['kind'], 'scheduled')
        self.assertGreater(payload['tables'], 10)
        self.assertTrue(payload['path'].startswith('supabase://'))
        self.assertIn('prune', payload)

    def test_list_and_verify_roundtrip(self):
        created = json.loads(self._cli('--json', 'create', '--no-xlsx', '--no-files'))
        self.assertIn(created['name'], self._cli('list'))
        self.assertIn('OK', self._cli('verify', created['path']))

    def test_verify_fails_loudly_on_a_broken_archive(self):
        broken = Path(self.tmp.name) / 'broken.zip'
        broken.write_bytes(b'not a zip at all')
        self.assertIn('FAIL', self._cli('verify', str(broken), expect=1))

    def test_status_reports_missing_backups_then_ok(self):
        self.assertIn('NEEDS ATTENTION', self._cli('status', '--exit-zero'))
        self._cli('create', '--no-xlsx', '--no-files')
        self.assertIn('Status       : OK', self._cli('status'))

    def test_prune_applies_the_ladder(self):
        now = datetime(2026, 5, 30, 2, 0, 0)
        for day in range(20):
            supabase_storage.upload(supabase_storage.bucket('backups'),
                                    _stamp(now - timedelta(days=day)), b'x' * 64)
        info = json.loads(self._cli('--json', 'prune', '--keep-recent', '2',
                                    '--keep-daily', '3', '--keep-weekly', '2',
                                    '--keep-monthly', '1'))
        self.assertGreater(info['deleted'], 0)
        self.assertGreater(info['kept'], 0)
        self.assertLess(info['kept'], 20)

    def test_concurrent_backup_is_skipped(self):
        from scripts.hdc_backup import _LOCK_KEY
        from sqlalchemy import text
        with self.app.app_context():
            connection = db.engine.connect()
            try:
                connection.execute(text('SELECT pg_advisory_lock(:key)'), {'key': _LOCK_KEY})
                payload = json.loads(self._cli('--json', 'create', '--no-xlsx', '--no-files'))
                self.assertTrue(payload['skipped'])
            finally:
                connection.close()


if __name__ == '__main__':
    unittest.main()


class PortableBackupTest(IsolatedAppTest):
    """Serverless fallback: portable JSON export when pg_dump is unavailable."""

    def _create_portable(self, name='portable.zip', **kwargs):
        destination = backup_location(name)
        with patch('shutil.which', return_value=None):
            with self.app.app_context():
                _create_backup_zip(destination, **kwargs)
        return destination

    def _members(self, destination):
        data = supabase_storage.download_remote_uri(destination)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            return {name: archive.read(name) for name in archive.namelist()}

    def test_portable_backup_created_and_verified_without_pg_dump(self):
        destination = self._create_portable(include_files=False)
        members = self._members(destination)
        self.assertIn(BACKUP_JSON_ARCNAME, members)
        self.assertNotIn(BACKUP_PG_ARCNAME, members)
        self.assertIn('hdc_data_export.xlsx', members)
        self.assertIn(BACKUP_MANIFEST_ARCNAME, members)
        export = json.loads(members[BACKUP_JSON_ARCNAME])
        self.assertEqual(export['format'], 'hdc-portable-export')
        self.assertIn('hdc_project', export['tables'])
        self.assertIn('id', export['tables']['hdc_project']['columns'])
        report = _verify_backup_zip(destination)
        self.assertTrue(report['ok'], report['errors'])
        self.assertGreater(report['table_count'], 10)

    def test_portable_roundtrip_restores_deleted_row_and_sequence(self):
        from hdc.models.projects import Project
        with self.app.app_context():
            marker = Project(project_code='PORTABLE-RT', name='Roundtrip House')
            db.session.add(marker)
            db.session.commit()
            marker_id = marker.id
        destination = self._create_portable(include_xlsx=False, include_files=False)
        with self.app.app_context():
            db.session.delete(db.session.get(Project, marker_id))
            db.session.commit()
            self.assertIsNone(db.session.get(Project, marker_id))
        with self.app.app_context():
            report = _restore_from_backup_zip(destination)
        self.assertEqual(report['errors'], [])
        with self.app.app_context():
            restored = db.session.get(Project, marker_id)
            self.assertIsNotNone(restored)
            self.assertEqual(restored.name, 'Roundtrip House')
            follower = Project(project_code='PORTABLE-NEW', name='After Restore')
            db.session.add(follower)
            db.session.commit()
            self.assertNotEqual(follower.id, marker_id)

    def test_portable_export_missing_required_tables_fails_verification(self):
        bad = Path(self.tmp.name) / 'bad-portable.zip'
        payload = ('{"format": "hdc-portable-export", "version": 1, "tables": '
                   '{"hdc_project": {"columns": [], "rows": []}}}')
        with zipfile.ZipFile(bad, 'w') as archive:
            archive.writestr(BACKUP_JSON_ARCNAME, payload)
        report = _verify_backup_zip(str(bad))
        self.assertFalse(report['ok'])
        self.assertTrue(
            any('missing required HDC tables' in e for e in report['errors']),
            report['errors'])
