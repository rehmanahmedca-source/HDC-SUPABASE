"""Supabase Auth identity bridge for HDC's existing permission model.

Supabase Auth owns credentials, sessions, password reset and user suspension at
the identity provider.  ``hdc_user`` remains the application authorization
record: its role, page grants, stage scope and record scope are intentionally
not Supabase features and therefore stay in Postgres.  The two records are
linked by ``HDCUser.supabase_id``.

No local password hash or reversible password copy is stored in Postgres.
"""

from __future__ import annotations

import os
import re

from flask import current_app, has_app_context

from hdc.services.supabase_client import SupabaseAPIError, client


class SupabaseAuthError(RuntimeError):
    """Safe, user-facing authentication configuration/provider error."""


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
    # Environment wins over the app config snapshot: the config is itself
    # built from the environment at startup, and honouring a later env
    # change keeps tests/operators from being pinned to a stale context.
    domain = os.environ.get('SUPABASE_AUTH_EMAIL_DOMAIN') or (
        current_app.config.get('SUPABASE_AUTH_EMAIL_DOMAIN')
        if has_app_context() else None) or 'hdc.local'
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
    return str(supabase_id)


def find_auth_user_by_email(email):
    """Return the Auth identity payload for ``email`` or None (admin API list)."""
    email = str(email or '').strip().lower()
    if not email:
        return None
    page = 1
    while page <= 50:  # 50 x 100 = far beyond any HDC deployment's user count
        payload = _api().request(
            'GET', f'/auth/v1/admin/users?page={page}&per_page=100', service=True)
        users = payload.get('users') if isinstance(payload, dict) else None
        if not users:
            return None
        for entry in users:
            if isinstance(entry, dict) and str(entry.get('email') or '').strip().lower() == email:
                return entry
        if len(users) < 100:
            return None
        page += 1
    return None


def _local_owner_of_identity(supabase_id, email, exclude_user_id=None):
    """Another local HDC user already linked to this identity, or None."""
    from hdc.models.auth import HDCUser

    query = HDCUser.query.filter(
        (HDCUser.supabase_id == str(supabase_id))
        | (HDCUser.auth_email == email))
    if exclude_user_id:
        query = query.filter(HDCUser.id != int(exclude_user_id))
    return query.first()


def provision_or_adopt_user(user, raw_password, *, adopt_if_unlinked_only=False):
    """Provision a user, adopting the pre-existing Auth identity when present.

    A data wipe deletes ``hdc_user`` rows but cannot delete Supabase Auth
    identities from here, so recreating the bootstrap admin afterwards would
    fail with "email already exists".  Adoption re-links that identity and
    resets its password (and clears any suspension) so the operator can
    always sign in with the bootstrap credentials again.

    ``adopt_if_unlinked_only`` (ordinary user creation / password reset):
    adoption is allowed only when the existing identity is NOT linked to
    another local HDC user — the orphaned-identity case (local row deleted,
    identity left behind), which otherwise hard-fails creation with
    "A user with this email address has already been registered".  When
    another local user owns the identity, refuse with a clear message
    instead of silently taking over their login.
    """
    email = auth_email_for(getattr(user, 'username', ''), user=user)
    try:
        return provision_user(user, raw_password)
    except SupabaseAuthError as create_exc:
        try:
            existing = find_auth_user_by_email(email)
        except Exception:
            raise create_exc
        supabase_id = _auth_user_id(existing) if existing else None
        if not supabase_id:
            raise create_exc
        if adopt_if_unlinked_only:
            owner = _local_owner_of_identity(
                supabase_id, email, getattr(user, 'id', None))
            if owner is not None:
                raise SupabaseAuthError(
                    'That login already belongs to the HDC user '
                    f'"{owner.username}". Suspend or delete that user '
                    'first, or choose a different username.')
        try:
            admin_update_user(
                supabase_id, password=raw_password, ban_duration='0s',
                email_confirm=True,
                user_metadata={'username': getattr(user, 'username', ''),
                               'hdc_username': getattr(user, 'username', '')})
        except SupabaseAPIError as exc:
            raise SupabaseAuthError(
                f'Supabase could not re-link the existing identity: {exc}') from exc
        user.supabase_id = str(supabase_id)
        user.auth_email = email
        return str(supabase_id)


def reset_user_password(user, raw_password):
    """Reset the Supabase Auth identity for an HDC user."""
    if not getattr(user, 'supabase_id', None):
        provision_or_adopt_user(user, raw_password,
                                adopt_if_unlinked_only=True)
        return
    try:
        admin_update_user(user.supabase_id, password=raw_password)
    except SupabaseAPIError as exc:
        raise SupabaseAuthError(f'Supabase could not reset the password: {exc}') from exc


def set_identity_active(user, active):
    """Best-effort provider suspension, backed by the local active flag.

    The local flag is always the final application authorization gate.  GoTrue
    versions differ in ban fields, so ``ban_duration`` is used only when a
    Supabase identity exists; a provider error is surfaced to the administrator
    instead of silently claiming that the identity was suspended.
    """
    if not getattr(user, 'supabase_id', None):
        raise SupabaseAuthError('This HDC user is not linked to a Supabase identity.')
    try:
        admin_update_user(user.supabase_id, ban_duration='876000h' if not active else '0s')
    except SupabaseAPIError as exc:
        raise SupabaseAuthError(f'Supabase could not update account status: {exc}') from exc


def delete_identity(user):
    if getattr(user, 'supabase_id', None):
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
