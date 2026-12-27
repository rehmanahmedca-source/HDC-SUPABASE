"""Shared isolated app factory for repository QA commands.

These commands must never create a local database.  The fixture uses a
disposable PostgreSQL server (or HDC_TEST_DATABASE_URL) and Supabase Auth and
Storage doubles, so the QA commands exercise the same application factory as
the regression suite without contacting a real provider.
"""

from __future__ import annotations

import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def create_app(config_overrides=None, *, reset=True):
    from tests.qa_support import create_test_app
    return create_test_app(config_overrides, reset=reset)


__all__ = ['create_app']
