"""One consistent list pattern for APIs and pages (Phase 5).

Before this module every endpoint invented its own search/pagination
shapes, so "how many records are there, and which slice am I seeing?"
had a different answer (or none) on every screen. The pattern now is:

* search: :func:`apply_search` — escaped case-insensitive contains
  across the given columns;
* paging: :func:`parse_pagination` reads ``page``/``per_page`` with
  clamps, :func:`paginate_query` (SQL) or :func:`paginate_list`
  (in-memory) returns the slice;
* honesty: :func:`page_meta` always reports
  ``total / page / pages / showing`` ("Showing 1–25 of 1,042"), so a
  record beyond the current slice is never silently missing.

Existing endpoints keep their response shapes; new/adopted ones return
the meta dict alongside their items.
"""

from math import ceil

from sqlalchemy import or_

__all__ = [
    'escape_like',
    'contains',
    'apply_search',
    'parse_pagination',
    'page_meta',
    'paginate_query',
    'paginate_list',
]


def escape_like(query):
    """Escape LIKE wildcards so user text matches literally."""
    return (query or '').replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')


def contains(column, query):
    return column.ilike(f'%{escape_like(query)}%', escape='\\')


def apply_search(query, columns, search):
    """Filter ``query`` to rows matching ``search`` in any column."""
    q = (search or '').strip()
    if not q or not columns:
        return query
    return query.filter(or_(*(contains(c, q) for c in columns)))


def parse_pagination(args, default_per_page=25, max_per_page=100):
    """Read/clamp ``page`` and ``per_page`` from request args (or a dict)."""
    def _int(name, fallback):
        try:
            return int(args.get(name))
        except (TypeError, ValueError):
            return fallback

    page = max(1, _int('page', 1))
    per_page = _int('per_page', default_per_page)
    per_page = max(1, min(int(per_page or default_per_page), int(max_per_page)))
    return page, per_page


def page_meta(total, page, per_page, shown=None):
    """The honesty dict every list should carry."""
    total = int(total or 0)
    per_page = max(1, int(per_page or 1))
    pages = max(1, ceil(total / per_page)) if total else 1
    page = max(1, min(int(page or 1), pages))
    start = (page - 1) * per_page
    if shown is None:
        shown = max(0, min(per_page, total - start))
    to = start + int(shown)
    if total == 0:
        showing_text = 'Showing 0 of 0'
    else:
        showing_text = f'Showing {start + 1:,}–{to:,} of {total:,}'
    return {
        'total': total,
        'page': page,
        'per_page': per_page,
        'pages': pages,
        'showing_from': start + 1 if shown else 0,
        'showing_to': to,
        'showing': int(shown),
        'showing_text': showing_text,
    }


def paginate_query(query, page=1, per_page=25):
    """Slice a SQLAlchemy query; returns (items, meta)."""
    meta = page_meta(query.count(), page, per_page)
    items = (query.limit(meta['per_page'])
             .offset((meta['page'] - 1) * meta['per_page']).all())
    # Recompute "showing" from the actual slice (last page may be short).
    meta = page_meta(meta['total'], meta['page'], meta['per_page'],
                     shown=len(items))
    return items, meta


def paginate_list(items, page=1, per_page=25):
    """Slice an in-memory list; returns (slice, meta)."""
    items = list(items)
    meta = page_meta(len(items), page, per_page)
    start = (meta['page'] - 1) * meta['per_page']
    sliced = items[start:start + meta['per_page']]
    meta = page_meta(len(items), meta['page'], meta['per_page'],
                     shown=len(sliced))
    return sliced, meta
