"""Application configuration and per-app runtime paths.

Configuration is read from the environment (and an optional local ``.env``)
without baking a database path into the application package.  The legacy
module-level constants are retained for compatibility with ``hdc_erp``;
request-time code should use :func:`get_runtime_settings` instead so multiple
factory-created apps can safely coexist in one process.
"""

from dataclasses import dataclass
import os


BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))


def _load_local_env():
    """Load simple KEY=VALUE pairs from ``.env`` without overriding env vars."""
    env_path = os.path.join(BASE_DIR, '.env')
    if not os.path.exists(env_path):
        return
    try:
        with open(env_path, 'r', encoding='utf-8') as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith('#') or '=' not in line:
                    continue
                k, v = line.split('=', 1)
                key = k.strip()
                val = v.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = val
    except Exception as ex:
        print(f'[HDC ERP] Warning: failed to load .env: {ex}')


# This must happen before settings are constructed.  The original monolith
# supported .env files and production deployments rely on env precedence.
_load_local_env()


def _env_first(*names, default=''):
    """Return the first non-empty environment value from ``names``."""
    for name in names:
        value = (os.environ.get(name) or '').strip()
        if value:
            return value
    return default


def supabase_database_url():
    """Return the configured Supabase Postgres connection URL, if any."""
    return _env_first('SUPABASE_DB_URL', 'SUPABASE_DATABASE_URL')


def normalize_database_url(raw_url):
    """Make a Postgres URL usable by SQLAlchemy without changing its host.

    Supabase dashboard URLs commonly start with ``postgresql://`` or
    ``postgres://``.  SQLAlchemy needs an explicit DBAPI name; psycopg 3 is
    preferred, with psycopg2 as a compatibility option for older deployments.
    """
    value = (raw_url or '').strip()
    if value.startswith('postgres://'):
        value = 'postgresql://' + value[len('postgres://'):]
    if value.startswith('postgresql://'):
        try:
            import psycopg  # noqa: F401
            return 'postgresql+psycopg://' + value[len('postgresql://'):]
        except ImportError:
            return 'postgresql+psycopg2://' + value[len('postgresql://'):]
    return value


def _env_flag(name, default=False):
    raw = (os.environ.get(name) or '').strip().lower()
    if not raw:
        return default
    return raw in ('1', 'true', 'yes', 'on')


def _is_postgres_uri(value):
    return str(value or '').strip().lower().startswith(
        ('postgresql:', 'postgresql+', 'postgres:'))


def _is_sqlite_uri(value):
    return str(value or '').strip().lower().startswith('sqlite:')


def full_baas_requested():
    """Return whether the operator explicitly requested the full BaaS mode.

    ``HDC_MODE=full_baas`` is the readable deployment setting.  The boolean
    aliases are accepted for existing environment-driven launchers.  This is
    a validation request, not a second database selector: the actual connection
    still comes from ``SUPABASE_DB_URL`` (or an explicit SQLite factory path).
    """
    for name in ('HDC_MODE', 'HDC_DEPLOYMENT_MODE', 'HDC_BACKEND'):
        if (os.environ.get(name) or '').strip().lower() == 'full_baas':
            return True
    return any(_env_flag(name) for name in ('FULL_BAAS', 'HDC_FULL_BAAS'))


def supabase_mode():
    """Whether the application should use its Supabase Postgres backend."""
    return bool(supabase_database_url())


def supabase_auth_enabled():
    """Whether login should be delegated to Supabase Auth.

    In full Supabase mode this is deliberately true even while credentials are
    incomplete.  The Auth service then raises a useful configuration error;
    it must never silently authenticate against the old local password hash.
    ``SUPABASE_AUTH_ENABLED=0`` is available for a deliberate DB-only test
    deployment, and ``SUPABASE_AUTH_ENABLED=1`` can enable Auth with SQLite for
    isolated integration tests.
    """
    if (os.environ.get('SUPABASE_AUTH_ENABLED') or '').strip():
        return _env_flag('SUPABASE_AUTH_ENABLED')
    if supabase_mode():
        return True
    return _env_flag('SUPABASE_AUTH_ENABLED')


def supabase_storage_enabled():
    """Whether operator files should use Supabase Storage.

    As with Auth, full Supabase mode fails closed instead of writing operator
    files to the checkout when Storage variables are missing.
    """
    if (os.environ.get('SUPABASE_STORAGE_ENABLED') or '').strip():
        return _env_flag('SUPABASE_STORAGE_ENABLED')
    if supabase_mode():
        return True
    return _env_flag('SUPABASE_STORAGE_ENABLED')


def _resolve_path(raw_path, default_path):
    val = (raw_path or '').strip()
    if not val:
        return os.path.abspath(default_path)
    val = os.path.expanduser(val)
    if not os.path.isabs(val):
        val = os.path.join(BASE_DIR, val)
    return os.path.abspath(val)


@dataclass(frozen=True)
class AppSettings:
    """Filesystem settings belonging to one Flask application instance."""

    base_dir: str
    instance_dir: str
    stage_drawings_dir: str
    db_path: str
    estimation_store: str
    backup_dir: str
    # Empty means the legacy SQLite URI.  Keeping this on the settings object
    # makes app-factory overrides deterministic and avoids reading a different
    # database URL in a second request or worker.
    database_uri: str = ''


def load_settings(instance_dir=None, db_path=None, database_uri=None):
    """Build settings from current environment values.

    This is intentionally called for every ``create_app`` invocation rather
    than only at module import time.  It makes app-factory tests and command
    line tools with separate databases deterministic.  ``database_uri`` is an
    explicit factory/CLI backend override; an explicit SQLite URI remains a
    deliberate local development choice, not a silent fallback.
    """
    _load_local_env()
    raw_instance = (instance_dir if instance_dir is not None
                    else os.environ.get('HDC_INSTANCE_DIR'))
    resolved_instance = _resolve_path(
        raw_instance,
        os.path.join(BASE_DIR, 'hdc_instance')
    )

    raw_db = (db_path if db_path is not None and str(db_path).strip()
              else os.environ.get('HDC_DB_PATH'))
    if raw_db is None or not str(raw_db).strip():
        raw_db = (
            os.path.join(resolved_instance, 'hdc_erp_integrated.db')
            if os.path.exists(os.path.join(resolved_instance, 'hdc_erp_integrated.db'))
            else os.path.join(resolved_instance, 'hdc_erp.db')
        )
    resolved_db = _resolve_path(raw_db, os.path.join(resolved_instance, 'hdc_erp.db'))

    # An explicit SQLAlchemy URI is the strongest factory/CLI override.  An
    # explicit HDC_DB_PATH/db_path is the equivalent path-based escape hatch.
    # Otherwise SUPABASE_DB_URL selects Postgres.
    explicit_uri = str(database_uri or '').strip()
    explicit_db_path = ((db_path is not None and bool(str(db_path).strip()))
                        or bool((os.environ.get('HDC_DB_PATH') or '').strip()))
    if explicit_uri:
        database_uri = normalize_database_url(explicit_uri)
        if (full_baas_requested() and not _is_postgres_uri(database_uri)
                and not _is_sqlite_uri(database_uri)):
            raise RuntimeError(
                'full_baas mode requires a Postgres database URI; refusing to '
                'use an unsupported backend silently.')
    else:
        supabase_url = '' if explicit_db_path else supabase_database_url()
        if full_baas_requested() and not explicit_db_path and not supabase_url:
            raise RuntimeError(
                'full_baas mode requires SUPABASE_DB_URL (or SUPABASE_DATABASE_URL). '
                'Refusing to silently fall back to SQLite; set a database URL or '
                'choose the local SQLite mode explicitly.')
        if (full_baas_requested() and supabase_url
                and not _is_postgres_uri(supabase_url)):
            raise RuntimeError(
                'full_baas mode requires a Postgres SUPABASE_DB_URL '
                '(postgresql:// or postgres://); refusing to use another backend.')
        database_uri = (normalize_database_url(supabase_url) if supabase_url
                        else f'sqlite:///{resolved_db}')

    return AppSettings(
        base_dir=BASE_DIR,
        instance_dir=resolved_instance,
        stage_drawings_dir=os.path.join(resolved_instance, 'stage_drawings'),
        db_path=resolved_db,
        estimation_store=os.path.join(resolved_instance, 'project_estimations.json'),
        backup_dir=os.path.join(resolved_instance, 'backups'),
        database_uri=database_uri,
    )


# Compatibility values for ``import hdc_erp`` and older scripts.  New app
# instances store their own settings in ``app.extensions`` below.
_DEFAULT_SETTINGS = load_settings()
INSTANCE_DIR = _DEFAULT_SETTINGS.instance_dir
STAGE_DRAWINGS_DIR = _DEFAULT_SETTINGS.stage_drawings_dir
DB_PATH = _DEFAULT_SETTINGS.db_path
DEV_MODE = (
    str(os.environ.get('HDC_DEV_MODE', '')).strip().lower() in ('1', 'true', 'yes')
    or str(os.environ.get('FLASK_ENV', '')).strip().lower() == 'development'
)
_ESTIMATION_STORE = _DEFAULT_SETTINGS.estimation_store
_DB_STORE = _DEFAULT_SETTINGS.db_path
_BACKUP_DIR = _DEFAULT_SETTINGS.backup_dir


def settings_for_app(config_overrides=None):
    """Build filesystem settings while honoring factory configuration overrides.

    ``HDC_DB_PATH``/``HDC_INSTANCE_DIR`` are the preferred explicit path
    overrides.  A local SQLite URI is also recognized because Flask test
    factories commonly pass ``SQLALCHEMY_DATABASE_URI`` directly.
    """
    overrides = config_overrides or {}
    instance_dir = overrides.get('HDC_INSTANCE_DIR')
    db_path = overrides.get('HDC_DB_PATH')
    uri = str(overrides.get('SQLALCHEMY_DATABASE_URI') or '').strip()
    if db_path is None and _is_sqlite_uri(uri):
        prefix = 'sqlite:///'
        if uri.lower().startswith(prefix):
            raw = uri[len(prefix):].split('?', 1)[0]
            if raw and raw != ':memory:':
                db_path = raw
    return load_settings(instance_dir=instance_dir, db_path=db_path,
                         database_uri=uri or None)


def get_runtime_settings():
    """Return settings for the active Flask app, or compatibility defaults."""
    try:
        from flask import current_app
        return current_app.extensions.get('hdc_settings', _DEFAULT_SETTINGS)
    except (ImportError, RuntimeError):
        return _DEFAULT_SETTINGS


def ensure_dirs(settings=None):
    """Create runtime directories for one app's settings."""
    settings = settings or get_runtime_settings()
    os.makedirs(settings.instance_dir, exist_ok=True)
    os.makedirs(settings.stage_drawings_dir, exist_ok=True)
    os.makedirs(os.path.dirname(settings.db_path), exist_ok=True)
    os.makedirs(settings.backup_dir, exist_ok=True)


def get_flask_config(settings=None):
    """Return secure Flask defaults derived from environment settings."""
    settings = settings or get_runtime_settings()
    secret = (os.environ.get('HDC_SECRET_KEY') or '').strip()
    environment = (os.environ.get('HDC_ENV') or 'dev').strip().lower()
    if not secret:
        if environment in ('prod', 'production'):
            raise RuntimeError(
                'HDC_SECRET_KEY must be set when HDC_ENV=prod/production.'
            )
        secret = 'hdc_local_username_password_session_key'
        print('[HDC ERP] WARNING: HDC_SECRET_KEY is not set; using the '
              'built-in dev key. Set HDC_SECRET_KEY in production.')

    secure_cookie = environment in ('prod', 'production')
    database_uri = settings.database_uri or f'sqlite:///{settings.db_path}'
    postgres_selected = _is_postgres_uri(database_uri)
    sqlite_selected = _is_sqlite_uri(database_uri)
    engine_options = {}
    if postgres_selected:
        # Supabase poolers and short-lived network connections benefit from a
        # ping before checkout.  No credentials are placed in Flask templates
        # or exposed through a context processor.
        engine_options['pool_pre_ping'] = True

    # Flags must describe the URI that will actually be used, not merely an
    # inherited SUPABASE_DB_URL.  This matters when HDC_DB_PATH explicitly
    # selects local SQLite while Supabase variables remain in the environment.
    if postgres_selected:
        supabase_enabled = True
        auth_enabled = _env_flag('SUPABASE_AUTH_ENABLED', True)
        storage_enabled = _env_flag('SUPABASE_STORAGE_ENABLED', True)
    elif sqlite_selected:
        supabase_enabled = False
        auth_enabled = _env_flag('SUPABASE_AUTH_ENABLED', False)
        storage_enabled = _env_flag('SUPABASE_STORAGE_ENABLED', False)
    else:
        supabase_enabled = supabase_mode()
        auth_enabled = supabase_auth_enabled()
        storage_enabled = supabase_storage_enabled()
    return {
        'SECRET_KEY': secret,
        'SQLALCHEMY_DATABASE_URI': database_uri,
        'SQLALCHEMY_ENGINE_OPTIONS': engine_options,
        'SQLALCHEMY_TRACK_MODIFICATIONS': False,
        'HDC_SUPABASE_MODE': supabase_enabled,
        'HDC_SUPABASE_AUTH_ENABLED': auth_enabled,
        'HDC_SUPABASE_STORAGE_ENABLED': storage_enabled,
        'SUPABASE_URL': _env_first('SUPABASE_URL', 'SUPABASE_PROJECT_URL'),
        'SUPABASE_DRAWINGS_BUCKET': _env_first(
            'SUPABASE_DRAWINGS_BUCKET', 'SUPABASE_STORAGE_BUCKET_DRAWINGS',
            default='hdc-stage-drawings'),
        'SUPABASE_TOOL_PHOTOS_BUCKET': _env_first(
            'SUPABASE_TOOL_PHOTOS_BUCKET', 'SUPABASE_STORAGE_BUCKET_TOOL_PHOTOS',
            default='hdc-tool-photos'),
        'SUPABASE_BACKUPS_BUCKET': _env_first(
            'SUPABASE_BACKUPS_BUCKET', 'SUPABASE_STORAGE_BUCKET_BACKUPS',
            default='hdc-backups'),
        # Explicit cookie policy; production is expected to run behind HTTPS.
        # Empty keeps the clickjacking default (X-Frame-Options: SAMEORIGIN);
        # set it to a CSP source list (e.g. "'self' https://portal.example") to
        # allow embedding the app in a frame on those origins instead.
        'HDC_FRAME_ANCESTORS': (os.environ.get('HDC_FRAME_ANCESTORS') or '').strip(),
        # Optional dedicated key for the administrator-viewable password copies
        # (hdc.services.password_vault).  Empty derives the key from SECRET_KEY,
        # which means rotating SECRET_KEY also makes the stored copies
        # unreadable; set this to rotate the two independently.
        'HDC_PASSWORD_VAULT_KEY': (os.environ.get('HDC_PASSWORD_VAULT_KEY') or '').strip(),
        'SESSION_COOKIE_HTTPONLY': True,
        'SESSION_COOKIE_SAMESITE': 'Lax',
        'SESSION_COOKIE_SECURE': secure_cookie,
        'REMEMBER_COOKIE_HTTPONLY': True,
        'REMEMBER_COOKIE_SAMESITE': 'Lax',
        'REMEMBER_COOKIE_SECURE': secure_cookie,
        # Lightweight per-worker login throttling.  Put a reverse-proxy or
        # shared limiter in front of multi-worker deployments as well.
        'HDC_LOGIN_MAX_ATTEMPTS': int(os.environ.get('HDC_LOGIN_MAX_ATTEMPTS', '5') or 5),
        'HDC_LOGIN_WINDOW_SECONDS': int(os.environ.get('HDC_LOGIN_WINDOW_SECONDS', '300') or 300),
        'HDC_LOGIN_LOCKOUT_SECONDS': int(os.environ.get('HDC_LOGIN_LOCKOUT_SECONDS', '900') or 900),
        # Day Close policy (audit 5.6 / decision 15.2): closing a financial day
        # with a cash difference larger than this requires an explicit
        # confirmation and a written reason, so a half-million-rupee variance
        # can never be locked silently.  Set to 0 to disable the prompt.
        'HDC_DAY_CLOSE_DIFFERENCE_THRESHOLD': float(
            os.environ.get('HDC_DAY_CLOSE_DIFFERENCE_THRESHOLD', '5000') or 5000),
    }
