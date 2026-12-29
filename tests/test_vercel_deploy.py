#!/usr/bin/env python3
"""Vercel deployment contract: entrypoint, rewrites, serverless config.

The app must run unchanged on Vercel's Python runtime: ``api/index.py``
exposes the WSGI app, static files are rewritten to the CDN, templates
and static assets are bundled into the function, scratch space defaults
to /tmp, sessions use a secret derived from the Supabase keys (no
persistent filesystem), and connections are not pooled across
invocations.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))


class VercelFilesTest(unittest.TestCase):
    def test_entrypoint_exposes_wsgi_app(self):
        entry = (ROOT / 'api' / 'index.py').read_text(encoding='utf-8')
        self.assertIn('from wsgi import app', entry)
        self.assertTrue((ROOT / 'wsgi.py').exists())

    def test_vercel_json_rewrites_and_bundling(self):
        config = json.loads((ROOT / 'vercel.json').read_text(encoding='utf-8'))
        rewrites = config['rewrites']
        # Every path (including /hdc_static/...) is served by the app through
        # the single catch-all rewrite into the Python entrypoint.
        self.assertTrue(any(
            r.get('source') == '/(.*)' and '__path=/$1' in r.get('destination', '')
            for r in rewrites))
        self.assertEqual(rewrites[-1]['destination'], '/api/index.py?__path=/$1')
        fn = config['functions']['api/index.py']
        self.assertIn('templates/**', fn['includeFiles'])
        self.assertIn('static/**', fn['includeFiles'])
        self.assertGreater(fn['maxDuration'], 0)

    def test_vercelignore_excludes_local_artifacts(self):
        ignore = (ROOT / '.vercelignore').read_text(encoding='utf-8')
        for needle in ('.venv', 'tests', 'node_modules'):
            self.assertIn(needle, ignore)


class VercelConfigTest(unittest.TestCase):
    def test_scratch_dir_defaults_to_tmp_on_vercel(self):
        from hdc.config import _is_vercel, load_settings
        with patch.dict(os.environ, {'VERCEL': '1'}):
            self.assertTrue(_is_vercel())
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop('VERCEL', None)
            self.assertFalse(_is_vercel())
        settings = load_settings(database_uri='postgresql://u:p@db.example.co:5432/postgres')
        with patch.dict(os.environ, {'VERCEL': '1', 'HDC_INSTANCE_DIR': ''}):
            settings = load_settings(database_uri='postgresql://u:p@db.example.co:5432/postgres')
        self.assertEqual(settings.instance_dir, '/tmp/hdc_instance')

    def test_secret_derived_from_service_key_on_vercel(self):
        from hdc.config import _resolve_secret_key
        settings = SimpleNamespace(instance_dir=tempfile.mkdtemp())
        env = {'VERCEL': '1', 'HDC_SECRET_KEY': '',
               'SUPABASE_SERVICE_ROLE_KEY': 'service-role-test-key'}
        with patch.dict(os.environ, env):
            first = _resolve_secret_key(settings)
            second = _resolve_secret_key(settings)
        self.assertEqual(first, second)  # stable across instances
        self.assertGreaterEqual(len(first), 32)
        # No file written: derivation replaces persistence on Vercel.
        self.assertFalse((Path(settings.instance_dir) / '.hdc_secret_key').exists())

    def test_engine_options_use_nullpool_on_vercel(self):
        from hdc.config import get_flask_config
        env = {'VERCEL': '1', 'HDC_SECRET_KEY': 'test-secret',
               'SUPABASE_DB_URL': 'postgresql://u:p@db.example.co:5432/postgres'}
        with patch.dict(os.environ, env):
            config = get_flask_config()
        from sqlalchemy.pool import NullPool
        self.assertIs(config['SQLALCHEMY_ENGINE_OPTIONS']['poolclass'], NullPool)

    def test_engine_options_disable_psycopg_prepared_statements(self):
        # Server-side prepared statements break behind Supabase's
        # transaction pooler ("prepared statement _pg3_0 does not exist"),
        # which aborted cold-start bootstrap.  They must stay disabled for
        # the psycopg3 dialect (and only there — psycopg2 rejects the arg).
        from hdc.config import engine_connect_args, get_flask_config
        env = {'VERCEL': '1', 'HDC_SECRET_KEY': 'test-secret',
               'SUPABASE_DB_URL': 'postgresql://u:p@db.example.co:5432/postgres'}
        with patch.dict(os.environ, env):
            config = get_flask_config()
        options = config['SQLALCHEMY_ENGINE_OPTIONS']
        if config['SQLALCHEMY_DATABASE_URI'].startswith('postgresql+psycopg://'):
            self.assertEqual(options['connect_args'], {'prepare_threshold': None})
        self.assertEqual(engine_connect_args('postgresql+psycopg://u:p@h/db'),
                         {'prepare_threshold': None})
        self.assertEqual(engine_connect_args('postgresql+psycopg2://u:p@h/db'), {})
        self.assertEqual(engine_connect_args('postgresql://u:p@h/db'), {})
        self.assertEqual(engine_connect_args(None), {})


if __name__ == '__main__':
    unittest.main()
