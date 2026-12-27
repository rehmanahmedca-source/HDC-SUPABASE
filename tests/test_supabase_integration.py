"""Isolated tests for the optional Supabase adapters (no network required)."""

from __future__ import annotations

import io
import os
import re
import sys
import tempfile
import unittest
from datetime import datetime
from unittest.mock import Mock, patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
os.environ.setdefault('HDC_ENV', 'test')
os.environ.setdefault('HDC_SECRET_KEY', 'unit-test-secret')
os.environ.setdefault('HDC_BOOTSTRAP_ADMIN_PASSWORD', 'Admin@1234')

from PIL import Image

from hdc.app import create_app
from hdc.config import get_flask_config, load_settings, normalize_database_url, settings_for_app
from hdc.extensions import db
from hdc.models.auth import HDCUser
from hdc.services import supabase_auth, supabase_storage, tool_photos
from hdc.services.supabase_client import SupabaseClient
from hdc.utils.sql import sql_date


class SupabaseConfigTests(unittest.TestCase):
    def test_postgres_url_gets_an_explicit_driver(self):
        with patch.dict(os.environ, {}, clear=False):
            # The installed test environment has psycopg; the assertion also
            # permits a psycopg2 deployment.
            normalized = normalize_database_url('postgres://user:pass@example.test:5432/postgres')
        self.assertTrue(normalized.startswith(('postgresql+psycopg://', 'postgresql+psycopg2://')))
        self.assertIn('example.test:5432/postgres', normalized)

    def test_explicit_sqlite_path_wins_over_supabase_env(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
            'SUPABASE_DB_URL': 'postgresql://example.test/db',
            'HDC_DB_PATH': os.path.join(tmp, 'local.db'),
        }, clear=False):
            settings = load_settings(instance_dir=tmp)
        self.assertTrue(settings.database_uri.startswith('sqlite:///'))
        self.assertTrue(settings.database_uri.endswith('local.db'))

    def test_full_baas_mode_requires_a_database_url(self):
        with tempfile.TemporaryDirectory() as tmp, \
             patch.dict(os.environ, {'HDC_MODE': 'full_baas'}, clear=True), \
             patch('hdc.config._load_local_env'):
            with self.assertRaisesRegex(RuntimeError, 'full_baas'):
                load_settings(instance_dir=tmp)
            with self.assertRaisesRegex(RuntimeError, 'full_baas'):
                load_settings(instance_dir=tmp, db_path='')

    def test_full_baas_rejects_a_non_postgres_database_url(self):
        with tempfile.TemporaryDirectory() as tmp, \
             patch.dict(os.environ, {
                 'HDC_MODE': 'full_baas',
                 'SUPABASE_DB_URL': 'sqlite:///not-postgres.db',
             }, clear=True), patch('hdc.config._load_local_env'):
            with self.assertRaisesRegex(RuntimeError, 'Postgres'):
                load_settings(instance_dir=tmp)

    def test_environment_sqlite_path_disables_inherited_remote_flags(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
            'SUPABASE_DB_URL': 'postgresql://example.test/db',
            'HDC_DB_PATH': os.path.join(tmp, 'local.db'),
            'HDC_SECRET_KEY': 'test-secret',
        }, clear=True), patch('hdc.config._load_local_env'):
            settings = load_settings(instance_dir=tmp)
            config = get_flask_config(settings)
        self.assertTrue(config['SQLALCHEMY_DATABASE_URI'].startswith('sqlite:///'))
        self.assertFalse(config['HDC_SUPABASE_MODE'])
        self.assertFalse(config['HDC_SUPABASE_AUTH_ENABLED'])
        self.assertFalse(config['HDC_SUPABASE_STORAGE_ENABLED'])

    def test_sqlalchemy_uri_selects_the_actual_backend(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
            'HDC_MODE': 'full_baas',
            'HDC_SECRET_KEY': 'test-secret',
        }, clear=True), patch('hdc.config._load_local_env'):
            sqlite_settings = settings_for_app({
                'HDC_INSTANCE_DIR': tmp,
                'SQLALCHEMY_DATABASE_URI': 'sqlite:///:memory:',
            })
            sqlite_config = get_flask_config(sqlite_settings)
            postgres_settings = settings_for_app({
                'HDC_INSTANCE_DIR': tmp,
                'SQLALCHEMY_DATABASE_URI': 'postgresql://example.test/db',
            })
            postgres_config = get_flask_config(postgres_settings)
        self.assertEqual(sqlite_config['SQLALCHEMY_DATABASE_URI'], 'sqlite:///:memory:')
        self.assertFalse(sqlite_config['HDC_SUPABASE_MODE'])
        self.assertTrue(postgres_config['SQLALCHEMY_DATABASE_URI'].startswith(
            ('postgresql+psycopg://', 'postgresql+psycopg2://')))
        self.assertTrue(postgres_config['HDC_SUPABASE_MODE'])
        self.assertTrue(postgres_config['HDC_SUPABASE_AUTH_ENABLED'])
        self.assertTrue(postgres_config['HDC_SUPABASE_STORAGE_ENABLED'])

    def test_full_baas_mode_keeps_explicit_sqlite_override(self):
        with tempfile.TemporaryDirectory() as tmp, \
             patch.dict(os.environ, {
                 'HDC_MODE': 'full_baas',
                 'SUPABASE_DB_URL': 'postgresql://example.test/db',
             }, clear=True), patch('hdc.config._load_local_env'):
            settings = load_settings(instance_dir=tmp,
                                     db_path=os.path.join(tmp, 'local.db'))
        self.assertTrue(settings.database_uri.startswith('sqlite:///'))

    def test_portable_date_expression_matches_active_dialect(self):
        from sqlalchemy.dialects import postgresql, sqlite
        with tempfile.TemporaryDirectory() as tmp:
            app = create_app({
                'HDC_DB_PATH': os.path.join(tmp, 'local.db'),
                'HDC_INSTANCE_DIR': tmp,
                'TESTING': True,
            })
            with app.app_context():
                expression = sql_date(HDCUser.created_at)
                self.assertEqual(str(expression.compile(dialect=sqlite.dialect())),
                                 'date(hdc_user.created_at)')
        postgres_expression = sql_date(HDCUser.created_at, dialect='postgresql')
        self.assertEqual(str(postgres_expression.compile(dialect=postgresql.dialect())),
                         'CAST(hdc_user.created_at AS DATE)')

    def test_sqlite_factory_disables_inherited_remote_storage(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
            'SUPABASE_DB_URL': 'postgresql://example.test/db',
            'SUPABASE_STORAGE_ENABLED': '1',
        }, clear=False):
            app = create_app({
                'HDC_DB_PATH': os.path.join(tmp, 'local.db'),
                'HDC_INSTANCE_DIR': tmp,
                'TESTING': True,
            })
            with app.app_context():
                self.assertFalse(supabase_storage.storage_enabled())


class SupabaseAuthTests(unittest.TestCase):
    def test_provision_links_identity_and_clears_local_password_material(self):
        user = HDCUser(username='Site Manager', password_hash='old-hash', password_vault='old-vault')
        with patch.object(supabase_auth, 'auth_enabled', return_value=True), \
             patch.object(supabase_auth, 'admin_create_user', return_value={'id': 'auth-uuid'}) as create:
            result = supabase_auth.provision_user(user, 'A-strong-password')
        self.assertEqual(result, 'auth-uuid')
        self.assertEqual(user.supabase_id, 'auth-uuid')
        self.assertEqual(user.auth_email, 'site_manager@hdc.local')
        self.assertIsNone(user.password_hash)
        self.assertIsNone(user.password_vault)
        self.assertEqual(create.call_args.args[1], 'A-strong-password')

    def test_identity_mismatch_is_rejected(self):
        with patch.object(supabase_auth, 'get_user', return_value={'id': 'someone-else'}):
            with self.assertRaises(supabase_auth.SupabaseAuthError):
                supabase_auth.validate_identity('token', 'expected-user')

    def test_supabase_login_uses_provider_not_local_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = create_app({
                'HDC_DB_PATH': os.path.join(tmp, 'test.db'),
                'HDC_INSTANCE_DIR': tmp,
                'TESTING': True,
            })
            with app.app_context():
                admin = HDCUser.query.filter_by(username='admin').first()
                admin.supabase_id = 'auth-admin'
                admin.auth_email = 'admin@hdc.local'
                admin.password_hash = None
                admin.password_vault = None
                db.session.commit()
            app.config['HDC_SUPABASE_AUTH_ENABLED'] = True
            client = app.test_client()
            page = client.get('/hdc/login')
            token = re.search(rb'name="_csrf_token" value="([^"]+)"', page.data).group(1).decode()
            grant = {
                'access_token': 'access', 'refresh_token': 'refresh',
                'user': {'id': 'auth-admin'},
            }
            with patch('hdc.routes.auth.supabase_auth.sign_in', return_value=grant) as sign_in, \
                 patch('hdc.routes.auth.supabase_auth.validate_identity', return_value={'id': 'auth-admin'}):
                response = client.post('/hdc/login', data={
                    'username': 'admin', 'password': 'provider-password', '_csrf_token': token,
                })
            self.assertEqual(response.status_code, 302)
            sign_in.assert_called_once_with('admin@hdc.local', 'provider-password')
            with client.session_transaction() as session:
                self.assertEqual(session['_supabase_access_token'], 'access')
                self.assertEqual(session['_supabase_refresh_token'], 'refresh')


class SupabaseStorageTests(unittest.TestCase):
    def test_remote_photo_round_trip_uses_bucket_and_signed_url(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = create_app({
                'HDC_DB_PATH': os.path.join(tmp, 'test.db'),
                'HDC_INSTANCE_DIR': tmp,
                'TESTING': True,
            })
            target = type('PhotoTarget', (), {})()
            target.id = 7
            target.name = 'Test tool'
            target.image_path = None
            target.updated_at = None
            target.created_at = datetime(2026, 1, 1)
            image = io.BytesIO()
            Image.new('RGB', (20, 20), 'red').save(image, format='JPEG')
            image.seek(0)
            upload = type('Upload', (), {'filename': 'photo.jpg', 'stream': image})()
            with app.app_context(), \
                 patch.object(supabase_storage, 'storage_enabled', return_value=True), \
                 patch.object(supabase_storage, 'upload') as upload_object, \
                 patch.object(supabase_storage, 'list_objects', return_value=[
                     {'path': 'tool-images/7.webp', 'name': '7.webp'}]), \
                 patch.object(supabase_storage, 'signed_url', return_value='https://storage.test/signed'):
                ok, _message = tool_photos.save_photo(target, upload)
                self.assertTrue(ok)
                self.assertEqual(target.image_path, 'tool-images/7.webp')
                upload_object.assert_called_once()
                url = tool_photos.tool_photo_url(target)
            self.assertTrue(url.startswith('https://storage.test/signed'))
            self.assertIn('v=', url)

    def test_remote_uri_round_trip(self):
        uri = supabase_storage.remote_uri('bucket', 'folder/a file.pdf')
        self.assertEqual(supabase_storage.parse_remote_uri(uri), ('bucket', 'folder/a file.pdf'))

    def test_bucket_override_works_without_app_context(self):
        with patch.dict(os.environ, {'SUPABASE_BACKUPS_BUCKET': 'custom-backups'}), \
             patch.object(supabase_storage, 'has_app_context', return_value=False):
            self.assertEqual(supabase_storage.bucket('backups'), 'custom-backups')


class SupabaseClientTests(unittest.TestCase):
    def test_signed_url_is_absolute_without_exposing_keys_in_url(self):
        client = SupabaseClient(project_url='https://project.test', anon_key='anon', service_role_key='secret')
        self.assertEqual(client.signed_url('/storage/v1/object/sign/bucket/a.pdf?token=abc'),
                         'https://project.test/storage/v1/object/sign/bucket/a.pdf?token=abc')


if __name__ == '__main__':
    unittest.main()
