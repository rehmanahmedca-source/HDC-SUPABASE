"""Tool and serial-piece photos stored in private Supabase Storage.

A tool type owns one WebP image and each serial piece can own another.  Uploads
are validated, rotated, resized, and re-encoded before being uploaded.  The
browser receives short-lived signed URLs; image bytes are never written to the
application's static directory.
"""

from __future__ import annotations

import io
import os

from flask import current_app, g, has_app_context, has_request_context
from PIL import Image, ImageOps, UnidentifiedImageError

from hdc.extensions import db
from hdc.services import supabase_storage
from hdc.services.supabase_client import SupabaseAPIError
from hdc.utils.dates import _pkt_now_naive

TOOL_PHOTO_DIRNAME = 'tool-images'
MAX_TOOL_PHOTO_BYTES = 12 * 1024 * 1024
MAX_TOOL_PHOTO_PX = 640
MAX_TOOL_PHOTO_PIXELS = 25_000_000
TOOL_PHOTO_QUALITY = 55
SERIAL_PHOTO_PREFIX = 'serial-'


def _remote_photo_uri(target):
    relative = (getattr(target, 'image_path', None) or '').strip().replace('\\', '/')
    if not relative:
        return None
    relative = relative.lstrip('/')
    if relative.startswith(TOOL_PHOTO_DIRNAME + '/'):
        relative = relative[len(TOOL_PHOTO_DIRNAME) + 1:]
    return supabase_storage.remote_uri(
        supabase_storage.bucket('tool_photos'),
        f'{TOOL_PHOTO_DIRNAME}/{os.path.basename(relative)}',
    )


def _remote_names_from_storage():
    objects = supabase_storage.list_objects(
        supabase_storage.bucket('tool_photos'), TOOL_PHOTO_DIRNAME)
    return {os.path.basename(item['path']) for item in objects}


def _invalidate_remote_photo_cache():
    if has_request_context():
        g.pop('_hdc_remote_tool_photo_names', None)


def is_serial_photo_target(target) -> bool:
    try:
        from hdc.models.tool_rental import ToolSerial
    except Exception:  # pragma: no cover - defensive import boundary
        return hasattr(target, 'serial_number')
    return isinstance(target, ToolSerial)


def photo_kind(target) -> str:
    return 'serial' if is_serial_photo_target(target) else 'tool'


def tool_photo_filename(tool_id) -> str:
    return f'{int(tool_id)}.webp'


def serial_photo_filename(serial_id) -> str:
    return f'{SERIAL_PHOTO_PREFIX}{int(serial_id)}.webp'


def photo_filename_for(target) -> str:
    if photo_kind(target) == 'serial':
        return serial_photo_filename(target.id)
    return tool_photo_filename(target.id)


def photo_target_label(target) -> str:
    if photo_kind(target) == 'serial':
        marking = (getattr(target, 'serial_number', '') or '').strip() or 'Serial'
        tool = getattr(target, 'tool', None)
        name = (getattr(tool, 'name', '') or '').strip() if tool is not None else ''
        return f'{marking} — {name}' if name else marking
    return (getattr(target, 'name', '') or '').strip() or 'Tool'


def tool_photo_path(target, app=None) -> str | None:
    """Return the target's Supabase object URI, or None when unset."""
    return _remote_photo_uri(target)


def stored_photo_names(app=None) -> set:
    """Return cached object names for the current request, if available."""
    if has_request_context():
        if '_hdc_remote_tool_photo_names' not in g:
            g._hdc_remote_tool_photo_names = _remote_names_from_storage()
        return set(g._hdc_remote_tool_photo_names)
    return _remote_names_from_storage()


def tool_has_photo(target) -> bool:
    relative = (getattr(target, 'image_path', None) or '').strip()
    if not relative:
        return False
    return os.path.basename(relative.replace('\\', '/')) in stored_photo_names()


def target_photo_on_disk(target, names=None) -> bool:
    """Compatibility name for the remote object-existence check."""
    relative = (getattr(target, 'image_path', None) or '').strip()
    if not relative:
        return False
    if names is None:
        return tool_has_photo(target)
    return os.path.basename(relative.replace('\\', '/')) in names


def photo_progress(targets, app=None, names=None):
    targets = list(targets or [])
    if names is None:
        names = stored_photo_names(app)
    done = sum(1 for target in targets if target_photo_on_disk(target, names))
    return done, len(targets)


def tool_photo_stamp(tool, info=None) -> int:
    """Return a cache-buster derived from the database row timestamps."""
    for value in (getattr(tool, 'updated_at', None), getattr(tool, 'created_at', None)):
        try:
            if value:
                return max(1, int(value.timestamp() * 1000000))
        except (AttributeError, ValueError, OSError, OverflowError):
            continue
    return 1


def tool_photo_url(tool) -> str | None:
    """Return a signed URL for an existing photo, or None when unavailable."""
    if not tool_has_photo(tool):
        return None
    relative = (tool.image_path or '').strip().replace('\\', '/').lstrip('/')
    if relative.startswith(TOOL_PHOTO_DIRNAME + '/'):
        relative = relative[len(TOOL_PHOTO_DIRNAME) + 1:]
    stored_name = os.path.basename(relative)
    try:
        signed = supabase_storage.signed_url(
            supabase_storage.bucket('tool_photos'),
            f'{TOOL_PHOTO_DIRNAME}/{stored_name}')
    except SupabaseAPIError:
        return None
    separator = '&' if '?' in signed else '?'
    return f'{signed}{separator}v={tool_photo_stamp(tool)}'


def save_photo(target, upload, app=None, commit=False):
    """Validate and upload one photo, then update the target's object path."""
    filename = (getattr(upload, 'filename', '') or '').strip()
    if not filename:
        return False, 'Choose a photo file first.'
    stream = getattr(upload, 'stream', None)
    if stream is None:
        return False, 'Please upload a valid image file.'
    try:
        try:
            stream.seek(0)
        except (AttributeError, OSError, ValueError):
            pass
        payload = stream.read(MAX_TOOL_PHOTO_BYTES + 1)
        if len(payload) > MAX_TOOL_PHOTO_BYTES:
            return False, (f'That photo exceeds the '
                           f'{MAX_TOOL_PHOTO_BYTES // (1024 * 1024)} MB limit.')
        Image.MAX_IMAGE_PIXELS = MAX_TOOL_PHOTO_PIXELS
        with Image.open(io.BytesIO(payload)) as source:
            image = ImageOps.exif_transpose(source)
            image.thumbnail((MAX_TOOL_PHOTO_PX, MAX_TOOL_PHOTO_PX), Image.Resampling.LANCZOS)
            if image.mode not in ('RGB', 'RGBA'):
                image = image.convert('RGB')
            stored_name = photo_filename_for(target)
            buffer = io.BytesIO()
            image.save(buffer, format='WEBP', quality=TOOL_PHOTO_QUALITY, method=6)
            supabase_storage.upload(
                supabase_storage.bucket('tool_photos'),
                f'{TOOL_PHOTO_DIRNAME}/{stored_name}', buffer.getvalue(),
                content_type='image/webp', upsert=True,
            )
    except UnidentifiedImageError:
        return False, 'That file is not a readable image — use a JPG or PNG photo.'
    except (OSError, ValueError, SupabaseAPIError) as exc:
        message = str(exc).strip()
        return False, message or 'The photo could not be saved.'

    previous = tool_photo_path(target, app)
    target.image_path = f'{TOOL_PHOTO_DIRNAME}/{stored_name}'
    target.updated_at = _pkt_now_naive()
    if commit:
        db.session.commit()
    new_location = tool_photo_path(target, app)
    if previous and previous != new_location:
        discard_tool_photo(previous)
    _invalidate_remote_photo_cache()
    return True, f'Photo saved for {photo_target_label(target)}.'


def remove_photo(target, app=None, commit=False):
    """Delete a target's Storage object and clear its object path."""
    if not (getattr(target, 'image_path', None) or '').strip():
        return False, f'{photo_target_label(target)} has no photo to remove.'
    previous = tool_photo_path(target, app)
    target.image_path = None
    target.updated_at = _pkt_now_naive()
    if commit:
        db.session.commit()
    discard_tool_photo(previous)
    _invalidate_remote_photo_cache()
    return True, f'Photo removed from {photo_target_label(target)}.'


def save_tool_photo(tool, upload, app=None, commit=False):
    return save_photo(tool, upload, app=app, commit=commit)


def remove_tool_photo(tool, app=None, commit=False):
    return remove_photo(tool, app=app, commit=commit)


def discard_tool_photo(path):
    """Delete a rolled-back photo object; never touch a local filesystem path."""
    if not path or not supabase_storage.is_remote_uri(path):
        return
    try:
        supabase_storage.delete_remote_uri(path)
    except Exception as exc:
        if has_app_context():
            current_app.logger.warning('Could not remove Supabase tool photo: %s', exc)
    _invalidate_remote_photo_cache()
