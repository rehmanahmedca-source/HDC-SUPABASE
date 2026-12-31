"""HDC extensions — moved verbatim from hdc_erp.py.

See MODULARIZATION_PLAN.md for the module map.
"""

import base64
import json
import secrets
import time
from functools import wraps

from flask import abort, current_app, flash, jsonify, redirect, request, session, url_for
from flask_login import current_user
from sqlalchemy import inspect as sa_inspect

from hdc.utils.dates import _fmt_pkt
from flask_login import LoginManager
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()
login_manager = LoginManager()
# 'basic' binds the session to the user agent only.  The default 'strong'
# also fingerprints the client IP, which is unstable behind Vercel's edge
# and rotating ISP addresses — it logged users out between page clicks.
login_manager.session_protection = 'basic'
login_manager.login_view = "hdc_login"
login_manager.login_message_category = "warning"
# Once-per-process guard for the usage-cost self-heal below (see
# _repair_stale_usage_costs_once).
_USAGE_COST_REPAIR_DONE = False

def _csrf_token():
    tok = session.get('_csrf_token')
    if not tok:
        tok = secrets.token_urlsafe(32)
        session['_csrf_token'] = tok
    return tok


def _inject_alert_count():
    from hdc.models.accounts import Alert
    try:
        count = Alert.query.filter_by(resolved=False).count()
    except Exception:
        count = 0
    return dict(alert_count=count, fmt_pkt=_fmt_pkt, csrf_token=_csrf_token())


def _nav_sections():
    """The sidebar, resolved from :mod:`hdc.core.navigation` (see A2 in the PRD).

    Exposed as a template global so ``base.html`` renders data instead of
    declaring an 82-line literal.  Resolution is per request because
    ``url_for`` needs an application context.  A missing endpoint raises here,
    which surfaces the breakage in a test instead of in a broken sidebar.
    """
    from hdc.core.navigation import build_sections
    return build_sections()


def _repair_stale_usage_costs_once():
    """Once per process, re-price usages whose stored cost disagrees with
    their PO's current rate (booked, or rate-edited, before edit-time sync
    existed). Runs inside the same runtime self-heal as the additive
    schema check, so a deploy fixes existing rows automatically — no
    manual PO re-save needed. Idempotent; failures are logged and rolled
    back, never allowed to break the request that triggered the heal.
    """
    global _USAGE_COST_REPAIR_DONE
    if _USAGE_COST_REPAIR_DONE:
        return
    _USAGE_COST_REPAIR_DONE = True
    # Phase 8 retirement switch: once the care check proves zero
    # stale rows (scripts/care_check.py), HDC_SKIP_STARTUP_REPAIRS=1
    # stops startup from rewriting data entirely. Default (unset)
    # keeps today's behaviour byte-identical.
    import os as _os
    if _os.environ.get('HDC_SKIP_STARTUP_REPAIRS', '').strip().lower() \
            in ('1', 'true', 'yes'):
        current_app.logger.info(
            'Startup purchase repair skipped (HDC_SKIP_STARTUP_REPAIRS).')
        return
    try:
        from hdc.services.purchase import backfill_purchase_project_scopes, repair_stale_usage_costs
        bound = backfill_purchase_project_scopes()
        updated, delta = repair_stale_usage_costs()
        if updated or bound:
            db.session.commit()
            current_app.logger.info(
                'Purchase self-heal: bound %s legacy purchase(s) to their delivered project/stage; repriced %s usage row(s), cost delta %.2f PKR',
                bound, updated, delta)
    except Exception as ex:
        db.session.rollback()
        current_app.logger.error('Usage cost self-heal failed: %s', ex)


def _ensure_db_runtime_ready():
    from hdc.core.bootstrap import _ensure_bootstrap_once
    # Inspect the active SQLAlchemy engine rather than a module-global path.
    # This keeps runtime self-healing correct for every factory-created app.
    try:
        if sa_inspect(db.engine).has_table('hdc_user'):
            # Existing database: additively heal schema drift (columns,
            # tables, indexes added by newer code but never created here)
            # once per process.  Returning early here is what left e.g.
            # hdc_cash_flow_entry.attachment_uri missing in production,
            # 500ing every page that selects it.
            from hdc.core.postgres import ensure_additive_schema_once
            ensure_additive_schema_once()
            _repair_stale_usage_costs_once()
            return None
        _ensure_bootstrap_once(force=True)
        return None
    except Exception as ex:
        current_app.logger.error('Runtime DB self-heal failed: %s', ex)
        abort(500, description='Database schema check failed and auto-recovery failed.')


def _csrf_protect():
    if request.method not in ('POST', 'PUT', 'PATCH', 'DELETE'):
        return None
    ep = (request.endpoint or '').strip()
    if ep in ('static',):
        return None
    sent = (request.form.get('_csrf_token') or
            request.headers.get('X-CSRFToken') or
            request.headers.get('X-CSRF-Token') or '').strip()
    if not sent and request.is_json:
        payload = request.get_json(silent=True) or {}
        if isinstance(payload, dict):
            sent = str(payload.get('_csrf_token') or '').strip()
    tok = (session.get('_csrf_token') or '').strip()
    if (not sent) or (not tok) or (sent != tok):
        abort(400, description='CSRF token missing or invalid.')
    # Every current JSON mutation contract expects an object. Reject malformed
    # JSON/scalars centrally instead of letting handlers fail on .get().
    if request.is_json and not isinstance(request.get_json(silent=True), dict):
        return jsonify(ok=False, message='Request body must be a JSON object.'), 400
    return None


def _admin_only():
    """Keep administration locked, but honor explicit custom page grants.

    User/role administration, settings, event audit and maintenance remain
    non-delegable. Other routes that historically used this helper may be
    delegated by an administrator through the per-user permission editor.
    """
    role = (getattr(current_user, 'role', None) or '').strip().lower()
    if role == 'admin':
        return False
    if request.path.startswith(('/hdc/users', '/hdc/settings', '/hdc/event-recorder', '/hdc/admin/')):
        flash('Admin access required.', 'danger')
        return True
    try:
        from hdc.services.permissions import has_custom_permissions, may_access_path
        mode = 'read' if request.method in ('GET', 'HEAD', 'OPTIONS') else 'write'
        if has_custom_permissions(current_user) and may_access_path(current_user, request.path, mode) is True:
            return False
    except Exception:
        pass
    flash('Admin access required.', 'danger')
    return True


_MONEY_ROLES = frozenset({'admin', 'accountant'})
_MONEY_ACCESS_MESSAGE = 'Admin/Accountant access required.'


def _money_only():
    """Return True when the current user must not make operational money writes.

    An administrator may explicitly grant a non-finance role write access to
    this exact page. Existing admin-only route checks remain stricter.
    """
    try:
        from hdc.services.permissions import may_access_path
        if may_access_path(current_user, request.path, 'write') is True:
            return False
    except Exception:
        pass
    role = (getattr(current_user, 'role', None) or '').strip().lower()
    if not current_user.is_authenticated or role not in _MONEY_ROLES:
        flash(_MONEY_ACCESS_MESSAGE, 'danger')
        return True
    return False


def _money_write_required(*, api=False):
    """Guard unsafe methods before the handler can query or mutate records.

    Apply below ``@login_required`` on operational money routes (including
    mixed GET/POST views). Existing read access and admin-only guards stay
    unchanged. JSON APIs return 403 rather than redirecting to an HTML page.
    """
    def decorate(view):
        @wraps(view)
        def guarded(*args, **kwargs):
            if request.method not in ('GET', 'HEAD', 'OPTIONS') and _money_only():
                if api:
                    return jsonify(ok=False, message=_MONEY_ACCESS_MESSAGE), 403
                return redirect(url_for('hdc_dashboard'))
            if request.method not in ('GET', 'HEAD', 'OPTIONS'):
                from hdc.utils.database import begin_write
                begin_write(db.session.connection())
            return view(*args, **kwargs)
        return guarded
    return decorate


# ---------------------------------------------------------------------------
# Non-admin access matrix (audit 6.1 / decision 15.4)
# ---------------------------------------------------------------------------
# The written policy: who may READ which part of the app, and who may WRITE
# money.  Read is deliberately wider than write — a site supervisor needs to
# look at workers, attendance and materials; only finance roles may move money.
#
# These are URL prefixes.  The first matching prefix wins, so order matters:
# the most specific rule must come first.
ACCESS_MATRIX = (
    # --- reads every signed-in operational user may do ---------------------
    ('/hdc/',                 'read',  {'admin', 'accountant', 'staff', 'manager'}),
    # --- reads restricted to finance/administration ------------------------
    ('/hdc/accounts',          'read',  {'admin', 'accountant'}),
    ('/hdc/accounts/money-center', 'read', {'admin'}),
    ('/hdc/settings',          'read',  {'admin'}),
    ('/hdc/users',             'read',  {'admin'}),
    ('/hdc/api/accounts',      'read',  {'admin', 'accountant'}),
    # --- money writes: finance roles only (enforced by _money_write_required)
    ('/hdc/workers',           'write', {'admin', 'accountant'}),
    ('/hdc/payroll',           'write', {'admin', 'accountant'}),
    ('/hdc/expenses',          'write', {'admin', 'accountant'}),
    ('/hdc/subcontractors',    'write', {'admin', 'accountant'}),
    ('/hdc/office-management', 'write', {'admin', 'accountant'}),
    ('/hdc/purchase-v2',       'write', {'admin', 'accountant'}),
    ('/hdc/tool-rental',       'write', {'admin', 'accountant'}),
    ('/hdc/personal-management', 'write', {'admin', 'accountant'}),
    ('/hdc/materials',         'write', {'admin', 'accountant'}),
    ('/hdc/purchases',         'write', {'admin', 'accountant'}),
    ('/hdc/timekeeping',       'write', {'admin', 'accountant'}),
    # --- legacy / non-/hdc aliases and the JSON APIs -----------------------
    # ``/api/accounts/*`` is the same money data the Accounts section shows,
    # so it keeps the finance read rule.
    ('/api/accounts',          'read',  {'admin', 'accountant'}),
    ('/api/accounts',          'write', {'admin', 'accountant'}),
    # ``/api/v2/purchase/*`` mirrors /hdc/purchase-v2: read for operational
    # users, money writes finance-only.
    ('/api/v2/purchase',       'read',  {'admin', 'accountant', 'staff', 'manager'}),
    ('/api/v2/purchase',       'write', {'admin', 'accountant'}),
    # Fresh Start /api/v1 + /v2 shell (Phase 1 foundations): same
    # read/write role split as the operational APIs; the fine-grained
    # preset checks live in hdc/services/api_common.py guards.
    ('/api/v1',               'read',  {'admin', 'accountant', 'staff', 'manager'}),
    ('/api/v1',               'write', {'admin', 'accountant', 'manager'}),
    ('/v2',                   'read',  {'admin', 'accountant', 'staff', 'manager'}),
    # Estimation legacy aliases (/hdc/estimation is the canonical path).
    ('/project-estimation',    'read',  {'admin', 'accountant', 'staff', 'manager'}),
    ('/project-estimation',    'write', {'admin', 'accountant'}),
)

# Paths that are always reachable regardless of matrix (login, logout, static
# assets) — otherwise nobody could sign in.
ACCESS_MATRIX_PUBLIC_PREFIXES = ('/hdc/login', '/hdc/logout', '/hdc_static', '/static')

# Exact public paths.  ``/`` cannot live in the prefix tuple above: as a prefix
# it would match every path and make the whole matrix useless.
# Routes reachable with no session at all.  '/healthz' is here for the same
# reason it is in route_access.PUBLIC_ENDPOINTS: a health check the deployment
# cannot call is not a health check (PRD D5).  It answers with a status word
# and a version only, so exposing it reveals nothing about the data.
ACCESS_MATRIX_PUBLIC_EXACT = ('/', '/healthz', '/api/v1/health')


# Matching is longest-prefix-wins, so a specific rule such as
# ``/hdc/accounts/money-center`` beats the broad ``/hdc/`` everything-else rule
# no matter which order they are declared in.
_ACCESS_MATRIX_BY_LENGTH = tuple(
    sorted(ACCESS_MATRIX, key=lambda rule: len(rule[0]), reverse=True))


def _access_matrix_roles(path, mode='read'):
    """Return the roles allowed to ``mode`` (``read``/``write``) ``path``.

    ``mode='write'`` falls back to the read rule for the same prefix when no
    explicit write rule exists, because the money-write decorator is what
    actually enforces writes (see ``_money_write_required``).
    """
    p = str(path or '')
    if p in ACCESS_MATRIX_PUBLIC_EXACT or p.startswith(ACCESS_MATRIX_PUBLIC_PREFIXES):
        return None                      # public — no role required
    fallback = None
    for prefix, kind, roles in _ACCESS_MATRIX_BY_LENGTH:
        if not p.startswith(prefix):
            continue
        if kind == mode:
            return set(roles)
        if kind == 'read' and fallback is None:
            fallback = set(roles)
    return fallback if fallback is not None else set()


def _role_may_read(path):
    """True when the current user's role may read ``path``."""
    allowed = _access_matrix_roles(path, 'read')
    if allowed is None:
        return True
    role = (getattr(current_user, 'role', None) or '').strip().lower()
    return bool(current_user.is_authenticated and role in allowed)


# --- Login Manager ---------------------------------------------------------
def _access_token_expiry(token):
    """JWT ``exp`` claim of a Supabase access token, or None if undecodable.

    Only a freshness hint: the token entered the session through a validated
    sign-in/refresh and the signed session cookie prevents substitution.
    Suspension and password resets still invalidate sessions immediately via
    the database checks in ``load_user``.
    """
    try:
        payload = str(token).split('.')[1]
        payload += '=' * (-len(payload) % 4)
        return int(json.loads(base64.urlsafe_b64decode(payload.encode('utf-8')))['exp'])
    except Exception:
        return None


def _is_transient_provider_error(exc):
    """True when a Supabase call failed for a non-credential reason.

    Network failures surface with status 0, rate limiting with 429, and
    provider outages with 5xx (``validate_identity`` chains the original
    ``SupabaseAPIError``).  Those must never log a user out; genuine
    credential failures (401/403, identity mismatch) still do.
    """
    from hdc.services.supabase_client import SupabaseAPIError
    seen = set()
    current = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, SupabaseAPIError):
            return current.status == 0 or current.status == 429 or current.status >= 500
        current = current.__cause__
    return False


def load_user(uid):
    from hdc.models.auth import HDCUser
    from hdc.services import supabase_auth
    user = db.session.get(HDCUser, int(uid))
    # Do not restore a suspended user's existing Flask-Login session. Merely
    # blocking future logins would leave already-open sessions usable.
    if user is None or not bool(getattr(user, 'is_active', True)):
        return None
    try:
        presented_version = int(session.get('_hdc_auth_version', 0) or 0)
        current_version = int(getattr(user, 'auth_version', 0) or 0)
    except (TypeError, ValueError):
        return None
    if presented_version != current_version:
        return None

    # A Flask session alone is not proof of Supabase identity.  Validate the
    # access token with GoTrue on restoration and refresh it once when possible.
    # Failure is fail-closed; local credentials are never a fallback.
    if not getattr(user, 'supabase_id', None):
        return None
    access_token = session.get('_supabase_access_token')
    if not access_token:
        return None
    # A still-fresh access token needs no network round-trip.  Validating on
    # every request made any GoTrue blip (timeout, rate limit, 5xx) an
    # instant logout and raced refresh-token rotation when parallel browser
    # requests all tried to refresh at expiry.
    expires_at = _access_token_expiry(access_token)
    if expires_at is not None and expires_at > int(time.time()) + 60:
        return user
    try:
        supabase_auth.validate_identity(access_token, user.supabase_id)
    except Exception as exc:
        if _is_transient_provider_error(exc):
            return user
        refresh_token = session.get('_supabase_refresh_token')
        if not refresh_token:
            return None
        try:
            payload = supabase_auth.refresh_session(refresh_token)
            new_access, new_refresh, supabase_id = supabase_auth.session_tokens(payload)
            if not new_access or str(supabase_id) != str(user.supabase_id):
                return None
            supabase_auth.validate_identity(new_access, user.supabase_id)
        except Exception as refresh_exc:
            if _is_transient_provider_error(refresh_exc):
                return user
            return None
        session['_supabase_access_token'] = new_access
        session['_supabase_refresh_token'] = new_refresh
        session['_supabase_user_id'] = str(supabase_id)
        session.modified = True
    return user
