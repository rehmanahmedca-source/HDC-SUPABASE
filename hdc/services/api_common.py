"""Shared foundations for /api/v1 (Fresh Start Phase 1).

One response envelope, one role-preset vocabulary, one guard style —
the replacements for the four API dialects and the access-matrix
machinery catalogued in PRD_FRESH_START.md (W8/W9). New endpoints
use this module; old endpoints are untouched (strangler pattern).

Envelope (every /api/v1 response):
    success: {"ok": true,  "data": ..., "meta": {...}}
    failure: {"ok": false, "data": null, "meta": {},
              "error": {"code": "...", "message": "..."}}

List endpoints put the Phase 5 listing meta (total/page/showing_text)
in ``meta`` so no record beyond the current slice is ever silent.

Role presets (capability levels):
    viewer    — read-only
    operator  — read + operational writes
    accountant— operator + money-sensitive writes
    admin     — everything

Legacy role names map onto presets so existing users keep working:
admin→admin, accountant→accountant, manager→operator, staff→viewer.
"""

from functools import wraps

from flask import jsonify
from flask_login import current_user

__all__ = [
    'preset_for',
    'preset_level',
    'ok',
    'err',
    '_require_read',
    '_require_write',
]

_LEVELS = {'viewer': 1, 'operator': 2, 'accountant': 3, 'admin': 4}
_ROLE_TO_PRESET = {
    'admin': 'admin',
    'accountant': 'accountant',
    'manager': 'operator',
    'operator': 'operator',
    'accountant': 'accountant',
    'staff': 'viewer',
    'viewer': 'viewer',
}


def preset_for(user=None):
    """The caller's capability preset, or None when signed out."""
    user = current_user if user is None else user
    if not getattr(user, 'is_authenticated', False):
        return None
    role = (getattr(user, 'role', None) or '').strip().lower()
    return _ROLE_TO_PRESET.get(role, 'viewer')


def preset_level(preset):
    return _LEVELS.get(preset or '', 0)


def ok(data, meta=None, status=200):
    return jsonify(ok=True, data=data, meta=meta or {}), status


def err(code, message, status):
    return jsonify(ok=False, data=None, meta={},
                   error={'code': code, 'message': message}), status


def _guard(min_level):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            preset = preset_for()
            if preset is None:
                return err('unauthorized', 'Sign in required.', 401)
            if preset_level(preset) < min_level:
                return err('forbidden',
                           'Your role cannot do this. '
                           '(Signed in as: %s)' % preset, 403)
            return view(*args, **kwargs)
        return wrapped
    return decorator


def _require_read(view):
    """Signed-in users (any preset) may call this view."""
    return _guard(_LEVELS['viewer'])(view)


def _require_write(view):
    """Operator preset and above may call this view (level >= operator)."""
    return _guard(_LEVELS['operator'])(view)
