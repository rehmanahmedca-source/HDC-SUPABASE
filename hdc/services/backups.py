"""PostgreSQL dumps and Supabase Storage backups for HDC ERP.

A backup ZIP contains a custom-format PostgreSQL dump, an optional tabular
XLSX export, operator files from private Storage buckets, and a SHA-256
manifest.  Persistent archives live only in the Supabase backups bucket.
Local files are used only as short-lived scratch space during verification or
restore processing.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import tempfile
import zipfile
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import openpyxl
from sqlalchemy import inspect as sa_inspect, text

from hdc.config import get_runtime_settings
from hdc.extensions import db
from hdc.services import supabase_storage
from hdc.utils.dates import PKT_ZONE, _pkt_now_naive
from hdc.utils.format import _quote_ident, _safe_sheet_name

BACKUP_PG_ARCNAME = 'hdc_erp.dump'
BACKUP_JSON_ARCNAME = 'hdc_data_export.json'
BACKUP_EXPORT_FORMAT = 'hdc-portable-export'
BACKUP_EXPORT_VERSION = 1
BACKUP_XLSX_ARCNAME = 'hdc_data_export.xlsx'
BACKUP_MANIFEST_ARCNAME = 'backup_manifest.json'
BACKUP_FILES_PREFIX = 'files/'
BACKUP_TOOL_PHOTOS_ARC = BACKUP_FILES_PREFIX + 'tool-images'
BACKUP_STAGE_DRAWINGS_ARC = BACKUP_FILES_PREFIX + 'stage_drawings'
BACKUP_MANIFEST_SCHEMA = 2
BACKUP_REQUIRED_TABLES = ('hdc_user', 'hdc_project', 'hdc_account', 'hdc_account_txn')
PREFLIGHT_PREFIX = 'hdc_preflight_'
_PREFLIGHT_REASONS = ('restore', 'wipe', 'deploy', 'maintenance', 'manual')
DEFAULT_KEEP_RECENT = 10
DEFAULT_KEEP_DAILY = 7
DEFAULT_KEEP_WEEKLY = 4
DEFAULT_KEEP_MONTHLY = 6
DEFAULT_MAX_BYTES = 0
DEFAULT_MAX_AGE_HOURS = 26.0
_STAMP_RE = re.compile(r'hdc_(?:backup|preflight)_(\d{8})_(\d{6})_')
_SLUG_RE = re.compile(r'[^a-z0-9]+')


def _settings(settings=None):
    return settings if settings is not None else get_runtime_settings()


def _digest_bytes(data):
    return {'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)}


def _sha256_file(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def _digest(path):
    return {'sha256': _sha256_file(path), 'bytes': os.path.getsize(path)}


def _iter_files(root):
    if not root or not os.path.isdir(root):
        return
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            if os.path.isfile(full):
                yield full, os.path.relpath(full, root).replace(os.sep, '/')


def _backup_filename():
    return f"hdc_backup_{_pkt_now_naive().strftime('%Y%m%d_%H%M%S')}_{uuid4().hex[:12]}.zip"


def _slug(value):
    return (_SLUG_RE.sub('-', str(value or '').strip().lower()).strip('-') or 'manual')[:24]


def _backup_moment(row):
    match = _STAMP_RE.search(row.get('name') or '')
    if match:
        try:
            return datetime.strptime(match.group(1) + match.group(2), '%Y%m%d%H%M%S')
        except ValueError:
            pass
    modified = row.get('modified')
    if isinstance(modified, datetime):
        return modified.replace(tzinfo=None)
    return _pkt_now_naive()


def _bucket_keys(moment):
    iso = moment.isocalendar()
    return moment.strftime('%Y-%m-%d'), f'{iso[0]}-W{iso[1]:02d}', moment.strftime('%Y-%m')


def _storage_datetime(value):
    if not value:
        return _pkt_now_naive()
    try:
        parsed = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(PKT_ZONE).replace(tzinfo=None)
        return parsed
    except (TypeError, ValueError):
        return _pkt_now_naive()


def _require_remote(location):
    if not supabase_storage.is_remote_uri(location):
        raise ValueError('Persistent backups must use a supabase:// Storage URI.')
    return supabase_storage.parse_remote_uri(location)


def backup_location(name, settings=None):
    """Return the private Storage URI for one backup archive."""
    safe_name = os.path.basename(str(name or ''))
    if not safe_name:
        raise ValueError('Backup name is required.')
    return supabase_storage.remote_uri(supabase_storage.bucket('backups'), safe_name)


def backup_exists(location):
    bucket_name, path = _require_remote(location)
    return supabase_storage.object_exists(bucket_name, path)


def backup_remove(location):
    _require_remote(location)
    supabase_storage.delete_remote_uri(location)
    return True


def backup_size(location):
    bucket_name, path = _require_remote(location)
    for item in supabase_storage.list_objects(bucket_name):
        if item['path'] == path:
            return int(item.get('size') or 0)
    raise FileNotFoundError(location)


def materialize_backup(location, destination):
    """Download a Storage archive to scratch space for verification/restore."""
    _require_remote(location)
    data = supabase_storage.download_remote_uri(location)
    Path(destination).write_bytes(data)
    return destination


def _safe_join(root, relpath):
    target = os.path.abspath(os.path.join(root, relpath or ''))
    base = os.path.abspath(root)
    if not (target == base or target.startswith(base + os.sep)):
        return None
    return target


def _safe_extract_zip(zip_path, dest):
    """Extract only the documented dump/export/manifest/Storage-file layout."""
    allowed_members = {
        BACKUP_PG_ARCNAME, BACKUP_JSON_ARCNAME, BACKUP_XLSX_ARCNAME,
        BACKUP_MANIFEST_ARCNAME,
    }
    with zipfile.ZipFile(zip_path, 'r') as zf:
        for member in zf.infolist():
            name = (member.filename or '').replace('\\', '/').rstrip('/')
            if (not name or name.startswith('/') or '..' in name.split('/') or
                    (name not in allowed_members and name != BACKUP_FILES_PREFIX.rstrip('/')
                     and not name.startswith(BACKUP_FILES_PREFIX))): 
                raise ValueError(f'Unsafe or unsupported backup member path: {member.filename}')
            if _safe_join(dest, name) is None:
                raise ValueError(f'Unsafe extraction target: {member.filename}')
        zf.extractall(dest)


def _check_backup_database(path):
    """Validate a PostgreSQL custom-format dump without touching live data."""
    if not os.path.isfile(path):
        return ['Backup database dump is missing.'], 0
    try:
        from hdc.services.postgres_backup import validate_dump
        names = validate_dump(path, BACKUP_REQUIRED_TABLES)
        return [], len(names)
    except Exception as exc:
        return [f'Backup database dump is invalid or unreadable ({exc}).'], 0



def _encode_value(value):
    """Encode one database value for the portable JSON export."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Decimal):
        return {'__type__': 'decimal', 'value': str(value)}
    if isinstance(value, datetime):
        return {'__type__': 'datetime', 'value': value.isoformat()}
    if isinstance(value, date):
        return {'__type__': 'date', 'value': value.isoformat()}
    if isinstance(value, (bytes, bytearray)):
        return {'__type__': 'bytes',
                'value': base64.b64encode(bytes(value)).decode('ascii')}
    if isinstance(value, UUID):
        return {'__type__': 'uuid', 'value': str(value)}
    if isinstance(value, (dict, list)):
        return value
    return {'__type__': 'text', 'value': str(value)}


def _decode_value(value):
    """Inverse of :func:`_encode_value` for portable-export restore."""
    if isinstance(value, dict) and '__type__' in value:
        kind = value.get('__type__')
        raw = value.get('value')
        if kind == 'decimal':
            return Decimal(str(raw))
        if kind == 'datetime':
            return datetime.fromisoformat(str(raw))
        if kind == 'date':
            return date.fromisoformat(str(raw))
        if kind == 'bytes':
            return base64.b64decode(str(raw).encode('ascii'))
        if kind == 'uuid':
            return UUID(str(raw))
        if kind == 'text':
            return str(raw)
    return value


def _create_portable_export(dst_path):
    """Write every public table's rows as portable JSON (no pg_dump needed).

    This is the Vercel-safe full-data export: it streams rows table by table
    through SQLAlchemy, so it works in serverless functions where external
    PostgreSQL client tools are unavailable.  Returns table/row counts.
    """
    inspector = sa_inspect(db.engine)
    table_names = sorted(inspector.get_table_names(schema='public'))
    counts = {'tables': 0, 'rows': 0}
    with db.engine.connect() as connection, open(dst_path, 'w', encoding='utf-8') as handle:
        handle.write(
            '{"format": ' + json.dumps(BACKUP_EXPORT_FORMAT)
            + ', "version": ' + str(BACKUP_EXPORT_VERSION)
            + ', "generated_at_pkt": ' + json.dumps(_pkt_now_naive().strftime('%Y-%m-%d %H:%M:%S'))
            + ', "database": "Supabase Postgres", "tables": {')
        first_table = True
        for table_name in table_names:
            columns = [c['name'] for c in inspector.get_columns(table_name, schema='public')]
            if not columns:
                continue
            if not first_table:
                handle.write(',')
            first_table = False
            handle.write(json.dumps(table_name) + ': {"columns": ' + json.dumps(columns)
                         + ', "rows": [')
            column_sql = ', '.join(_quote_ident(c) for c in columns)
            first_row = True
            for row in connection.execute(
                    text(f'SELECT {column_sql} FROM {_quote_ident(table_name)}')):
                if not first_row:
                    handle.write(',')
                first_row = False
                handle.write(json.dumps(
                    [_encode_value(v) for v in row],
                    ensure_ascii=False, separators=(',', ':')))
                counts['rows'] += 1
            handle.write(']}')
            counts['tables'] += 1
        handle.write('}}')
    return counts


def _load_portable_export(path):
    """Parse and structurally validate a portable JSON export file."""
    with open(path, encoding='utf-8') as handle:
        data = json.load(handle)
    if not isinstance(data, dict) or data.get('format') != BACKUP_EXPORT_FORMAT:
        raise ValueError('File is not an HDC portable data export.')
    if int(data.get('version') or 0) != BACKUP_EXPORT_VERSION:
        raise ValueError('Unsupported portable data export version.')
    tables = data.get('tables')
    if not isinstance(tables, dict) or not tables:
        raise ValueError('Portable data export contains no tables.')
    missing = [t for t in BACKUP_REQUIRED_TABLES if t not in tables]
    if missing:
        raise ValueError(
            'Portable data export is missing required HDC tables: ' + ', '.join(missing))
    return data


def _check_portable_export(path):
    """Validate a portable JSON export without touching live data."""
    if not os.path.isfile(path):
        return ['Portable data export is missing.'], 0
    try:
        data = _load_portable_export(path)
        return [], len(data['tables'])
    except Exception as exc:
        return [f'Portable data export is invalid or unreadable ({exc}).'], 0


def _import_portable_export(path):
    """Replace the exported tables' contents from a portable JSON export.

    Runs in one transaction with foreign keys temporarily dropped (restored
    before commit, so referential integrity is still validated), then resets
    serial sequences past the restored ids.
    """
    data = _load_portable_export(path)
    exported = data['tables']
    inspector = sa_inspect(db.engine)
    db_tables = set(inspector.get_table_names(schema='public'))
    unknown = sorted(set(exported) - db_tables)
    if unknown:
        raise ValueError('Portable data export tables not in this database: '
                         + ', '.join(unknown))
    from hdc.core.postgres import drop_foreign_keys, restore_foreign_keys
    table_names = sorted(exported)
    total_rows = 0
    with db.engine.begin() as connection:
        dropped = drop_foreign_keys(connection, table_names)
        for table_name in table_names:
            connection.execute(text(f'DELETE FROM {_quote_ident(table_name)}'))
        for table_name in table_names:
            columns = list(exported[table_name].get('columns') or [])
            rows = exported[table_name].get('rows') or []
            if not columns:
                continue
            placeholders = ', '.join(f':p{i}' for i in range(len(columns)))
            column_sql = ', '.join(_quote_ident(c) for c in columns)
            insert_sql = text(
                f'INSERT INTO {_quote_ident(table_name)} ({column_sql}) VALUES ({placeholders})')
            bound = [
                {f'p{i}': _decode_value(v) for i, v in enumerate(row)}
                for row in rows
            ]
            if bound:
                connection.execute(insert_sql, bound)
            total_rows += len(bound)
        for table_name in table_names:
            for column in exported[table_name].get('columns') or []:
                sequence = connection.execute(
                    text('SELECT pg_get_serial_sequence(:t, :c)'),
                    {'t': table_name, 'c': column}).scalar()
                if not sequence:
                    continue
                max_id = connection.execute(text(
                    f'SELECT COALESCE(MAX({_quote_ident(column)}), 0) '
                    f'FROM {_quote_ident(table_name)}')).scalar()
                count = connection.execute(text(
                    f'SELECT COUNT(*) FROM {_quote_ident(table_name)}')).scalar()
                connection.execute(
                    text('SELECT setval(:seq, :val, :called)'),
                    {'seq': sequence, 'val': int(max_id or 1), 'called': bool(count)})
        restore_foreign_keys(connection, dropped)
    db.session.remove()
    return {'tables': len(table_names), 'rows': total_rows}


def _create_backup_xlsx_postgres(dst_path, settings=None):
    """Write a tabular XLSX export through SQLAlchemy/PostgreSQL."""
    wb = openpyxl.Workbook()
    if wb.active:
        wb.remove(wb.active)
    meta = wb.create_sheet(title='README')
    meta.append(['Generated At (PKT)', _pkt_now_naive().strftime('%Y-%m-%d %H:%M:%S')])
    meta.append(['Database', 'Supabase Postgres'])
    meta.append(['Note', 'Tabular export only; use the ZIP dump for restore.'])
    inspector = sa_inspect(db.engine)
    table_names = sorted(inspector.get_table_names(schema='public'))
    used_sheet_names = {'README'}
    with db.engine.connect() as connection:
        for table_name in table_names:
            sheet_name = _safe_sheet_name(table_name, fallback='Table')
            base_name, suffix = sheet_name, 2
            while sheet_name in used_sheet_names:
                tail = f'_{suffix}'
                sheet_name = base_name[:max(1, 31 - len(tail))] + tail
                suffix += 1
            used_sheet_names.add(sheet_name)
            sheet = wb.create_sheet(title=sheet_name)
            columns = [c['name'] for c in inspector.get_columns(table_name, schema='public')]
            if not columns:
                sheet.append(['(no columns detected)'])
                continue
            sheet.append(columns)
            sheet.freeze_panes = 'A2'
            column_sql = ', '.join(_quote_ident(c) for c in columns)
            rows = connection.execute(text(f'SELECT {column_sql} FROM {_quote_ident(table_name)}'))
            for row in rows:
                sheet.append([v.hex() if isinstance(v, (bytes, bytearray)) else v for v in row])
    wb.save(dst_path)
    return dst_path


def _create_backup_xlsx(dst_path, settings=None):
    if db.engine.dialect.name != 'postgresql':
        raise RuntimeError('Backup exports require Supabase Postgres.')
    return _create_backup_xlsx_postgres(dst_path, settings=settings)


def _build_backup_zip(local_path, *, settings=None, include_xlsx=True, include_files=True,
                      kind='manual', notes=None):
    """Build a ZIP in scratch space; callers upload it to Storage."""
    st = _settings(settings)
    os.makedirs(st.instance_dir, exist_ok=True)
    dump_path = None
    json_path = None
    xlsx_path = None
    manifest = {
        'schema': BACKUP_MANIFEST_SCHEMA,
        'kind': str(kind or 'manual'),
        'created_at_pkt': _pkt_now_naive().strftime('%Y-%m-%d %H:%M:%S'),
        'generator': 'hdc.services.backups',
        'source_database': 'Supabase Postgres',
        'entries': {},
        'counts': {'files': 0, 'tables': 0, 'rows': 0},
        'notes': [str(n) for n in (notes or [])],
    }
    try:
        if shutil.which('pg_dump'):
            from hdc.services.postgres_backup import create_dump, postgres_table_count
            fd, dump_path = tempfile.mkstemp(prefix='hdc_db_snapshot_', suffix='.dump', dir=st.instance_dir)
            os.close(fd)
            create_dump(dump_path)
            manifest['counts']['tables'] = postgres_table_count()
            manifest['database_format'] = 'pg_dump_custom'
            database_path, database_arcname = dump_path, BACKUP_PG_ARCNAME
        else:
            # Serverless hosts (Vercel) have no pg_dump: fall back to the
            # portable JSON export so Settings backups still produce a
            # complete, downloadable, restorable archive.
            fd, json_path = tempfile.mkstemp(prefix='hdc_portable_export_', suffix='.json', dir=st.instance_dir)
            os.close(fd)
            export_counts = _create_portable_export(json_path)
            manifest['counts']['tables'] = export_counts['tables']
            manifest['counts']['rows'] = export_counts['rows']
            manifest['database_format'] = 'portable_json'
            database_path, database_arcname = json_path, BACKUP_JSON_ARCNAME
        manifest['database_member'] = database_arcname
        if include_xlsx:
            fd, xlsx_path = tempfile.mkstemp(prefix='hdc_data_export_', suffix='.xlsx', dir=st.instance_dir)
            os.close(fd)
            _create_backup_xlsx(xlsx_path)
        with zipfile.ZipFile(local_path, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            archive.write(database_path, arcname=database_arcname)
            manifest['entries'][database_arcname] = _digest(database_path)
            if include_xlsx and xlsx_path:
                archive.write(xlsx_path, arcname=BACKUP_XLSX_ARCNAME)
                manifest['entries'][BACKUP_XLSX_ARCNAME] = _digest(xlsx_path)
            if include_files:
                for bucket_kind, arc_root, prefix in (
                    ('tool_photos', '', 'tool-images'),
                    ('drawings', BACKUP_STAGE_DRAWINGS_ARC + '/', ''),
                ):
                    bucket_name = supabase_storage.bucket(bucket_kind)
                    for item in supabase_storage.list_objects(bucket_name, prefix):
                        object_name = item['path']
                        arcname = (arc_root + object_name) if arc_root else (
                            BACKUP_TOOL_PHOTOS_ARC + '/' + object_name.removeprefix('tool-images/'))
                        data = supabase_storage.download(bucket_name, object_name)
                        archive.writestr(arcname, data)
                        manifest['entries'][arcname] = _digest_bytes(data)
                        manifest['counts']['files'] += 1
            archive.writestr(BACKUP_MANIFEST_ARCNAME,
                             json.dumps(manifest, indent=2, sort_keys=True))
    finally:
        for stale in (dump_path, json_path, xlsx_path):
            try:
                if stale and os.path.exists(stale):
                    os.remove(stale)
            except OSError:
                pass
    return local_path


def _create_backup_zip(dst_path, settings=None, include_xlsx=True,
                       include_files=True, kind='manual', notes=None):
    """Create and upload one backup archive to a supabase:// destination."""
    bucket_name, object_name = _require_remote(dst_path)
    st = _settings(settings)
    os.makedirs(st.instance_dir, exist_ok=True)
    fd, local_path = tempfile.mkstemp(prefix='hdc_remote_backup_', suffix='.zip', dir=st.instance_dir)
    os.close(fd)
    try:
        _build_backup_zip(local_path, settings=st, include_xlsx=include_xlsx,
                          include_files=include_files, kind=kind, notes=notes)
        with open(local_path, 'rb') as handle:
            supabase_storage.upload(bucket_name, object_name, handle.read(),
                                    content_type='application/zip', upsert=True)
    finally:
        if os.path.exists(local_path):
            os.remove(local_path)
    return dst_path


def _create_preflight_backup(reason='manual', settings=None):
    """Take an automatic safety snapshot without blocking the guarded action."""
    slug = _slug(reason)
    if slug not in _PREFLIGHT_REASONS:
        slug = 'manual'
    try:
        name = (f'{PREFLIGHT_PREFIX}{slug}_'
                f"{_pkt_now_naive().strftime('%Y%m%d_%H%M%S')}_{uuid4().hex[:8]}.zip")
        created = _create_backup_zip(
            backup_location(name, settings), settings=settings, include_xlsx=False,
            include_files=True, kind=f'preflight:{slug}',
            notes=[f'automatic safety snapshot before {slug}'])
        return {'ok': True, 'name': name, 'path': created, 'error': None}
    except Exception as exc:
        return {'ok': False, 'name': None, 'path': None, 'error': str(exc)}


def _list_backups(settings=None):
    rows = []
    bucket_name = supabase_storage.bucket('backups')
    for item in supabase_storage.list_objects(bucket_name):
        name = os.path.basename(item['path'])
        if not name.lower().endswith('.zip'):
            continue
        modified = _storage_datetime(item.get('updated_at') or item.get('created_at'))
        row = {
            'name': name,
            'size': int(item.get('size') or 0),
            'modified': modified,
            'path': supabase_storage.remote_uri(bucket_name, item['path']),
            'preflight': name.startswith(PREFLIGHT_PREFIX),
        }
        row['moment'] = _backup_moment(row)
        rows.append(row)
    # The archive name records when the backup was taken.  Storage modification
    # time can change after upload/copy and is not a reliable retention key.
    rows.sort(key=lambda row: row['moment'], reverse=True)
    return rows


def _blank_report(path):
    return {
        'ok': False, 'path': str(path or ''), 'name': os.path.basename(str(path or '')),
        'legacy': False, 'kind': None, 'created_at_pkt': None, 'table_count': 0,
        'file_count': 0, 'entries': {}, 'errors': [], 'warnings': [],
    }


def _verify_extracted_backup(extract_dir, report=None):
    report = report if report is not None else _blank_report(extract_dir)
    dump_file = os.path.join(extract_dir, BACKUP_PG_ARCNAME)
    json_file = os.path.join(extract_dir, BACKUP_JSON_ARCNAME)
    if not os.path.exists(dump_file) and not os.path.exists(json_file):
        report['errors'].append(
            'Archive does not contain hdc_erp.dump or hdc_data_export.json.')
        return report
    manifest_path = os.path.join(extract_dir, BACKUP_MANIFEST_ARCNAME)
    manifest = None
    if os.path.exists(manifest_path):
        try:
            manifest = json.loads(Path(manifest_path).read_text(encoding='utf-8'))
        except Exception as exc:
            report['errors'].append(f'Manifest is unreadable: {exc}')
    else:
        report['legacy'] = True
        report['warnings'].append('Archive has no checksum manifest; dump integrity was still checked.')
    if manifest:
        report['kind'] = manifest.get('kind')
        report['created_at_pkt'] = manifest.get('created_at_pkt')
        report['file_count'] = (manifest.get('counts') or {}).get('files', 0)
        for arcname, meta in sorted((manifest.get('entries') or {}).items()):
            target = _safe_join(extract_dir, arcname)
            if target is None:
                report['errors'].append(f'Manifest entry escapes the archive: {arcname}')
                continue
            if not os.path.isfile(target):
                report['errors'].append(f'Manifest lists a missing member: {arcname}')
                continue
            expected = (meta or {}).get('sha256')
            if expected and expected != _sha256_file(target):
                report['errors'].append(f'Checksum mismatch for {arcname}')
            else:
                report['entries'][arcname] = meta
    if os.path.exists(dump_file):
        errors, table_count = _check_backup_database(dump_file)
    else:
        errors, table_count = _check_portable_export(json_file)
    report['errors'].extend(errors)
    report['table_count'] = table_count
    report['ok'] = not report['errors']
    return report


def _verify_backup_zip(zip_path, settings=None):
    """Verify a local scratch ZIP or a Storage archive before restore."""
    if supabase_storage.is_remote_uri(zip_path):
        with tempfile.TemporaryDirectory(prefix='hdc-remote-verify-') as tmpdir:
            local_path = os.path.join(tmpdir, os.path.basename(str(zip_path)))
            materialize_backup(zip_path, local_path)
            report = _verify_backup_zip(local_path, settings=settings)
            report['path'] = str(zip_path)
            report['name'] = os.path.basename(str(zip_path))
            return report
    report = _blank_report(zip_path)
    if not os.path.isfile(report['path']):
        report['errors'].append('Backup file not found.')
        return report
    with tempfile.TemporaryDirectory(prefix='hdc-verify-') as tmpdir:
        try:
            _safe_extract_zip(report['path'], tmpdir)
        except (zipfile.BadZipFile, ValueError, OSError) as exc:
            report['errors'].append(f'Unreadable or unsafe archive: {exc}')
            return report
        return _verify_extracted_backup(tmpdir, report)


def _backup_health(settings=None, max_age_hours=DEFAULT_MAX_AGE_HOURS, now=None):
    rows = _list_backups(settings)
    reference = now or _pkt_now_naive()
    newest = rows[0] if rows else None
    age_hours = None
    if newest:
        age_hours = round(max(0.0, (reference - newest['moment']).total_seconds()) / 3600.0, 2)
    warnings = []
    if not rows:
        warnings.append('No backups have been taken yet.')
    if age_hours is not None and age_hours > float(max_age_hours or 0):
        warnings.append('The newest backup is older than the configured age limit.')
    stale = (not rows or
             (age_hours is not None and age_hours > float(max_age_hours or 0)))
    return {
        'count': len(rows), 'total_bytes': sum(r['size'] for r in rows),
        'newest': newest['name'] if newest else None,
        'newest_at': newest['moment'] if newest else None,
        'age_hours': age_hours, 'stale': stale,
        'location': supabase_storage.remote_uri(supabase_storage.bucket('backups'), ''),
        'warnings': warnings, 'ok': bool(rows) and not warnings,
    }


def _remove_backup(row):
    try:
        return backup_remove(row['path'])
    except Exception:
        return False


def _prune_saved_backups(keep_latest=10, settings=None, max_bytes=0):
    try:
        keep = max(0, min(200, int(keep_latest or 0)))
    except (TypeError, ValueError):
        keep = 10
    try:
        cap = int(max_bytes or 0)
    except (TypeError, ValueError):
        cap = 0
    rows = _list_backups(settings)
    deleted = errors = kept_bytes = 0
    for position, row in enumerate(rows):
        within_count = position < keep
        over_cap = bool(cap) and kept_bytes >= cap
        if within_count and (not over_cap or position == 0):
            kept_bytes += row['size']
            continue
        if not _remove_backup(row):
            errors += 1
        else:
            deleted += 1
    return {'keep': keep, 'deleted': deleted, 'errors': errors}


def _prune_saved_backups_policy(settings=None, keep_recent=DEFAULT_KEEP_RECENT,
                                keep_daily=DEFAULT_KEEP_DAILY,
                                keep_weekly=DEFAULT_KEEP_WEEKLY,
                                keep_monthly=DEFAULT_KEEP_MONTHLY,
                                max_bytes=DEFAULT_MAX_BYTES):
    """Apply the existing recent/day/week/month retention ladder in Storage."""
    try:
        cap = int(max_bytes or 0)
    except (TypeError, ValueError):
        cap = 0
    rows = _list_backups(settings)
    keep, seen = [], set()

    def admit(row):
        if row['name'] not in seen:
            seen.add(row['name'])
            keep.append(row)

    for row in rows[:max(0, int(keep_recent or 0))]:
        admit(row)
    limits = [int(keep_daily or 0), int(keep_weekly or 0), int(keep_monthly or 0)]
    used, taken = [set(), set(), set()], [0, 0, 0]
    for row in rows:
        keys = _bucket_keys(row['moment'])
        for slot in range(3):
            if taken[slot] >= limits[slot] or keys[slot] in used[slot]:
                continue
            used[slot].add(keys[slot])
            taken[slot] += 1
            admit(row)
    keep.sort(key=lambda r: r['moment'], reverse=True)
    if cap > 0:
        running, bounded = 0, []
        for row in keep:
            if bounded and running + row['size'] > cap:
                continue
            running += row['size']
            bounded.append(row)
        keep = bounded or keep[:1]
    deleted = errors = 0
    keep_names = {r['name'] for r in keep}
    for row in rows:
        if row['name'] not in keep_names:
            if not _remove_backup(row):
                errors += 1
            else:
                deleted += 1
    return {
        'keep_recent': max(0, int(keep_recent or 0)), 'keep_daily': limits[0],
        'keep_weekly': limits[1], 'keep_monthly': limits[2], 'max_bytes': cap,
        'kept': len(keep), 'deleted': deleted, 'errors': errors,
        'bytes_before': sum(r['size'] for r in rows),
        'bytes_after': sum(r['size'] for r in keep),
    }


def _prune_saved_backups_smart(settings=None, max_age_hours=DEFAULT_MAX_AGE_HOURS):
    def env_int(name, default):
        try:
            return int((os.environ.get(name) or '').strip() or default)
        except (TypeError, ValueError):
            return default
    return _prune_saved_backups_policy(
        settings=settings, keep_recent=env_int('HDC_BACKUP_KEEP_RECENT', DEFAULT_KEEP_RECENT),
        keep_daily=env_int('HDC_BACKUP_KEEP_DAILY', DEFAULT_KEEP_DAILY),
        keep_weekly=env_int('HDC_BACKUP_KEEP_WEEKLY', DEFAULT_KEEP_WEEKLY),
        keep_monthly=env_int('HDC_BACKUP_KEEP_MONTHLY', DEFAULT_KEEP_MONTHLY),
        max_bytes=env_int('HDC_BACKUP_MAX_BYTES', DEFAULT_MAX_BYTES))


def _restore_backup_files(extract_dir, settings=None, app=None):
    """Merge archived operator files back into their private Storage buckets."""
    report = {'copied': 0, 'dirs': [], 'errors': []}
    for arc_root, bucket_kind, prefix in (
        (BACKUP_TOOL_PHOTOS_ARC, 'tool_photos', 'tool-images'),
        (BACKUP_STAGE_DRAWINGS_ARC, 'drawings', ''),
    ):
        source = os.path.join(extract_dir, *arc_root.split('/'))
        if not os.path.isdir(source):
            continue
        bucket_name = supabase_storage.bucket(bucket_kind)
        for full, rel in _iter_files(source):
            try:
                object_name = f'{prefix}/{rel}' if prefix else rel
                content_type = 'application/pdf' if rel.lower().endswith('.pdf') else 'application/octet-stream'
                with open(full, 'rb') as handle:
                    supabase_storage.upload(bucket_name, object_name, handle.read(),
                                            content_type=content_type, upsert=True)
                report['copied'] += 1
            except Exception as exc:
                report['errors'].append(f'Cannot restore {rel}: {exc}')
        report['dirs'].append(supabase_storage.remote_uri(bucket_name, prefix))
    return report


def _cleanup_backup_temp_artifacts(settings=None):
    """Remove only short-lived files from the scratch directory."""
    st = _settings(settings)
    removed_files = removed_dirs = 0
    try:
        for name in os.listdir(st.instance_dir):
            path = os.path.join(st.instance_dir, name)
            if os.path.isfile(path) and (
                (name.startswith('hdc_db_snapshot_') and name.endswith('.dump')) or
                (name.startswith('hdc_remote_backup_') and name.endswith('.zip')) or
                (name.startswith('hdc_portable_export_') and name.endswith('.json')) or
                (name.startswith('hdc_data_export_') and name.endswith('.xlsx'))):
                try:
                    os.remove(path)
                    removed_files += 1
                except OSError:
                    pass
            elif os.path.isdir(path) and name.startswith('hdc-verify-'):
                shutil.rmtree(path, ignore_errors=True)
                removed_dirs += 1
    except OSError:
        pass
    return {'files': removed_files, 'dirs': removed_dirs}
