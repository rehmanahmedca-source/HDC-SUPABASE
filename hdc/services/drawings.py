"""Stage drawing persistence for local disk or Supabase Storage."""

from __future__ import annotations

import os

from hdc.config import get_runtime_settings
from hdc.services import supabase_storage


def save_drawing(upload, stored_name):
    """Save one validated PDF under its random stored name."""
    if supabase_storage.storage_enabled():
        data = upload.read()
        return supabase_storage.upload(
            supabase_storage.bucket('drawings'), stored_name, data,
            content_type='application/pdf', upsert=False,
        )
    path = os.path.join(get_runtime_settings().stage_drawings_dir, stored_name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    upload.save(path)
    return path


def drawing_path(stored_name):
    return os.path.join(get_runtime_settings().stage_drawings_dir, stored_name or '')


def drawing_signed_url(stored_name):
    if not supabase_storage.storage_enabled():
        return None
    return supabase_storage.signed_url(
        supabase_storage.bucket('drawings'), stored_name,
    )


def remove_drawing(stored_name):
    """Remove a drawing after its database row has been committed."""
    if not stored_name:
        return
    if supabase_storage.storage_enabled():
        return supabase_storage.delete(supabase_storage.bucket('drawings'), stored_name)
    path = drawing_path(stored_name)
    if os.path.exists(path):
        os.remove(path)
