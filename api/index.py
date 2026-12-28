"""Vercel Python entrypoint.

Vercel invokes this module as a serverless function; ``app`` is the
Flask WSGI application from the project-root ``wsgi.py``. All routing
is handled by ``vercel.json`` rewrites (static files first, then every
other path to this function).
"""

import os
import sys
from urllib.parse import parse_qsl, urlencode

# The function lives in api/, but the app package lives at the repo root.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from wsgi import app as _flask_app  # noqa: E402


class _VercelPathMiddleware:
    """Restore the original request path when vercel.json rewrites to /api/index.py."""

    def __init__(self, wsgi_app):
        self._app = wsgi_app

    def __call__(self, environ, start_response):
        if environ.get('PATH_INFO') == '/api/index.py':
            qs = environ.get('QUERY_STRING', '')
            if qs:
                params = parse_qsl(qs, keep_blank_values=True)
                restored = None
                filtered = []
                for k, v in params:
                    if k == '__path' and restored is None:
                        restored = v
                    else:
                        filtered.append((k, v))
                if restored is not None:
                    environ['PATH_INFO'] = restored if restored.startswith('/') else '/' + restored
                    environ['QUERY_STRING'] = urlencode(filtered)
        return self._app(environ, start_response)


app = _VercelPathMiddleware(_flask_app)
