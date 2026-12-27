"""Supabase Auth credential, session and audit-security regression tests."""

import json
import re
import unittest

from qa_support import IsolatedAppTest

from hdc.extensions import db
from hdc.models.auth import HDCUser, UserActivity
from hdc.services import supabase_auth
from hdc.services.audit import _record_user_activity
from hdc.services.supabase_client import SupabaseAPIError


class SupabaseAuthSecurityTest(IsolatedAppTest):
    def make_user(self, username='staff-auth', password='Staff#Password2026'):
        with self.app.app_context():
            user = HDCUser(username=username, role='staff')
            db.session.add(user)
            db.session.flush()
            supabase_auth.provision_user(user, password)
            db.session.commit()
            return user.id, user.supabase_id, user.auth_email

    def login_as(self, username, password):
        client = self.app.test_client()
        page = client.get('/hdc/login')
        token = re.search(rb'name="_csrf_token" value="([^"]+)"', page.data).group(1).decode()
        response = client.post('/hdc/login', data={
            'username': username, 'password': password, '_csrf_token': token,
        })
        return client, response

    def test_user_table_has_no_local_credential_or_reversible_password_columns(self):
        columns = {column.name for column in HDCUser.__table__.columns}
        self.assertIn('supabase_id', columns)
        self.assertIn('auth_email', columns)
        self.assertNotIn('password_hash', columns)
        self.assertNotIn('password_vault', columns)
        with self.app.app_context():
            admin = HDCUser.query.filter_by(username='admin').one()
            self.assertTrue(admin.supabase_id)
            self.assertTrue(admin.auth_email)

    def test_provider_password_reset_revokes_old_password(self):
        _user_id, identity, email = self.make_user()
        with self.app.app_context():
            user = db.session.get(HDCUser, _user_id)
            supabase_auth.reset_user_password(user, 'New-Staff#Password2026')
            db.session.commit()
            with self.assertRaises(SupabaseAPIError):
                supabase_auth.sign_in(email, 'Staff#Password2026')
            grant = supabase_auth.sign_in(email, 'New-Staff#Password2026')
            self.assertEqual(grant['user']['id'], identity)
            self.assertEqual(supabase_auth.validate_identity(
                grant['access_token'], identity)['id'], identity)
            with self.assertRaises(supabase_auth.SupabaseAuthError):
                supabase_auth.validate_identity(grant['access_token'], 'another-identity')

    def test_login_rejects_wrong_password_and_accepts_provider_password(self):
        self.make_user()
        _client, rejected = self.login_as('staff-auth', 'wrong-password')
        self.assertEqual(rejected.status_code, 200)
        self.assertIn('Invalid username or password', rejected.get_data(as_text=True))
        client, accepted = self.login_as('staff-auth', 'Staff#Password2026')
        self.assertEqual(accepted.status_code, 302)
        with client.session_transaction() as session:
            self.assertIn('_supabase_access_token', session)
            self.assertIn('_supabase_refresh_token', session)

    def test_provider_suspension_blocks_sign_in(self):
        user_id, _identity, email = self.make_user()
        with self.app.app_context():
            user = db.session.get(HDCUser, user_id)
            supabase_auth.set_identity_active(user, False)
            user.is_active = False
            db.session.commit()
            with self.assertRaises(SupabaseAPIError):
                supabase_auth.sign_in(email, 'Staff#Password2026')

    def test_audit_payload_redacts_credentials_but_keeps_business_changes(self):
        with self.app.app_context():
            row = _record_user_activity(
                'update', 'hdc_user', '42', changed={
                    'role': {'old': 'staff', 'new': 'manager'},
                    'password_hash': {'old': 'old-secret', 'new': 'new-secret'},
                    'auth_token': 'provider-token',
                    'nested': {'api_key': 'service-key', 'name': 'visible'},
                }, force_commit=True)
            self.assertIsNotNone(row)
            changed = json.loads(row.changed_fields)
            self.assertEqual(changed['role'], {'old': 'staff', 'new': 'manager'})
            self.assertEqual(changed['password_hash'], {'old': '[redacted]', 'new': '[redacted]'})
            self.assertEqual(changed['auth_token'], '[redacted]')
            self.assertEqual(changed['nested']['api_key'], '[redacted]')
            self.assertEqual(changed['nested']['name'], 'visible')
            self.assertNotIn('old-secret', row.changed_fields)
            self.assertNotIn('provider-token', row.changed_fields)
            self.assertNotIn('service-key', row.changed_fields)


if __name__ == '__main__':
    unittest.main()
