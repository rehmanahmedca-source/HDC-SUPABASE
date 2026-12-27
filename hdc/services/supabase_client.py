"""Small, dependency-free client for Supabase Auth and Storage HTTP APIs.

The application uses SQLAlchemy for Postgres.  Auth and Storage are kept
behind this module so they can be tested with a fake transport.  Service-role
credentials are read only from server configuration and are never rendered into
templates or browser JavaScript.
"""

from __future__ import annotations

import json
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urljoin
from urllib.request import Request, urlopen

from flask import current_app, has_app_context

from hdc.config import _env_first


class SupabaseAPIError(RuntimeError):
    """An HTTP error returned by Supabase, with safe diagnostic information."""

    def __init__(self, message: str, *, status: int = 0, payload: Any = None):
        super().__init__(message)
        self.status = int(status or 0)
        self.payload = payload

    @property
    def code(self):
        if isinstance(self.payload, dict):
            return self.payload.get('code') or self.payload.get('error_code')
        return None


class SupabaseClient:
    """Minimal Supabase REST client using Python's standard library.

    ``opener`` is injectable for tests.  It must accept a ``Request`` and a
    ``timeout`` keyword, just like :func:`urllib.request.urlopen`.
    """

    def __init__(self, project_url=None, anon_key=None, service_role_key=None,
                 timeout=None, opener=None):
        def setting(explicit, *names):
            if explicit is not None:
                return explicit
            if has_app_context():
                for name in names:
                    value = current_app.config.get(name)
                    if value is not None and str(value).strip():
                        return str(value).strip()
            return _env_first(*names)

        self.project_url = str(setting(
            project_url, 'SUPABASE_URL', 'SUPABASE_PROJECT_URL') or '').rstrip('/')
        self.anon_key = setting(anon_key, 'SUPABASE_ANON_KEY')
        self.service_role_key = setting(
            service_role_key, 'SUPABASE_SERVICE_ROLE_KEY', 'SUPABASE_SERVICE_KEY')
        self.timeout = float(setting(timeout, 'SUPABASE_HTTP_TIMEOUT') or 20)
        self.opener = opener or urlopen

    def require_url(self):
        if not self.project_url:
            raise SupabaseAPIError(
                'SUPABASE_URL is required for Supabase Auth/Storage. '
                'Set it to the Project Settings → API URL value.')

    def require_anon_key(self):
        if not self.anon_key:
            raise SupabaseAPIError(
                'SUPABASE_ANON_KEY is required for Supabase Auth. '
                'Set it to the Project Settings → API anon public key.')

    def require_service_role_key(self):
        if not self.service_role_key:
            raise SupabaseAPIError(
                'SUPABASE_SERVICE_ROLE_KEY is required for server-side Supabase '
                'Auth administration and private Storage access. Keep it secret; '
                'never put it in browser code.')

    @staticmethod
    def object_path(path):
        """Quote an object name while preserving its slash-separated folders."""
        return '/'.join(quote(str(part), safe='') for part in str(path or '').split('/'))

    def request(self, method, path, *, token=None, service=False, anon=False,
                json_body=None, data=None, headers=None, raw=False):
        """Call a Supabase endpoint and return JSON, bytes, or ``None``.

        ``token`` is a user access token.  ``service=True`` uses the server-only
        service-role key; ``anon=True`` uses the publishable anon key.  A user
        token always uses the anon key as the API key, as required by GoTrue and
        Storage.
        """
        self.require_url()
        if service:
            self.require_service_role_key()
            api_key = self.service_role_key
            bearer = self.service_role_key
        elif token:
            self.require_anon_key()
            api_key = self.anon_key
            bearer = token
        elif anon:
            self.require_anon_key()
            api_key = self.anon_key
            bearer = self.anon_key
        else:
            # Storage and Admin endpoints should always make their choice
            # explicit.  This fallback is useful for public Health/API calls.
            api_key = self.anon_key or self.service_role_key or ''
            bearer = api_key

        request_headers = {
            'Accept': 'application/json',
            'apikey': api_key,
            'Authorization': f'Bearer {bearer}',
        }
        if headers:
            request_headers.update({str(k): str(v) for k, v in headers.items()})
        body = data
        if json_body is not None:
            body = json.dumps(json_body).encode('utf-8')
            request_headers.setdefault('Content-Type', 'application/json')
        if body is not None and 'Content-Type' not in request_headers:
            request_headers['Content-Type'] = 'application/octet-stream'
        req = Request(self.project_url + '/' + str(path).lstrip('/'),
                      data=body, headers=request_headers, method=method.upper())
        try:
            response = self.opener(req, timeout=self.timeout)
            with response:
                payload = response.read()
                status = getattr(response, 'status', 200)
                content_type = response.headers.get('Content-Type', '')
        except HTTPError as exc:
            payload = exc.read()
            try:
                decoded = json.loads(payload.decode('utf-8')) if payload else None
            except (ValueError, UnicodeDecodeError):
                decoded = payload.decode('utf-8', errors='replace')
            message = (decoded.get('message') or decoded.get('error') or
                       decoded.get('msg') or str(exc)) if isinstance(decoded, dict) else str(exc)
            raise SupabaseAPIError(message, status=exc.code, payload=decoded) from exc
        except URLError as exc:
            raise SupabaseAPIError(f'Could not reach Supabase: {exc.reason}') from exc
        except OSError as exc:
            raise SupabaseAPIError(f'Could not reach Supabase: {exc}') from exc

        if raw:
            return payload, content_type, status
        if not payload:
            return None
        try:
            return json.loads(payload.decode('utf-8'))
        except (ValueError, UnicodeDecodeError):
            return payload

    def signed_url(self, signed_path):
        """Turn Storage's relative ``signedURL`` into an absolute URL."""
        self.require_url()
        return urljoin(self.project_url + '/', str(signed_path or ''))


def client():
    """Build a client from the current environment (never cached globally)."""
    return SupabaseClient()
