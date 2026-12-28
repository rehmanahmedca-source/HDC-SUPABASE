"""WSGI entrypoint (gunicorn / PythonAnywhere).

Supabase Postgres and Auth/Storage credentials come from the environment.
HDC_INSTANCE_DIR is used only for short-lived backup/restore scratch files.
"""
from urllib.parse import parse_qsl, urlencode

from hdc.app import create_app


class _VercelPathMiddleware:
    """Restore original PATH_INFO when vercel.json rewrites to /api/index.py."""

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


app = create_app()
app.wsgi_app = _VercelPathMiddleware(app.wsgi_app)
