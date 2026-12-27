"""Cold-start independent worker processes against one empty PostgreSQL DB.

The children are real OS processes making real HTTP calls to a tiny local
fake Supabase Auth server, so the PostgreSQL advisory lock in
``_ensure_bootstrap_once`` is the only thing serializing first-admin
provisioning. The admin-create endpoint sleeps briefly to widen the race
window if that lock ever stops working.
"""
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from urllib.parse import unquote, urlparse

from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[1]


class _FakeAuthHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # keep test output clean
        pass

    def _send(self, status, payload):
        body = json.dumps(payload).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        length = int(self.headers.get('Content-Length') or 0)
        raw = self.rfile.read(length) if length else b''
        try:
            return json.loads(raw.decode('utf-8')) if raw else {}
        except (UnicodeDecodeError, ValueError):
            return {}

    def do_POST(self):
        path = urlparse(self.path).path
        body = self._body()
        if path == '/auth/v1/admin/users':
            time.sleep(0.3)
            email = str(body.get('email') or '').strip().lower()
            password = body.get('password')
            if not email or not password:
                return self._send(400, {'msg': 'Email and password are required'})
            with self.server.lock:
                if email in self.server.users_by_email:
                    return self._send(422, {'code': '422', 'msg': 'A test user with this email already exists'})
                identity = str(uuid.uuid4())
                self.server.users[identity] = (email, password)
                self.server.users_by_email[email] = identity
                self.server.create_count += 1
            return self._send(200, {
                'id': identity, 'email': email,
                'user_metadata': body.get('user_metadata', {}),
            })
        if path == '/auth/v1/token':
            email = str(body.get('email') or '').strip().lower()
            password = body.get('password')
            with self.server.lock:
                identity = self.server.users_by_email.get(email)
                known = self.server.users.get(identity) if identity else None
            if known and known == (email, password):
                return self._send(200, {
                    'access_token': f'token-{identity}',
                    'refresh_token': f'refresh-{identity}',
                    'user': {'id': identity, 'email': email},
                })
            return self._send(400, {'msg': 'Invalid login credentials'})
        if path == '/storage/v1/bucket':
            with self.server.lock:
                self.server.buckets.add(str(body.get('id') or ''))
            return self._send(200, {'id': body.get('id'), 'name': body.get('id'), 'public': False})
        if path.startswith('/storage/v1/object/'):
            return self._send(200, {'Key': path})
        return self._send(404, {'msg': f'Unhandled test request: POST {path}'})

    def do_GET(self):
        path = urlparse(self.path).path
        if path == '/auth/v1/user':
            token = str(self.headers.get('Authorization') or '')
            identity = token[len('Bearer token-'):] if token.startswith('Bearer token-') else ''
            with self.server.lock:
                known = self.server.users.get(identity)
            if known:
                return self._send(200, {'id': identity, 'email': known[0]})
            return self._send(401, {'msg': 'Invalid test token'})
        if path.startswith('/storage/v1/bucket/'):
            name = unquote(path[len('/storage/v1/bucket/'):]).strip('/')
            with self.server.lock:
                exists = name in self.server.buckets
            if exists:
                return self._send(200, {'id': name, 'name': name, 'public': False})
            return self._send(404, {'msg': 'Bucket not found'})
        if path.startswith('/storage/v1/object/list/'):
            return self._send(200, [])
        return self._send(404, {'msg': f'Unhandled test request: GET {path}'})

    def do_PUT(self):
        path = urlparse(self.path).path
        body = self._body()
        prefix = '/auth/v1/admin/users/'
        if path.startswith(prefix):
            identity = unquote(path[len(prefix):]).strip('/')
            with self.server.lock:
                if identity not in self.server.users:
                    return self._send(404, {'msg': 'Unknown test user'})
                email, password = self.server.users[identity]
                if 'email' in body:
                    email = str(body['email']).strip().lower()
                    self.server.users_by_email.pop(email, None)
                    self.server.users_by_email[email] = identity
                if 'password' in body:
                    password = body['password']
                self.server.users[identity] = (email, password)
            return self._send(200, {'id': identity, 'email': email})
        return self._send(404, {'msg': f'Unhandled test request: PUT {path}'})

    def do_DELETE(self):
        path = urlparse(self.path).path
        prefix = '/auth/v1/admin/users/'
        if path.startswith(prefix):
            identity = unquote(path[len(prefix):]).strip('/')
            with self.server.lock:
                known = self.server.users.pop(identity, None)
                if known:
                    self.server.users_by_email.pop(known[0], None)
            if known:
                return self._send(200, {})
            return self._send(404, {'msg': 'Unknown test user'})
        return self._send(404, {'msg': f'Unhandled test request: DELETE {path}'})


class ParallelBootstrapTest(unittest.TestCase):
    def test_three_independent_workers_initialize_one_database(self):
        from qa_support import prepare_test_environment, reset_test_database
        reset_test_database()
        uri = prepare_test_environment()

        server = ThreadingHTTPServer(('127.0.0.1', 0), _FakeAuthHandler)
        server.users = {}
        server.users_by_email = {}
        server.buckets = set()
        server.create_count = 0
        server.lock = threading.Lock()
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            port = server.server_address[1]
            with tempfile.TemporaryDirectory(prefix='hdc-bootstrap-race-') as tmp:
                env = dict(
                    os.environ,
                    HDC_ENV='prod', HDC_SECRET_KEY='bootstrap-race-test-only',
                    HDC_BOOTSTRAP_ADMIN_PASSWORD='Bootstrap-Race-Only-123',
                    HDC_INSTANCE_DIR=tmp, SUPABASE_DB_URL=uri,
                    SUPABASE_URL=f'http://127.0.0.1:{port}',
                    SUPABASE_ANON_KEY='test-anon',
                    SUPABASE_SERVICE_ROLE_KEY='test-service',
                    SUPABASE_AUTH_EMAIL_DOMAIN='hdc.test')
                script = '''
import sys
sys.path.insert(0, sys.argv[1])
from hdc.app import create_app
app = create_app()
with app.test_client() as client:
    assert client.get('/hdc/login').status_code == 200
'''
                def boot(_):
                    return subprocess.run(
                        [sys.executable, '-c', script, str(ROOT)],
                        cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)

                with ThreadPoolExecutor(max_workers=3) as pool:
                    results = list(pool.map(boot, range(3)))
                # Do not include provider payloads or SQL dumps in failures.
                self.assertEqual([r.returncode for r in results], [0, 0, 0],
                                 'Parallel bootstrap failed; reproduce in the isolated child process fixture')

                engine = create_engine(uri)
                try:
                    with engine.connect() as connection:
                        rows = connection.execute(text(
                            "SELECT username, supabase_id FROM hdc_user WHERE username = 'admin'"
                        )).fetchall()
                        unvalidated = connection.execute(text(
                            "SELECT COUNT(*) FROM pg_constraint "
                            "WHERE contype = 'f' AND NOT convalidated"
                        )).scalar()
                finally:
                    engine.dispose()
                self.assertEqual(len(rows), 1)
                self.assertEqual(server.create_count, 1)
                self.assertEqual(str(rows[0][1]), next(iter(server.users)))
                self.assertEqual(unvalidated, 0)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
