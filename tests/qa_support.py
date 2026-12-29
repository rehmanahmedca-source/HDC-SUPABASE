"""Disposable PostgreSQL fixtures with Supabase Auth/Storage test doubles.

No fixture writes a local database.  By default a temporary PostgreSQL server is
started through the optional ``pgserver`` test dependency.  A deployment can
instead set ``HDC_TEST_DATABASE_URL`` to a dedicated disposable database; the
fixture drops and recreates its public schema between tests.
"""

from __future__ import annotations

import atexit
import os
import tempfile
import unittest
import uuid
import sys
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote

from sqlalchemy import create_engine, text


# Discovery imports test modules as top-level modules, while direct runs often
# import them as ``tests.test_*``.  Without one shared fixture module, those two
# import paths create independent Auth/Storage dictionaries and transports.
if __name__ == 'qa_support':
    sys.modules.setdefault('tests.qa_support', sys.modules[__name__])
elif __name__ == 'tests.qa_support':
    sys.modules.setdefault('qa_support', sys.modules[__name__])


_PG_SERVER = None
_PG_ROOT = None
_TEST_ENGINE = None
_TEST_URI = None
_DOUBLES_INSTALLED = False
_AUTH_CREDENTIALS = {}
_STORAGE_OBJECTS = {}


def _start_postgres():
    global _PG_SERVER, _PG_ROOT, _TEST_ENGINE, _TEST_URI
    try:
        import pgserver
    except ImportError:
        pgserver = None
    # patch.dict() in individual tests restores PATH on teardown.  Re-add the
    # bundled client tools on every initialization, even when reusing _TEST_URI.
    if pgserver is not None:
        bin_dir = Path(pgserver.__file__).parent / 'pginstall' / 'bin'
        if str(bin_dir) not in os.environ.get('PATH', '').split(os.pathsep):
            os.environ['PATH'] = str(bin_dir) + os.pathsep + os.environ.get('PATH', '')
    explicit = (os.environ.get('HDC_TEST_DATABASE_URL') or '').strip()
    if explicit:
        from hdc.config import normalize_database_url
        uri = normalize_database_url(explicit)
        if uri != _TEST_URI:
            _TEST_URI = uri
            if _TEST_ENGINE is not None:
                _TEST_ENGINE.dispose()
            _TEST_ENGINE = create_engine(uri, isolation_level='AUTOCOMMIT')
        return uri
    if _TEST_URI:
        return _TEST_URI
    if pgserver is None:  # pragma: no cover - depends on test extras
        raise unittest.SkipTest(
            'PostgreSQL test fixture requires pgserver or HDC_TEST_DATABASE_URL.')
    _PG_ROOT = Path(tempfile.mkdtemp(prefix='hdc-postgres-tests-'))
    _PG_SERVER = pgserver.PostgresServer(_PG_ROOT / 'pgdata', cleanup_mode='delete')
    from hdc.config import normalize_database_url
    _TEST_URI = normalize_database_url(_PG_SERVER.get_uri('postgres'))
    _TEST_ENGINE = create_engine(_TEST_URI, isolation_level='AUTOCOMMIT')
    return _TEST_URI


def reset_test_database():
    """Drop and recreate only the disposable test database's public schema."""
    # Provider doubles belong to the schema being reset; retaining identities
    # from a previous app can make a login return another app's user id.
    _AUTH_CREDENTIALS.clear()
    _STORAGE_OBJECTS.clear()
    uri = _start_postgres()
    engine = create_engine(uri, isolation_level='AUTOCOMMIT')
    try:
        with engine.connect() as connection:
            # Earlier test apps in this process may still hold pooled
            # connections on the shared disposable server.  Terminate those
            # stale backends (never this reset connection) so a long full
            # suite cannot exhaust max_connections and DROP SCHEMA cannot
            # block behind their idle sessions.
            connection.execute(text(
                'SELECT pg_terminate_backend(pid) FROM pg_stat_activity '
                'WHERE pid <> pg_backend_pid() AND datname = current_database()'))
            connection.execute(text('DROP SCHEMA public CASCADE'))
            connection.execute(text('CREATE SCHEMA public'))
    finally:
        engine.dispose()


def _install_auth_doubles():
    """Install a fake Supabase HTTP transport, not fake application methods.

    Keeping ``supabase_auth`` and ``supabase_storage`` intact is important:
    their error handling, identity linking and signed-URL behaviour are part
    of the application contract under test.
    """
    global _DOUBLES_INSTALLED
    if _DOUBLES_INSTALLED:
        return
    from urllib.parse import unquote, urljoin, urlsplit
    from hdc.services import supabase_auth, supabase_storage, supabase_client
    from hdc.services.supabase_client import SupabaseAPIError, SupabaseClient

    banned = set()
    buckets = set()

    class FakeTransport:
        object_path = staticmethod(SupabaseClient.object_path)

        def signed_url(self, signed_path):
            return urljoin('https://auth.test/', str(signed_path or ''))

        @staticmethod
        def _identity(token, prefix='token-'):
            value = str(token or '')
            if not value.startswith(prefix):
                raise SupabaseAPIError('Invalid test token', status=401)
            return value[len(prefix):]

        def _auth(self, method, route, token, service, anon, body):
            del service, anon
            if route == '/auth/v1/token' and method == 'POST':
                query = urlsplit(route).query
                # ``route`` has already had its query removed; the password
                # grant and refresh grant are distinguished by the payload.
                if 'refresh_token' in body:
                    identity = self._identity(body.get('refresh_token'), 'refresh-')
                    if identity not in _AUTH_CREDENTIALS or identity in banned:
                        raise SupabaseAPIError('Invalid test refresh token', status=400)
                    return self._grant(identity)
                email = str(body.get('email') or '').strip().lower()
                password = body.get('password')
                for identity, (known_email, known_password) in list(_AUTH_CREDENTIALS.items()):
                    if (known_email == email and known_password == password
                            and identity not in banned):
                        return self._grant(identity)
                raise SupabaseAPIError('Invalid test credentials', status=400)
            if route == '/auth/v1/user' and method == 'GET':
                identity = self._identity(token)
                if identity not in _AUTH_CREDENTIALS or identity in banned:
                    raise SupabaseAPIError('Invalid test token', status=401)
                email, _password = _AUTH_CREDENTIALS[identity]
                return {'id': identity, 'email': email, 'user': {'id': identity, 'email': email}}
            if route == '/auth/v1/logout' and method == 'POST':
                self._identity(token)
                return None
            if route == '/auth/v1/admin/users' and method == 'GET':
                return {'users': [{'id': identity, 'email': email}
                                  for identity, (email, _pw)
                                  in _AUTH_CREDENTIALS.items()]}
            if route == '/auth/v1/admin/users' and method == 'POST':
                email = str(body.get('email') or '').strip().lower()
                password = body.get('password')
                if not email or not password:
                    raise SupabaseAPIError('Email and password are required', status=400)
                if any(known == email for known, _ in _AUTH_CREDENTIALS.values()):
                    raise SupabaseAPIError('A test user with this email already exists', status=422)
                identity = str(uuid.uuid4())
                _AUTH_CREDENTIALS[identity] = (email, password)
                return {'id': identity, 'email': email,
                        'user_metadata': body.get('user_metadata', {})}
            prefix = '/auth/v1/admin/users/'
            if route.startswith(prefix):
                identity = unquote(route[len(prefix):]).strip('/')
                if identity not in _AUTH_CREDENTIALS:
                    raise SupabaseAPIError('Unknown test user', status=404)
                if method == 'DELETE':
                    _AUTH_CREDENTIALS.pop(identity, None)
                    banned.discard(identity)
                    return None
                if method == 'PUT':
                    email, password = _AUTH_CREDENTIALS[identity]
                    if 'password' in body:
                        password = body['password']
                    if 'email' in body:
                        email = str(body['email']).strip().lower()
                    _AUTH_CREDENTIALS[identity] = (email, password)
                    duration = str(body.get('ban_duration', '0s'))
                    if duration in ('0s', '0', ''):
                        banned.discard(identity)
                    else:
                        banned.add(identity)
                    return {'id': identity, 'email': email}
            raise SupabaseAPIError(f'Unhandled test Auth request: {method} {route}', status=404)

        @staticmethod
        def _grant(identity):
            return {'access_token': f'token-{identity}',
                    'refresh_token': f'refresh-{identity}',
                    'user': {'id': identity}}

        def _storage(self, method, route, body, data, headers, raw):
            del headers
            parts = route.strip('/').split('/')
            # parts starts with storage, v1, then the operation.
            if len(parts) < 3:
                raise SupabaseAPIError('Invalid test Storage path', status=400)
            operation = parts[2]
            if operation == 'bucket' and method == 'POST' and len(parts) == 3:
                buckets.add(str(body.get('id') or ''))
                return {'id': body.get('id'), 'public': False}
            if len(parts) < 4:
                raise SupabaseAPIError('Invalid test Storage path', status=400)
            if operation == 'bucket':
                name = unquote(parts[3])
                if method == 'GET':
                    if name not in buckets:
                        raise SupabaseAPIError('Unknown test bucket', status=404)
                    return {'id': name, 'name': name, 'public': False}
            if operation == 'object' and len(parts) >= 4:
                bucket_name = unquote(parts[3])
                path = '/'.join(unquote(part) for part in parts[4:]).lstrip('/')
                key = (bucket_name, path)
                if method == 'POST' and route.startswith('/storage/v1/object/sign/'):
                    # This branch is unreachable for the sign operation because
                    # its route is handled below; retained for clarity.
                    raise SupabaseAPIError('Invalid signed URL request', status=400)
                if method == 'POST' and len(parts) >= 5:
                    _STORAGE_OBJECTS[key] = bytes(data or b'')
                    buckets.add(bucket_name)
                    return {'Key': f'{bucket_name}/{path}'}
                if method == 'GET' and len(parts) >= 5:
                    if key not in _STORAGE_OBJECTS:
                        raise SupabaseAPIError('Test object not found', status=404)
                    payload = _STORAGE_OBJECTS[key]
                    if raw:
                        return payload, 'application/octet-stream', 200
                    return payload
                if method == 'DELETE' and len(parts) == 4:
                    prefixes = body.get('prefixes') or []
                    for prefix in prefixes:
                        _STORAGE_OBJECTS.pop((bucket_name, str(prefix).lstrip('/')), None)
                    return None
            if operation == 'object' and route.startswith('/storage/v1/object/sign/'):
                # ``parts`` for a signed URL is storage/v1/object/sign/bucket/path.
                if len(parts) < 6 or method != 'POST':
                    raise SupabaseAPIError('Invalid signed URL request', status=400)
                bucket_name = unquote(parts[4])
                path = '/'.join(unquote(part) for part in parts[5:]).lstrip('/')
                if (bucket_name, path) not in _STORAGE_OBJECTS:
                    raise SupabaseAPIError('Test object not found', status=404)
                return {'signedURL': f'/storage/v1/object/sign/{bucket_name}/{path}?token=test'}
            if operation == 'object' and route.startswith('/storage/v1/object/list/'):
                # The list route has the same initial operation spelling; handle
                # it before the ordinary object branch in the dispatcher below.
                raise SupabaseAPIError('Invalid list request', status=400)
            raise SupabaseAPIError(f'Unhandled test Storage request: {method} {route}', status=404)

        def request(self, method, path, *, token=None, service=False, anon=False,
                    json_body=None, data=None, headers=None, raw=False):
            parsed = urlsplit(str(path))
            route = unquote(parsed.path)
            body = json_body or {}
            if route.startswith('/auth/v1/'):
                return self._auth(method.upper(), route, token, service, anon, body)
            if route.startswith('/storage/v1/object/sign/'):
                parts = route.strip('/').split('/')
                if len(parts) < 6 or method.upper() != 'POST':
                    raise SupabaseAPIError('Invalid signed URL request', status=400)
                bucket_name = parts[4]
                object_name = '/'.join(parts[5:]).lstrip('/')
                if (bucket_name, object_name) not in _STORAGE_OBJECTS:
                    raise SupabaseAPIError('Test object not found', status=404)
                return {'signedURL': f'/storage/v1/object/sign/{bucket_name}/{object_name}?token=test'}
            if route.startswith('/storage/v1/object/list/'):
                bucket_name = route.rsplit('/', 1)[-1]
                if method.upper() != 'POST':
                    raise SupabaseAPIError('Invalid list request', status=400)
                prefix = str(body.get('prefix') or '').strip('/')
                offset = int(body.get('offset') or 0)
                limit = int(body.get('limit') or 1000)
                entries = {}
                for (bucket, object_name), contents in _STORAGE_OBJECTS.items():
                    if bucket != bucket_name:
                        continue
                    if prefix and object_name != prefix and not object_name.startswith(prefix + '/'):
                        continue
                    relative = object_name[len(prefix):].lstrip('/') if prefix else object_name
                    if not relative:
                        continue
                    first, separator, _rest = relative.partition('/')
                    if separator:
                        entries[first] = {'name': first, 'id': None, 'metadata': {}}
                    else:
                        entries[first] = {
                            'name': first, 'id': object_name,
                            'metadata': {'size': len(contents)},
                            'created_at': '2026-01-01T00:00:00Z',
                            'updated_at': '2026-01-01T00:00:00Z',
                        }
                values = [entries[name] for name in sorted(entries)]
                return values[offset:offset + limit]
            if route.startswith('/storage/v1/'):
                return self._storage(method.upper(), route, body, data, headers, raw)
            raise SupabaseAPIError(f'Unhandled test Supabase request: {method} {route}', status=404)

    fake = FakeTransport()
    # Both modules import ``client`` directly, so patch all three references.
    supabase_auth.client = lambda: fake
    supabase_storage.client = lambda: fake
    supabase_client.client = lambda: fake
    _DOUBLES_INSTALLED = True


def _install_storage_doubles():
    """Storage uses the same fake transport as Auth."""
    _install_auth_doubles()


def prepare_test_environment(instance_dir=None, database_uri=None):
    """Configure a disposable Postgres URI and fake provider credentials."""
    if database_uri:
        os.environ['HDC_TEST_DATABASE_URL'] = str(database_uri)
    uri = _start_postgres()
    _install_auth_doubles()
    _install_storage_doubles()
    os.environ.update({
        'HDC_ENV': 'test', 'HDC_SECRET_KEY': 'release-test-only',
        'SUPABASE_DB_URL': uri, 'SUPABASE_URL': 'https://auth.test',
        'SUPABASE_ANON_KEY': 'test-anon', 'SUPABASE_SERVICE_ROLE_KEY': 'test-service',
        'SUPABASE_AUTH_EMAIL_DOMAIN': 'hdc.test',
    })
    # Individual legacy regression modules choose their own disposable admin
    # password at import time.  Honor that explicit value instead of making
    # their module-level login constant stale on the first app creation.
    os.environ.setdefault('HDC_BOOTSTRAP_ADMIN_PASSWORD', 'Release-Test-Only-123')
    if instance_dir:
        os.environ['HDC_INSTANCE_DIR'] = str(instance_dir)
    return uri


def create_test_app(config_overrides=None, *, reset=True):
    """Create an app against disposable Postgres, never a local database file."""
    overrides = dict(config_overrides or {})
    uri = overrides.get('SQLALCHEMY_DATABASE_URI')
    if uri and not str(uri).lower().startswith(('postgresql:', 'postgresql+', 'postgres:')):
        raise ValueError('Test apps require a PostgreSQL URI.')
    if uri:
        from hdc.config import normalize_database_url
        uri = normalize_database_url(uri)
        overrides['SQLALCHEMY_DATABASE_URI'] = uri
    instance_dir = overrides.get('HDC_INSTANCE_DIR')
    prepare_test_environment(instance_dir=instance_dir, database_uri=uri)
    if reset:
        reset_test_database()
    # NullPool: a full discovery run creates hundreds of test apps against one
    # disposable server; pooled connections from discarded apps would exhaust
    # its connection ceiling.  Test throughput is unaffected materially.
    engine_options = dict(overrides.get('SQLALCHEMY_ENGINE_OPTIONS') or {})
    engine_options.setdefault('poolclass', __import__('sqlalchemy', fromlist=['NullPool']).NullPool)
    overrides['SQLALCHEMY_ENGINE_OPTIONS'] = engine_options
    from hdc.app import create_app
    return create_app(overrides)


@atexit.register
def _cleanup_postgres():
    if _TEST_ENGINE is not None:
        _TEST_ENGINE.dispose()
    if _PG_SERVER is not None:
        _PG_SERVER.cleanup()


def establish_test_session(client, user_id, password=None, csrf_token=None):
    """Create a provider-backed Flask-Login session for a test fixture.

    This is deliberately not a production authentication bypass: it obtains a
    grant through ``supabase_auth.sign_in`` and lets the normal ``load_user``
    validator check the resulting token on subsequent requests.
    """
    from hdc.extensions import db
    from hdc.models.auth import HDCUser
    from hdc.services import supabase_auth

    app = client.application
    with app.app_context():
        user = db.session.get(HDCUser, int(user_id))
        if user is None:
            raise ValueError(f'Unknown test user id: {user_id}')
        if password is None:
            credentials = [known_password for known_email, known_password
                           in _AUTH_CREDENTIALS.values() if known_email == user.auth_email]
            if len(credentials) != 1:
                raise ValueError('Provision the test user or supply its password explicitly')
            password = credentials[0]
        grant = supabase_auth.sign_in(user.auth_email, password)
        access_token, refresh_token, supabase_id = supabase_auth.session_tokens(grant)
        if not access_token or str(supabase_id) != str(user.supabase_id):
            raise ValueError('The test provider returned an invalid grant')
        with client.session_transaction() as session:
            session['_user_id'] = str(user.id)
            session['_fresh'] = True
            session['_hdc_auth_version'] = int(user.auth_version or 0)
            session['_supabase_access_token'] = access_token
            session['_supabase_refresh_token'] = refresh_token
            session['_supabase_user_id'] = str(supabase_id)
            if csrf_token is not None:
                session['_csrf_token'] = csrf_token
            else:
                session.setdefault('_csrf_token', uuid.uuid4().hex)


class IsolatedAppTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='hdc-release-test-')
        self.addCleanup(self.tmp.cleanup)
        self.env = patch.dict(os.environ, {
            'HDC_ENV': 'test', 'HDC_SECRET_KEY': 'release-test-only',
            'HDC_BOOTSTRAP_ADMIN_PASSWORD': 'Release-Test-Only-123',
            'HDC_INSTANCE_DIR': self.tmp.name,
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        self.app = create_test_app({'TESTING': True, 'HDC_INSTANCE_DIR': self.tmp.name})
        self.addCleanup(self.dispose)
        self.client = self.app.test_client()
        self.login()

    def dispose(self):
        with self.app.app_context():
            from hdc.extensions import db
            db.session.remove()
            db.engine.dispose()

    def login(self):
        self.client.get('/hdc/login')
        with self.client.session_transaction() as session:
            self.token = session['_csrf_token']
        response = self.client.post('/hdc/login', data={
            'username': 'admin', 'password': 'Release-Test-Only-123', '_csrf_token': self.token})
        self.assertEqual(response.status_code, 302)
        with self.client.session_transaction() as session:
            self.assertIn('_user_id', session)
            self.token = session['_csrf_token']

    def form(self, url, **data):
        response = self.client.post(url, data=dict(data, _csrf_token=self.token))
        self.assertEqual(response.status_code, 302, (url, response.get_data(as_text=True)[:300]))
        return response

    def api(self, url, data, method='POST', expected=200):
        response = self.client.open(url, method=method, json=data,
                                    headers={'X-CSRFToken': self.token})
        self.assertEqual(response.status_code, expected, (url, response.get_data(as_text=True)[:300]))
        return response.get_json()
