"""Mandatory Supabase configuration for HDC ERP.

There is exactly one database backend: Supabase Postgres.  Authentication and
operator files use the Supabase Auth and Storage HTTPS APIs.  Settings are
loaded lazily so model/schema tooling can be imported without connecting to a
database; creating the Flask application validates the complete configuration.
"""

from dataclasses import dataclass
import os
import secrets


BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))


def _load_local_env():
    """Load simple KEY=VALUE pairs from .env without replacing the environment."""
    env_path = os.path.join(BASE_DIR, '.env')
    if not os.path.exists(env_path):
        return
    try:
        with open(env_path, 'r', encoding='utf-8') as handle:
            for raw in handle:
                line = raw.strip()
                if not line or line.startswith('#') or '=' not in line:
                    continue
                key, value = line.split('=', 1)
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = value
    except Exception as exc:  # pragma: no cover - local configuration I/O
        print(f'[HDC ERP] Warning: failed to load .env: {exc}')


_load_local_env()


def _env_first(*names, default=''):
    for name in names:
        value = (os.environ.get(name) or '').strip()
        if value:
            return value
    return default


def supabase_database_url():
    """Return the configured Supabase Postgres connection URL."""
    return _env_first('SUPABASE_DB_URL', 'SUPABASE_DATABASE_URL')


def _is_postgres_uri(value):
    return str(value or '').strip().lower().startswith(
        ('postgresql:', 'postgresql+', 'postgres:'))


def normalize_database_url(raw_url):
    """Return a SQLAlchemy PostgreSQL URL and reject every other backend."""
    value = (raw_url or '').strip()
    if value.lower().startswith('postgres://'):
        value = 'postgresql://' + value[len('postgres://'):]
    if not _is_postgres_uri(value):
        raise RuntimeError(
            'A Supabase Postgres URL is required. Set SUPABASE_DB_URL or '
            'SUPABASE_DATABASE_URL to a postgresql:// or postgres:// URL. '
            'Only Supabase Postgres connection URLs are supported.')
    if value.startswith('postgresql://'):
        try:
            import psycopg  # noqa: F401
        except ImportError:
            return 'postgresql+psycopg2://' + value[len('postgresql://'):]
        return 'postgresql+psycopg://' + value[len('postgresql://'):]
    return value


def engine_connect_args(database_uri):
    """DBAPI connect args that are safe behind Supabase's pooler.

    psycopg3 turns repeated statements into server-side prepared statements
    by default.  Behind Supavisor/PgBouncer transaction pooling the backend
    serving a connection can change between transactions (and shared
    backends collide on names), which surfaces as ``prepared statement
    "_pg3_0" does not exist`` / ``already exists``.  Disabling prepared
    statements (``prepare_threshold=None``) removes that whole failure
    class at a negligible cost for this app's query volume.  Only the
    psycopg3 dialect accepts the argument, so it is scoped to it.
    """
    if str(database_uri or '').startswith('postgresql+psycopg://'):
        return {'prepare_threshold': None}
    return {}


def _resolve_scratch_path(raw_path):
    value = (raw_path or '').strip()
    if not value:
        value = os.path.join(BASE_DIR, 'hdc_instance')
    value = os.path.expanduser(value)
    if not os.path.isabs(value):
        value = os.path.join(BASE_DIR, value)
    return os.path.abspath(value)


@dataclass(frozen=True)
class AppSettings:
    """Settings for one application instance.

    ``instance_dir`` is only a scratch area for temporary archive extraction
    and restore processing.  It is never a database, drawing, photo, backup,
    or estimation data store.
    """

    base_dir: str
    instance_dir: str
    database_uri: str


def _is_vercel():
    """True when running on Vercel (serverless, read-only project FS)."""
    return bool((os.environ.get('VERCEL') or '').strip())


def load_settings(instance_dir=None, database_uri=None):
    """Build settings from the required Supabase environment.

    An explicit PostgreSQL URI may be supplied by a CLI or isolated test
    fixture.  It is still validated as PostgreSQL; no local database path is
    accepted.
    """
    _load_local_env()
    raw_uri = (database_uri or supabase_database_url()).strip()
    if not raw_uri:
        raise RuntimeError(
            'SUPABASE_DB_URL (or SUPABASE_DATABASE_URL) is required. '
            'The application cannot start without Supabase Postgres.')
    raw_instance = (instance_dir if instance_dir is not None
                    else os.environ.get('HDC_INSTANCE_DIR'))
    if not raw_instance and _is_vercel():
        # Serverless filesystems are read-only except /tmp (ephemeral,
        # per-instance) — the only place scratch work may go on Vercel.
        raw_instance = '/tmp/hdc_instance'
    return AppSettings(
        base_dir=BASE_DIR,
        instance_dir=_resolve_scratch_path(raw_instance),
        database_uri=normalize_database_url(raw_uri),
    )


_DEFAULT_SETTINGS = None


def _default_settings():
    global _DEFAULT_SETTINGS
    if _DEFAULT_SETTINGS is None:
        _DEFAULT_SETTINGS = load_settings()
    return _DEFAULT_SETTINGS


def settings_for_app(config_overrides=None):
    """Build settings from the required Supabase Postgres configuration."""
    overrides = config_overrides or {}
    uri = str(overrides.get('SQLALCHEMY_DATABASE_URI') or '').strip()
    return load_settings(
        instance_dir=overrides.get('HDC_INSTANCE_DIR'),
        database_uri=uri or None,
    )


def get_runtime_settings():
    """Return settings for the active Flask app, or lazy CLI defaults."""
    try:
        from flask import current_app
        settings = current_app.extensions.get('hdc_settings')
        if settings is not None:
            return settings
    except (ImportError, RuntimeError):
        pass
    return _default_settings()


def ensure_dirs(settings=None):
    """Create only the scratch directory used for temporary processing."""
    settings = settings or get_runtime_settings()
    os.makedirs(settings.instance_dir, exist_ok=True)


def _config_value(config, name, *aliases):
    if config is not None:
        for key in (name,) + aliases:
            candidate = config.get(key)
            if candidate is not None and str(candidate).strip():
                return str(candidate).strip()
    return _env_first(name, *aliases)


def validate_supabase_configuration(config=None):
    """Fail closed unless Postgres, Auth, and Storage are fully configured."""
    missing = []
    if not _config_value(config, 'SUPABASE_URL', 'SUPABASE_PROJECT_URL'):
        missing.append('SUPABASE_URL')
    if not _config_value(config, 'SUPABASE_ANON_KEY'):
        missing.append('SUPABASE_ANON_KEY')
    if not _config_value(config, 'SUPABASE_SERVICE_ROLE_KEY', 'SUPABASE_SERVICE_KEY'):
        missing.append('SUPABASE_SERVICE_ROLE_KEY')
    if missing:
        raise RuntimeError(
            'Supabase configuration is incomplete; missing ' + ', '.join(missing) +
            '. Auth and Storage cannot fall back to local services.')
    for name in ('SUPABASE_AUTH_ENABLED', 'SUPABASE_STORAGE_ENABLED',
                 'HDC_SUPABASE_MODE', 'HDC_SUPABASE_AUTH_ENABLED',
                 'HDC_SUPABASE_STORAGE_ENABLED'):
        raw = _config_value(config, name)
        if raw and raw.lower() not in ('1', 'true', 'yes', 'on'):
            raise RuntimeError(
                f'{name} cannot disable Supabase; this deployment is Supabase-only.')
    return True


def _resolve_secret_key(settings):
    """Flask signing secret: env value, else a persisted generated one.

    Operators only have to supply the four Supabase keys. When
    ``HDC_SECRET_KEY`` is absent, a random secret is generated once and
    stored (mode 0600) in the scratch instance directory so sessions stay
    valid across restarts and workers on this host. Delete the file to
    rotate it (everyone is signed out). Multi-host deployments should set
    ``HDC_SECRET_KEY`` explicitly so all hosts share one secret.
    """
    env_secret = (os.environ.get('HDC_SECRET_KEY') or '').strip()
    if env_secret:
        return env_secret
    if _is_vercel():
        # No writable persistent filesystem on Vercel: derive a stable
        # secret from the Supabase service-role key (already required and
        # server-only). Stable across instances; rotates with that key.
        # Set HDC_SECRET_KEY explicitly to decouple it from the API key.
        import hashlib
        import hmac
        material = (os.environ.get('SUPABASE_SERVICE_ROLE_KEY')
                    or os.environ.get('SUPABASE_ANON_KEY') or '').strip()
        if material:
            print('[HDC ERP] Vercel: deriving session secret from Supabase '
                  'keys (set HDC_SECRET_KEY to override).')
            return hmac.new(
                material.encode('utf-8'),
                b'hdc-flask-session-secret-v1',
                hashlib.sha256).hexdigest()
    path = os.path.join(settings.instance_dir, '.hdc_secret_key')
    try:
        with open(path, encoding='utf-8') as handle:
            existing = handle.read().strip()
        if len(existing) >= 32:
            return existing
    except OSError:
        pass
    generated = secrets.token_urlsafe(48)
    try:
        os.makedirs(settings.instance_dir, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            handle.write(generated)
        # Re-read so concurrent workers converge on the same stored secret.
        with open(path, encoding='utf-8') as handle:
            stored = handle.read().strip()
        print('[HDC ERP] HDC_SECRET_KEY not set; generated and saved one to '
              f'{path} (delete the file to rotate it).')
        return stored or generated
    except OSError:
        print('[HDC ERP] WARNING: could not persist a generated '
              'HDC_SECRET_KEY; sessions will reset on restart. '
              'Set HDC_SECRET_KEY in the environment.')
        return generated


def get_flask_config(settings=None):
    """Return secure Flask defaults for the Supabase-only application."""
    settings = settings or get_runtime_settings()
    secret = _resolve_secret_key(settings)
    environment = (os.environ.get('HDC_ENV') or 'dev').strip().lower()
    if not _is_postgres_uri(settings.database_uri):
        raise RuntimeError('The active database URI must be Supabase Postgres.')
    secure_cookie = environment in ('prod', 'production')
    engine_options = {'pool_pre_ping': True}
    if _is_vercel():
        # Serverless: never pool across invocations — each checkout gets a
        # fresh connection (use Supabase's session-mode pooler or direct).
        engine_options['poolclass'] = __import__(
            'sqlalchemy.pool', fromlist=['NullPool']).NullPool
    connect_args = engine_connect_args(settings.database_uri)
    if connect_args:
        engine_options['connect_args'] = connect_args
    return {
        'SECRET_KEY': secret,
        'SQLALCHEMY_DATABASE_URI': settings.database_uri,
        'SQLALCHEMY_ENGINE_OPTIONS': engine_options,
        'SQLALCHEMY_TRACK_MODIFICATIONS': False,
        'HDC_SUPABASE_MODE': True,
        'HDC_SUPABASE_AUTH_ENABLED': True,
        'HDC_SUPABASE_STORAGE_ENABLED': True,
        'SUPABASE_URL': _env_first('SUPABASE_URL', 'SUPABASE_PROJECT_URL'),
        'SUPABASE_ANON_KEY': _env_first('SUPABASE_ANON_KEY'),
        'SUPABASE_SERVICE_ROLE_KEY': _env_first(
            'SUPABASE_SERVICE_ROLE_KEY', 'SUPABASE_SERVICE_KEY'),
        'SUPABASE_AUTH_EMAIL_DOMAIN': _env_first(
            'SUPABASE_AUTH_EMAIL_DOMAIN', default='hdc.local'),
        'SUPABASE_DRAWINGS_BUCKET': _env_first(
            'SUPABASE_DRAWINGS_BUCKET', 'SUPABASE_STORAGE_BUCKET_DRAWINGS',
            default='hdc-stage-drawings'),
        'SUPABASE_TOOL_PHOTOS_BUCKET': _env_first(
            'SUPABASE_TOOL_PHOTOS_BUCKET', 'SUPABASE_STORAGE_BUCKET_TOOL_PHOTOS',
            default='hdc-tool-photos'),
        'SUPABASE_BACKUPS_BUCKET': _env_first(
            'SUPABASE_BACKUPS_BUCKET', 'SUPABASE_STORAGE_BUCKET_BACKUPS',
            default='hdc-backups'),
        'HDC_FRAME_ANCESTORS': (os.environ.get('HDC_FRAME_ANCESTORS') or '').strip(),
        'SESSION_COOKIE_HTTPONLY': True,
        'SESSION_COOKIE_SAMESITE': 'Lax',
        'SESSION_COOKIE_SECURE': secure_cookie,
        'REMEMBER_COOKIE_HTTPONLY': True,
        'REMEMBER_COOKIE_SAMESITE': 'Lax',
        'REMEMBER_COOKIE_SECURE': secure_cookie,
        'HDC_LOGIN_MAX_ATTEMPTS': int(os.environ.get('HDC_LOGIN_MAX_ATTEMPTS', '5') or 5),
        'HDC_LOGIN_WINDOW_SECONDS': int(os.environ.get('HDC_LOGIN_WINDOW_SECONDS', '300') or 300),
        'HDC_LOGIN_LOCKOUT_SECONDS': int(os.environ.get('HDC_LOGIN_LOCKOUT_SECONDS', '900') or 900),
        'HDC_DAY_CLOSE_DIFFERENCE_THRESHOLD': float(
            os.environ.get('HDC_DAY_CLOSE_DIFFERENCE_THRESHOLD', '5000') or 5000),
    }
