"""Regression tests for the Supabase Auth admin-password recovery CLI."""

import io
import os
import re
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from qa_support import IsolatedAppTest

from hdc.extensions import db
from hdc.models.auth import HDCUser
from scripts import reset_admin_password as reset_script


BOOTSTRAP = 'Release-Test-Only-123'
STRONG = 'Correct#Horse2026'


class ResetAdminPasswordTest(IsolatedAppTest):
    def run_cli(self, *args, prompts=None):
        output, errors = io.StringIO(), io.StringIO()
        patches = [
            patch.object(reset_script, 'create_app', return_value=self.app),
            patch.object(sys, 'argv', ['reset_admin_password.py', *args]),
        ]
        if prompts is not None:
            patches.append(patch.object(reset_script.getpass, 'getpass', side_effect=prompts))
        with patches[0], patches[1], redirect_stdout(output), redirect_stderr(errors):
            if prompts is not None:
                with patches[2]:
                    result = reset_script.main()
            else:
                result = reset_script.main()
        return result, output.getvalue(), errors.getvalue()

    def login_as(self, password, username='admin'):
        client = self.app.test_client()
        page = client.get('/hdc/login')
        match = re.search(rb'name="_csrf_token" value="([^"]+)"', page.data)
        self.assertIsNotNone(match)
        response = client.post('/hdc/login', data={
            'username': username, 'password': password,
            '_csrf_token': match.group(1).decode(),
        })
        return response

    def test_show_identifies_supabase_and_users(self):
        result, output, _errors = self.run_cli('--show')
        self.assertEqual(result, 0, output)
        self.assertIn('Supabase Postgres', output)
        self.assertIn('scratch only', output)
        self.assertIn('username=', output)

    def test_password_update_changes_provider_and_real_login(self):
        result, output, _errors = self.run_cli('--username', 'admin', '--password', STRONG)
        self.assertEqual(result, 0, output)
        self.assertIn('password updated', output.lower())
        with self.app.app_context():
            admin = HDCUser.query.filter_by(username='admin').one()
            self.assertTrue(admin.supabase_id)
            self.assertEqual(admin.auth_version, 1)
            self.assertFalse(hasattr(admin, 'password_hash'))
        self.assertEqual(self.login_as(STRONG).status_code, 302)
        old = self.login_as(BOOTSTRAP)
        self.assertEqual(old.status_code, 200)
        self.assertIn('Invalid username or password', old.get_data(as_text=True))

    def test_weak_password_is_refused_and_changes_nothing(self):
        self.assertEqual(self.run_cli('--username', 'admin', '--password', STRONG)[0], 0)
        result, output, _errors = self.run_cli('--username', 'admin', '--password', 'short')
        self.assertEqual(result, 2)
        self.assertIn('Password must be at least', output)
        self.assertEqual(self.login_as(STRONG).status_code, 302)

    def test_password_is_required(self):
        result, output, _errors = self.run_cli('--username', 'admin')
        self.assertEqual(result, 2)
        self.assertIn('provide --password or --prompt', output)

    def test_prompt_reads_password_without_echoing_it(self):
        result, output, _errors = self.run_cli(
            '--username', 'admin', '--prompt', prompts=[STRONG, STRONG])
        self.assertEqual(result, 0, output)
        self.assertIn('password updated', output.lower())
        self.assertNotIn(STRONG, output)
        self.assertEqual(self.login_as(STRONG).status_code, 302)

    def test_prompt_mismatch_changes_nothing(self):
        self.assertEqual(self.run_cli('--username', 'admin', '--password', STRONG)[0], 0)
        result, output, _errors = self.run_cli(
            '--username', 'admin', '--prompt', prompts=['aaa111#BBB', 'zzz222#CCC'])
        self.assertEqual(result, 2)
        self.assertIn('do not match', output)
        self.assertEqual(self.login_as(STRONG).status_code, 302)

    def test_missing_user_is_created_with_requested_role_and_identity(self):
        result, output, _errors = self.run_cli(
            '--username', 'sitekeeper', '--password', 'Manager#2026x', '--role', 'manager')
        self.assertEqual(result, 0, output)
        self.assertIn('created', output)
        with self.app.app_context():
            user = HDCUser.query.filter_by(username='sitekeeper').one()
            self.assertEqual(user.role, 'manager')
            self.assertTrue(user.supabase_id)
        self.assertEqual(self.login_as('Manager#2026x', 'sitekeeper').status_code, 302)

    def test_role_is_left_alone_when_not_requested(self):
        self.assertEqual(self.run_cli('--username', 'admin', '--password', STRONG)[0], 0)
        with self.app.app_context():
            before = db.session.get(HDCUser, HDCUser.query.filter_by(username='admin').one().id).role
        self.assertEqual(self.run_cli('--username', 'admin', '--password', 'Another#Pass2026')[0], 0)
        with self.app.app_context():
            after = HDCUser.query.filter_by(username='admin').one().role
        self.assertEqual(before, after)


if __name__ == '__main__':
    unittest.main(verbosity=2)
