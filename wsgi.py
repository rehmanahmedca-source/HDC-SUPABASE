"""WSGI entrypoint (gunicorn / PythonAnywhere).

Supabase Postgres and Auth/Storage credentials come from the environment.
HDC_INSTANCE_DIR is used only for short-lived backup/restore scratch files.
"""
from hdc.app import create_app

app = create_app()
