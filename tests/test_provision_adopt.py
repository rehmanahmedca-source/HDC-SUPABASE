"""Regression: "A user with this email address has already been registered".

Ordinary user creation used strict provision_user, so an orphaned
Supabase Auth identity (local HDC user deleted, identity left
behind) hard-failed creation. Guarded adoption now re-links the
orphaned identity; an identity owned by another local user is
still refused, with a clear message.
"""

from unittest.mock import patch

from qa_support import IsolatedAppTest

from hdc.extensions import db
from hdc.models.auth import HDCUser
from hdc.services import supabase_auth
from hdc.services.supabase_auth import SupabaseAuthError
from hdc.services.supabase_client import SupabaseAPIError

ALREADY = SupabaseAPIError(
    'A user with this email address has already been registered')


class ProvisionAdoptTest(IsolatedAppTest):
    def _patches(self, found_id='uuid-orphan'):
        return (
            patch.object(supabase_auth, 'admin_create_user',
                         side_effect=ALREADY),
            patch.object(supabase_auth, 'find_auth_user_by_email',
                         return_value={'id': found_id}),
            patch.object(supabase_auth, 'admin_update_user',
                         return_value={'id': found_id}),
        )

    def test_adopts_orphaned_identity(self):
        create, find, update = self._patches()
        with self.app.app_context(), create, find, update as upd:
            user = HDCUser(username='orphan-login', role='staff')
            result = supabase_auth.provision_or_adopt_user(
                user, 'New#Password2026', adopt_if_unlinked_only=True)
            self.assertEqual(result, 'uuid-orphan')
            self.assertEqual(user.supabase_id, 'uuid-orphan')
            self.assertTrue(user.auth_email)
            # Adoption resets to the password the admin just chose.
            self.assertEqual(upd.call_args.kwargs.get('password'),
                             'New#Password2026')

    def test_refuses_identity_owned_by_another_user(self):
        with self.app.app_context():
            owner = HDCUser(username='existing-owner', role='staff',
                            supabase_id='uuid-taken',
                            auth_email='taken@hdc.invalid')
            db.session.add(owner)
            db.session.commit()
            owner_id = owner.id

        create, find, update = self._patches(found_id='uuid-taken')
        with self.app.app_context(), create, find, update as upd:
            user = HDCUser(username='other-name', role='staff')
            # auth_email derives from username; point the lookup at the
            # taken identity by patching the finder (already patched).
            with self.assertRaises(SupabaseAuthError) as ctx:
                supabase_auth.provision_or_adopt_user(
                    user, 'New#Password2026', adopt_if_unlinked_only=True)
            self.assertIn('already belongs to', str(ctx.exception))
            self.assertIn('existing-owner', str(ctx.exception))
            upd.assert_not_called()
            self.assertIsNone(user.supabase_id)
            self.assertIsNotNone(owner_id)

    def test_strict_provision_unchanged(self):
        with self.app.app_context(), \
                patch.object(supabase_auth, 'admin_create_user',
                             side_effect=ALREADY):
            user = HDCUser(username='strict-user', role='staff')
            with self.assertRaises(SupabaseAuthError):
                supabase_auth.provision_user(user, 'New#Password2026')

    def test_password_reset_adopts_unlinked_identity(self):
        create, find, update = self._patches(found_id='uuid-reset')
        with self.app.app_context(), create, find, update as upd:
            user = HDCUser(username='reset-me', role='staff')
            supabase_auth.reset_user_password(user, 'Reset#Pass2026')
            self.assertEqual(user.supabase_id, 'uuid-reset')
            upd.assert_called()
