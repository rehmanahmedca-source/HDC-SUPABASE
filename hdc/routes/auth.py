"""HDC routes: Supabase/local login, logout and the root redirect.

The URL and endpoint names are unchanged.  Supabase Auth owns identity and
credentials when configured; the existing hdc_user row remains the source of
HDC roles and fine-grained permissions.
"""

import os
import threading
import time

from flask import current_app, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required, login_user, logout_user
from werkzeug.security import check_password_hash

from hdc.models.auth import HDCUser
from hdc.services import supabase_auth
from hdc.services.audit import _record_user_activity, log_action
from hdc.services.permissions import permission_landing_url
from hdc.services.supabase_client import SupabaseAPIError


def register(app):
    """Register Login, logout and the root redirect."""
    # This small limiter is per worker. Add a shared proxy limiter for a
    # multi-worker deployment, but never leave login unlimited.
    login_state = {'lock': threading.Lock(), 'attempts': {}}
    login_window = int(os.environ.get('HDC_LOGIN_WINDOW_SECONDS', '300') or 300)
    login_max_attempts = int(os.environ.get('HDC_LOGIN_MAX_ATTEMPTS', '5') or 5)
    login_lockout = int(os.environ.get('HDC_LOGIN_LOCKOUT_SECONDS', '900') or 900)

    def _login_key():
        username = (request.form.get('username') or '').strip().lower()
        return f"{request.remote_addr or 'unknown'}:{username}"

    def _login_blocked(key):
        now = time.monotonic()
        with login_state['lock']:
            row = login_state['attempts'].get(key)
            if not row:
                return False
            if row['blocked_until'] > now:
                return True
            if row['window_start'] + login_window <= now:
                login_state['attempts'].pop(key, None)
            return False

    def _record_login_failure(key):
        now = time.monotonic()
        window = login_window
        max_attempts = login_max_attempts
        lockout = login_lockout
        with login_state['lock']:
            row = login_state['attempts'].get(key)
            if not row or row['window_start'] + window <= now:
                row = {'window_start': now, 'count': 0, 'blocked_until': 0.0}
            row['count'] += 1
            if row['count'] >= max_attempts:
                row['blocked_until'] = now + lockout
            login_state['attempts'][key] = row

    def _clear_login_failures(key):
        with login_state['lock']:
            login_state['attempts'].pop(key, None)

    def _find_user(username):
        user = HDCUser.query.filter_by(username=username).first()
        if user is not None:
            return user
        if supabase_auth.auth_enabled() and '@' in username:
            return HDCUser.query.filter_by(auth_email=username.lower()).first()
        return None

    def _complete_login(user, access_token=None, refresh_token=None, supabase_id=None):
        _clear_login_failures(_login_key())
        login_user(user)
        session['_hdc_auth_version'] = int(getattr(user, 'auth_version', 0) or 0)
        if access_token:
            session['_supabase_access_token'] = access_token
            session['_supabase_refresh_token'] = refresh_token
            session['_supabase_user_id'] = str(supabase_id or user.supabase_id)
        log_action(user, 'login', f'User {user.username} logged in.', 'session', user.id)
        _record_user_activity(
            event_type='login', entity_type='session', entity_id=str(user.id),
            summary=f'User login: {user.username}', changed={}, force_commit=True,
        )
        return redirect(permission_landing_url(current_user))

    def _failed_login(key, message='Invalid username or password.'):
        _record_login_failure(key)
        flash(message, 'danger')

    # --- Auth ------------------------------------------------------------------
    @app.route('/hdc/login', methods=['GET', 'POST'])
    def hdc_login():
        if current_user.is_authenticated:
            return redirect(permission_landing_url(current_user))
        if request.method == 'POST':
            login_key = _login_key()
            if _login_blocked(login_key):
                flash('Too many failed login attempts. Please try again later.', 'danger')
                return render_template('auth/login.html')
            username = request.form.get('username', '').strip()
            password = request.form.get('password', '')
            user = _find_user(username)

            if supabase_auth.auth_enabled():
                if not user or not bool(getattr(user, 'is_active', True)):
                    _failed_login(login_key)
                    return render_template('auth/login.html')
                if not getattr(user, 'supabase_id', None):
                    _failed_login(
                        login_key,
                        'This account is not linked to Supabase Auth. Ask an administrator to complete the account migration.',
                    )
                    return render_template('auth/login.html')
                try:
                    email = supabase_auth.auth_email_for(user.username, user=user)
                    payload = supabase_auth.sign_in(email, password)
                    access_token, refresh_token, supabase_id = supabase_auth.session_tokens(payload)
                    if not access_token or not supabase_id:
                        raise supabase_auth.SupabaseAuthError('Supabase returned an incomplete session.')
                    if str(supabase_id) != str(user.supabase_id):
                        raise supabase_auth.SupabaseAuthError('Supabase identity mismatch.')
                    # Validate the access token with GoTrue as well as checking
                    # the password-grant response; this prevents accepting a
                    # malformed or already-revoked token.
                    supabase_auth.validate_identity(access_token, user.supabase_id)
                except (SupabaseAPIError, supabase_auth.SupabaseAuthError) as exc:
                    current_app.logger.info('Supabase login failed for %s: %s', username, exc)
                    _failed_login(login_key)
                    return render_template('auth/login.html')
                return _complete_login(user, access_token, refresh_token, supabase_id)

            # Legacy local mode: retained for SQLite development and tests.
            if (user and bool(getattr(user, 'is_active', True)) and
                    getattr(user, 'password_hash', None) and
                    check_password_hash(user.password_hash, password)):
                return _complete_login(user)
            _failed_login(login_key)
        return render_template('auth/login.html')

    @app.route('/hdc/logout', methods=['POST'])
    @login_required
    def hdc_logout():
        log_action(current_user, 'logout', f'User {current_user.username} logged out.', 'session', current_user.id)
        _record_user_activity(
            event_type='logout', entity_type='session', entity_id=str(getattr(current_user, 'id', '') or ''),
            summary=f'User logout: {getattr(current_user, "username", "unknown")}',
            changed={}, force_commit=True,
        )
        if supabase_auth.auth_enabled():
            try:
                supabase_auth.sign_out(session.get('_supabase_access_token'))
            except (SupabaseAPIError, supabase_auth.SupabaseAuthError) as exc:
                current_app.logger.warning('Supabase logout failed: %s', exc)
        logout_user()
        for key in ('_hdc_auth_version', '_supabase_access_token',
                    '_supabase_refresh_token', '_supabase_user_id'):
            session.pop(key, None)
        return redirect(url_for('hdc_login'))

    @app.route('/hdc/access')
    @login_required
    def hdc_access_home():
        return render_template('auth/access_home.html')

    @app.route('/')
    def hdc_root():
        return redirect(permission_landing_url(current_user))
