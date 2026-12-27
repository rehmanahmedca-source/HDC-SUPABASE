"""Stage drawing persistence in private Supabase Storage buckets."""

from __future__ import annotations

from hdc.services import supabase_storage


def save_drawing(upload, stored_name):
    """Save one validated PDF under its random stored object name."""
    return supabase_storage.upload(
        supabase_storage.bucket('drawings'), stored_name, upload.read(),
        content_type='application/pdf', upsert=False,
    )


def drawing_signed_url(stored_name):
    """Return a short-lived signed URL for a private drawing."""
    return supabase_storage.signed_url(
        supabase_storage.bucket('drawings'), stored_name,
    )


def remove_drawing(stored_name):
    """Remove a drawing object after its database row has been committed."""
    if not stored_name:
        return None
    return supabase_storage.delete(supabase_storage.bucket('drawings'), stored_name)
