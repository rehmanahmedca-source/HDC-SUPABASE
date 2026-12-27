"""Vercel Python entrypoint.

Vercel invokes this module as a serverless function; ``app`` is the
Flask WSGI application from the project-root ``wsgi.py``. All routing
is handled by ``vercel.json`` rewrites (static files first, then every
other path to this function).
"""

import os
import sys

# The function lives in api/, but the app package lives at the repo root.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from wsgi import app  # noqa: E402,F401  (Vercel calls this WSGI app)
