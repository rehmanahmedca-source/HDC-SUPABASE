"""Supabase Auth identity bridge for HDC's existing permission model.

Supabase Auth owns credentials, sessions, password reset and user suspension at
the identity provider.  ``hdc_user`` remains the application authorization
record: its role, page grants, stage scope and record scope are intentionally
not Supabase features and therefore stay in Postgres.  The two records are
linked by ``HDCUser.supabase_id``.

No local password hash is consulted when Supabase Auth is enabled.  The old
password columns remain only for SQLite/local mode and for auditing migrated
rows; they are cleared when an account is provisioned through Supabase.
"""

from __future__ import annotations

import os
import re

from flask import current_app, has_app_context

from hdc.config import supabase_auth_enabled
from hdc.services.supabase_client import SupabaseAPIError, client


class SupabaseAuthError(RuntimeError):
    """Safe, user-facing authentication configuration/provider error."""


def auth_enabled():
    if has_app_context():
        return bool(current_app.config.get(
            'HDC_SUPABASE_AUTH_ENABLED', supabase_auth_enabled()))
    return bool(supabase_auth_enabled())


def _api():
    return client()


def auth_email_for(username, user=None):
    """Map an HDC username to the email identity used in Supabase Auth.

    Existing rows can set ``auth_email`` explicitly during migration.  New
    usernames use a documented deterministic domain unless the operator
    configures another one.  An username that is already an email is used as-is.
    """
    explicit = (getattr(user, 'auth_email', None) or '').strip()
    if explicit:
        return explicit.lower()
    username = (username or '').strip()
    if '@' in username:
        return username.lower()
    domain = (current_app.config.get('SUPABASE_AUTH_EMAIL_DOMAIN')
              if has_app_context() else None) or os.environ.get(
                  'SUPABASE_AUTH_EMAIL_DOMAIN', 'hdc.local')
    domain = str(domain or 'hdc.local').strip().lower().lstrip('@')
    # GoTrue expects a valid email local part.  Keep normal HDC usernames
    # unchanged and replace only characters that are not valid there.
    local_part = re.sub(r"[^A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]", '_', username).lower()
    local_part = local_part.strip('.') or 'user'
    return f'{local_part}@{domain}'


def _auth_user_id(payload):
    if not isinstance(payload, dict):
        return None
    user = payload.get('user') if isinstance(payload.get('user'), dict) else payload
    return user.get('id') or user.get('user_id') or payload.get('id')


def sign_in(email, password):
    """Authenticate with GoTrue's password grant; never use a local hash."""
    return _api().request(
        'POST', '/auth/v1/token?grant_type=password', anon=True,
        json_body={'email': str(email).strip().lower(), 'password': password},
    )


def get_user(access_token):
    return _api().request('GET', '/auth/v1/user', token=access_token)


def refresh_session(refresh_token):
    return _api().request(
        'POST', '/auth/v1/token?grant_type=refresh_token', anon=True,
        json_body={'refresh_token': refresh_token},
    )


def sign_out(access_token):
    if not access_token:
        return None
    return _api().request('POST', '/auth/v1/logout', token=access_token, json_body={})


def admin_create_user(email, password, username=None):
    """Create a confirmed Auth user using the server-only service role."""
    payload = {
        'email': str(email).strip().lower(),
        'password': password,
        'email_confirm': True,
    }
    if username:
        payload['user_metadata'] = {'username': username, 'hdc_username': username}
    return _api().request('POST', '/auth/v1/admin/users', service=True, json_body=payload)


def admin_update_user(supabase_id, **attributes):
    if not supabase_id:
        raise SupabaseAuthError('This HDC user is not linked to a Supabase identity.')
    return _api().request(
        'PUT', f'/auth/v1/admin/users/{_api().object_path(supabase_id)}',
        service=True, json_body=attributes,
    )


def admin_delete_user(supabase_id):
    if not supabase_id:
        return None
    return _api().request(
        'DELETE', f'/auth/v1/admin/users/{_api().object_path(supabase_id)}',
        service=True,
    )


def provision_user(user, raw_password):
    """Create/link a Supabase identity for a new or reset HDC user.

    The caller remains responsible for committing the local row.  No password
    hash or reversible password copy is written to ``hdc_user`` in this mode.
    """
    if not auth_enabled():
        from hdc.services.password_vault import assign_password
        assign_password(user, raw_password)
        return None
    email = auth_email_for(getattr(user, 'username', ''), user=user)
    try:
        payload = admin_create_user(email, raw_password, getattr(user, 'username', ''))
    except SupabaseAPIError as exc:
        raise SupabaseAuthError(f'Supabase could not create the user: {exc}') from exc
    supabase_id = _auth_user_id(payload)
    if not supabase_id:
        raise SupabaseAuthError('Supabase returned no user id for the new account.')
    user.supabase_id = str(supabase_id)
    user.auth_email = email
    user.password_hash = None
    user.password_vault = None
    return str(supabase_id)


def reset_user_password(user, raw_password):
    """Reset the Auth identity and clear legacy local password material."""
    if not auth_enabled():
        from hdc.services.password_vault import assign_password
        assign_password(user, raw_password)
        return
    if not getattr(user, 'supabase_id', None):
        provision_user(user, raw_password)
        return
    try:
        admin_update_user(user.supabase_id, password=raw_password)
    except SupabaseAPIError as exc:
        raise SupabaseAuthError(f'Supabase could not reset the password: {exc}') from exc
    user.password_hash = None
    user.password_vault = None


def set_identity_active(user, active):
    """Best-effort provider suspension, backed by the local active flag.

    The local flag is always the final application authorization gate.  GoTrue
    versions differ in ban fields, so ``ban_duration`` is used only when a
    Supabase identity exists; a provider error is surfaced to the administrator
    instead of silently claiming that the identity was suspended.
    """
    if not auth_enabled() or not getattr(user, 'supabase_id', None):
        return
    try:
        admin_update_user(user.supabase_id, ban_duration='876000h' if not active else '0s')
    except SupabaseAPIError as exc:
        raise SupabaseAuthError(f'Supabase could not update account status: {exc}') from exc


def delete_identity(user):
    if auth_enabled() and getattr(user, 'supabase_id', None):
        try:
            admin_delete_user(user.supabase_id)
        except SupabaseAPIError as exc:
            raise SupabaseAuthError(f'Supabase could not delete the user: {exc}') from exc


def validate_identity(access_token, expected_supabase_id=None):
    """Return the Auth user payload or raise a safe authentication error."""
    try:
        payload = get_user(access_token)
    except SupabaseAPIError as exc:
        raise SupabaseAuthError('Your Supabase session is invalid or has expired.') from exc
    auth_user = payload.get('user') if isinstance(payload, dict) and isinstance(payload.get('user'), dict) else payload
    actual_id = _auth_user_id(payload)
    if not actual_id:
        raise SupabaseAuthError('Supabase returned an invalid session.')
    if expected_supabase_id and str(actual_id) != str(expected_supabase_id):
        raise SupabaseAuthError('The Supabase identity does not match this HDC account.')
    return auth_user or payload


def session_tokens(payload):
    """Extract browser-session tokens from a password/refresh grant response."""
    if not isinstance(payload, dict):
        return None, None, None
    return (payload.get('access_token'), payload.get('refresh_token'),
            _auth_user_id(payload))
