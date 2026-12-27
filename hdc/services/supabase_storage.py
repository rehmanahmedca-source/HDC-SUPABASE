"""Supabase Storage adapter for drawings, tool photos, and backup archives.

All buckets are private.  The server uses the service-role key for writes and
for short-lived signed read URLs; the browser receives only a signed URL, never
the service-role key.  With no Supabase configuration these helpers are not
called and the existing local filesystem implementation remains in use.
"""

from __future__ import annotations

import os
from typing import Iterable
from urllib.parse import unquote, urlsplit

from flask import current_app, has_app_context

from hdc.config import supabase_storage_enabled
from hdc.services.supabase_client import SupabaseAPIError, client

REMOTE_SCHEME = 'supabase://'
DEFAULT_BUCKETS = {
    'drawings': 'hdc-stage-drawings',
    'tool_photos': 'hdc-tool-photos',
    'backups': 'hdc-backups',
}
_CONFIG_KEYS = {
    'drawings': 'SUPABASE_DRAWINGS_BUCKET',
    'tool_photos': 'SUPABASE_TOOL_PHOTOS_BUCKET',
    'backups': 'SUPABASE_BACKUPS_BUCKET',
}
_ENV_KEYS = {
    'drawings': ('SUPABASE_DRAWINGS_BUCKET', 'SUPABASE_STORAGE_BUCKET_DRAWINGS'),
    'tool_photos': ('SUPABASE_TOOL_PHOTOS_BUCKET', 'SUPABASE_STORAGE_BUCKET_TOOL_PHOTOS'),
    'backups': ('SUPABASE_BACKUPS_BUCKET', 'SUPABASE_STORAGE_BUCKET_BACKUPS'),
}


def storage_enabled():
    # Factory-created apps can explicitly select SQLite while the process
    # environment contains Supabase variables.  Honor the app's aligned flag
    # first, just as the Auth adapter does.
    if has_app_context():
        return bool(current_app.config.get(
            'HDC_SUPABASE_STORAGE_ENABLED', supabase_storage_enabled()))
    return bool(supabase_storage_enabled())


def bucket(kind):
    """Resolve a bucket name from app config, environment, or safe default."""
    if has_app_context():
        configured = current_app.config.get(_CONFIG_KEYS[kind])
        if configured:
            return str(configured).strip()
    # The migration and backup CLIs run without a Flask application context.
    # Honor the same overrides there instead of silently using default buckets.
    for key in _ENV_KEYS[kind]:
        configured = (os.environ.get(key) or '').strip()
        if configured:
            return configured
    return DEFAULT_BUCKETS[kind]


def remote_uri(bucket_name, path):
    return f'{REMOTE_SCHEME}{bucket_name}/{str(path).lstrip("/")}'


def is_remote_uri(value):
    return str(value or '').startswith(REMOTE_SCHEME)


def parse_remote_uri(value):
    parsed = urlsplit(str(value or ''))
    if parsed.scheme != 'supabase' or not parsed.netloc:
        raise ValueError(f'Not a Supabase Storage URI: {value}')
    return parsed.netloc, unquote(parsed.path.lstrip('/'))


def _api():
    return client()


def ensure_bucket(bucket_name):
    """Create a private bucket if it does not already exist."""
    api = _api()
    quoted = api.object_path(bucket_name)
    try:
        api.request('GET', f'/storage/v1/bucket/{quoted}', service=True)
        return
    except SupabaseAPIError as exc:
        if exc.status not in (404, 400):
            raise
    try:
        api.request('POST', '/storage/v1/bucket', service=True, json_body={
            'id': bucket_name,
            'name': bucket_name,
            'public': False,
        })
    except SupabaseAPIError as exc:
        # Another worker may have created it between GET and POST.
        message = str(exc).lower()
        if exc.status != 409 and 'already exists' not in message:
            raise


def upload(bucket_name, path, data, content_type='application/octet-stream',
           upsert=True):
    """Upload bytes (or a binary file-like object) to a private bucket."""
    if hasattr(data, 'read'):
        data = data.read()
    if not isinstance(data, (bytes, bytearray)):
        data = bytes(data)
    ensure_bucket(bucket_name)
    api = _api()
    return api.request(
        'POST',
        f'/storage/v1/object/{api.object_path(bucket_name)}/{api.object_path(path)}',
        service=True,
        data=bytes(data),
        headers={'Content-Type': content_type, 'x-upsert': 'true' if upsert else 'false'},
    )


def download(bucket_name, path):
    """Return the object's bytes."""
    api = _api()
    payload, _content_type, _status = api.request(
        'GET',
        f'/storage/v1/object/{api.object_path(bucket_name)}/{api.object_path(path)}',
        service=True,
        raw=True,
    )
    return payload


def signed_url(bucket_name, path, expires_in=None):
    """Return a short-lived URL for a private object."""
    if expires_in is None:
        expires_in = int(os.environ.get('SUPABASE_SIGNED_URL_EXPIRES', '3600') or 3600)
    api = _api()
    result = api.request(
        'POST',
        f'/storage/v1/object/sign/{api.object_path(bucket_name)}/{api.object_path(path)}',
        service=True,
        json_body={'expires_in': max(60, int(expires_in))},
    )
    if not isinstance(result, dict):
        raise SupabaseAPIError('Supabase Storage did not return a signed URL.')
    signed = result.get('signedURL') or result.get('signedUrl') or result.get('url')
    if not signed:
        raise SupabaseAPIError('Supabase Storage did not return a signed URL.')
    return api.signed_url(signed)


def delete(bucket_name, path):
    api = _api()
    return api.request(
        'DELETE',
        f'/storage/v1/object/{api.object_path(bucket_name)}',
        service=True,
        json_body={'prefixes': [str(path).lstrip('/')]},
    )


def list_objects(bucket_name, prefix=''):
    """Recursively list files below ``prefix``.

    Supabase's list endpoint is paginated and represents folders separately
    from files.  The returned dictionaries always include a normalized ``path``
    relative to the bucket, plus size/timestamp metadata when available.
    """
    ensure_bucket(bucket_name)
    api = _api()
    found = []

    def walk(folder, depth=0):
        if depth > 30:
            raise SupabaseAPIError('Storage folder nesting is unexpectedly deep.')
        offset = 0
        while True:
            result = api.request(
                'POST',
                f'/storage/v1/object/list/{api.object_path(bucket_name)}',
                service=True,
                json_body={
                    'prefix': str(folder or '').strip('/'),
                    'limit': 1000,
                    'offset': offset,
                    'sort_by': {'column': 'name', 'order': 'asc'},
                },
            )
            if not isinstance(result, list):
                raise SupabaseAPIError('Unexpected response from Supabase Storage list.')
            if not result:
                break
            for item in result:
                if not isinstance(item, dict):
                    continue
                name = str(item.get('name') or '')
                if not name:
                    continue
                child = (str(folder or '').strip('/') + '/' + name).strip('/')
                # Folders have no object id and an empty metadata object in
                # current Supabase versions.  Some versions omit id entirely.
                is_folder = item.get('id') is None and not item.get('metadata')
                if is_folder:
                    walk(child, depth + 1)
                    continue
                found.append({
                    'bucket': bucket_name,
                    'path': child,
                    'name': name,
                    'size': int(item.get('metadata', {}).get('size', 0) or 0),
                    'updated_at': item.get('updated_at'),
                    'created_at': item.get('created_at'),
                    'raw': item,
                })
            if len(result) < 1000:
                break
            offset += len(result)

    walk(prefix)
    return found


def object_exists(bucket_name, path):
    """Check one object without downloading its contents."""
    path = str(path or '').strip('/')
    parent, _, name = path.rpartition('/')
    try:
        return any(item['path'] == path for item in list_objects(bucket_name, parent))
    except SupabaseAPIError as exc:
        if exc.status == 404:
            return False
        raise


def delete_remote_uri(value):
    bucket_name, path = parse_remote_uri(value)
    return delete(bucket_name, path)


def download_remote_uri(value):
    bucket_name, path = parse_remote_uri(value)
    return download(bucket_name, path)


def signed_url_for_uri(value, expires_in=None):
    bucket_name, path = parse_remote_uri(value)
    return signed_url(bucket_name, path, expires_in=expires_in)


def iter_remote_files(bucket_name, prefix=''):
    """Convenience iterator used by backup creation."""
    return iter(list_objects(bucket_name, prefix))
