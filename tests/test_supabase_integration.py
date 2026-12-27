"""Supabase-only configuration and provider adapter tests (no network)."""

from __future__ import annotations

import io
import os
import re
import sys
import tempfile
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from PIL import Image
from sqlalchemy.dialects import postgresql

from qa_support import create_test_app
from hdc.config import (
    get_flask_config, load_settings, normalize_database_url,
    settings_for_app, validate_supabase_configuration,
)
from hdc.extensions import db
from hdc.models.auth import HDCUser
from hdc.services import supabase_auth, supabase_storage, tool_photos
from hdc.services.supabase_client import SupabaseClient
from hdc.utils.sql import sql_date


class SupabaseConfigTests(unittest.TestCase):
    def test_postgres_url_gets_an_explicit_driver(self):
        normalized = normalize_database_url('postgres://user:pass@example.test:5432/postgres')
        self.assertTrue(normalized.startswith(('postgresql+psycopg://', 'postgresql+psycopg2://')))
        self.assertIn('example.test:5432/postgres', normalized)

    def test_non_postgres_urls_are_rejected(self):
        for value in ('sqlite:///:memory:', 'sqlite:///local.db', 'mysql://example/db', ''):
            with self.subTest(value=value), self.assertRaises(RuntimeError):
                normalize_database_url(value)

    def test_settings_require_a_supabase_database_url(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {}, clear=True), \
                patch('hdc.config._load_local_env'):
            with self.assertRaisesRegex(RuntimeError, 'SUPABASE_DB_URL'):
                load_settings(instance_dir=tmp)

    def test_explicit_postgres_override_is_normalized(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {}, clear=True), \
                patch('hdc.config._load_local_env'):
            settings = settings_for_app({
                'HDC_INSTANCE_DIR': tmp,
                'SQLALCHEMY_DATABASE_URI': 'postgresql://example.test/db',
            })
        self.assertTrue(settings.database_uri.startswith('postgresql+psycopg'))
        self.assertFalse(hasattr(settings, 'db_path'))

    def test_flask_config_is_always_supabase_only(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
            'HDC_SECRET_KEY': 'test-secret',
            'SUPABASE_URL': 'https://project.test',
            'SUPABASE_ANON_KEY': 'anon',
            'SUPABASE_SERVICE_ROLE_KEY': 'service',
        }, clear=True), patch('hdc.config._load_local_env'):
            settings = load_settings(instance_dir=tmp,
                                     database_uri='postgresql://example.test/db')
            config = get_flask_config(settings)
            self.assertTrue(validate_supabase_configuration(config))
        self.assertTrue(config['HDC_SUPABASE_MODE'])
        self.assertTrue(config['HDC_SUPABASE_AUTH_ENABLED'])
        self.assertTrue(config['HDC_SUPABASE_STORAGE_ENABLED'])

    def test_supabase_flags_cannot_be_disabled(self):
        with self.assertRaisesRegex(RuntimeError, 'cannot disable'):
            validate_supabase_configuration({
                'SUPABASE_URL': 'https://project.test',
                'SUPABASE_ANON_KEY': 'anon',
                'SUPABASE_SERVICE_ROLE_KEY': 'service',
                'HDC_SUPABASE_MODE': False,
            })

    def test_portable_date_expression_is_postgres_only(self):
        expression = sql_date(HDCUser.created_at, dialect='postgresql')
        self.assertEqual(str(expression.compile(dialect=postgresql.dialect())),
                         'CAST(hdc_user.created_at AS DATE)')
        with self.assertRaises(RuntimeError):
            sql_date(HDCUser.created_at, dialect='other')


class SupabaseAuthTests(unittest.TestCase):
    def test_provision_links_identity_without_local_password_material(self):
        user = HDCUser(username='Site Manager')
        with patch.dict(os.environ, {'SUPABASE_AUTH_EMAIL_DOMAIN': 'hdc.local'}), \
             patch.object(supabase_auth, 'admin_create_user', return_value={'id': 'auth-uuid'}) as create:
            result = supabase_auth.provision_user(user, 'A-strong-password')
        self.assertEqual(result, 'auth-uuid')
        self.assertEqual(user.supabase_id, 'auth-uuid')
        self.assertEqual(user.auth_email, 'site_manager@hdc.local')
        self.assertFalse(hasattr(user, 'password_hash'))
        self.assertFalse(hasattr(user, 'password_vault'))
        self.assertEqual(create.call_args.args[1], 'A-strong-password')

    def test_identity_mismatch_is_rejected(self):
        with patch.object(supabase_auth, 'get_user', return_value={'id': 'someone-else'}):
            with self.assertRaises(supabase_auth.SupabaseAuthError):
                supabase_auth.validate_identity('token', 'expected-user')

    def test_login_uses_provider_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = create_test_app({'HDC_INSTANCE_DIR': tmp, 'TESTING': True})
            with app.app_context():
                admin = HDCUser.query.filter_by(username='admin').one()
                admin.supabase_id = 'auth-admin'
                admin.auth_email = 'admin@hdc.test'
                db.session.commit()
            client = app.test_client()
            page = client.get('/hdc/login')
            token = re.search(rb'name="_csrf_token" value="([^"]+)"', page.data).group(1).decode()
            grant = {'access_token': 'access', 'refresh_token': 'refresh',
                     'user': {'id': 'auth-admin'}}
            with patch('hdc.routes.auth.supabase_auth.sign_in', return_value=grant) as sign_in, \
                 patch('hdc.routes.auth.supabase_auth.validate_identity', return_value={'id': 'auth-admin'}):
                response = client.post('/hdc/login', data={
                    'username': 'admin', 'password': 'provider-password', '_csrf_token': token,
                })
            self.assertEqual(response.status_code, 302)
            sign_in.assert_called_once_with('admin@hdc.test', 'provider-password')
            with client.session_transaction() as session:
                self.assertEqual(session['_supabase_access_token'], 'access')
                self.assertEqual(session['_supabase_refresh_token'], 'refresh')


class SupabaseStorageTests(unittest.TestCase):
    def test_remote_photo_round_trip_uses_bucket_and_signed_url(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = create_test_app({'HDC_INSTANCE_DIR': tmp, 'TESTING': True})
            target = SimpleNamespace(id=7, name='Test tool', image_path=None,
                                     updated_at=None, created_at=datetime(2026, 1, 1))
            image = io.BytesIO()
            Image.new('RGB', (20, 20), 'red').save(image, format='JPEG')
            image.seek(0)
            upload = SimpleNamespace(filename='photo.jpg', stream=image)
            with app.app_context(), \
                 patch.object(supabase_storage, 'upload') as upload_object, \
                 patch.object(supabase_storage, 'list_objects', return_value=[
                     {'path': 'tool-images/7.webp', 'name': '7.webp'}]), \
                 patch.object(supabase_storage, 'signed_url', return_value='https://storage.test/signed') as signed:
                ok, _message = tool_photos.save_photo(target, upload)
                self.assertTrue(ok)
                self.assertEqual(target.image_path, 'tool-images/7.webp')
                upload_object.assert_called_once()
                url = tool_photos.tool_photo_url(target)
            self.assertTrue(url.startswith('https://storage.test/signed'))
            self.assertIn('v=', url)
            signed.assert_called_once_with(supabase_storage.bucket('tool_photos'), 'tool-images/7.webp')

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
