"""Phase 8 care checks — the quarterly Data-Health-style routine, in code.

One job: prove, read-only, that the startup data-repair heal is no
longer needed, and surface the standing hypercare signals
(negative stock scopes, duplicate idempotency keys, over-delivered
POs) on a regular cadence instead of at incident time.

``stale_usage_costs`` mirrors ``sync_usage_costs_for_purchase``'s
exact predicate (live usage, live PO, ``|rate*qty - cost| > 1e-9``)
without writing anything — when it returns zero rows twice in a row
at two consecutive care checks, ``HDC_SKIP_STARTUP_REPAIRS=1`` is
safe to set permanently (see FRESH_START_PHASE8_DECOMMISSION.md).
"""

from hdc.extensions import db
from hdc.models.materials import PurchaseV2, UsageLogV2


def _minor(value):
    return int(round(float(value or 0.0) * 100))


def stale_usage_costs(limit=20):
    """(total_count, sample_rows) of usages a repair pass would re-price."""
    query = (db.session.query(UsageLogV2, PurchaseV2)
             .join(PurchaseV2, PurchaseV2.id == UsageLogV2.purchase_id)
             .filter(UsageLogV2.purchase_id.isnot(None),
                     UsageLogV2.is_void == False,  # noqa: E712
                     PurchaseV2.is_void == False)  # noqa: E712
             .order_by(UsageLogV2.id.asc()))
    rows = []
    total = 0
    for usage, po in query.all():
        expected = float(po.unit_price or 0.0) * float(usage.quantity or 0.0)
        stored = float(usage.cost or 0.0)
        if abs(expected - stored) > 1e-9:
            total += 1
            if len(rows) < limit:
                rows.append({
                    'usage_id': usage.id,
                    'po_id': po.id,
                    'quantity': float(usage.quantity or 0.0),
                    'stored_minor': _minor(stored),
                    'expected_minor': _minor(expected),
                })
    return total, rows


def care_summary():
    """Hypercare verdicts: (label, value, status) — 'ok' or 'attention'."""
    from hdc.services.cutover import build_cutover_report

    report = build_cutover_report()
    groups = {g['label']: dict(g['rows']) for g in report['groups']}
    stale_total, stale_rows = stale_usage_costs()

    def _status(value):
        return 'ok' if not value else 'attention'

    stock = groups.get('Stock (live rows)', {})
    integrity = groups.get('Integrity checks', {})
    checks = [
        ('Stale usage costs (startup heal would re-price)',
         stale_total, _status(stale_total)),
        ('Negative-stock POs (used > delivered)',
         stock.get('Negative-stock POs (used > delivered)', 0),
         _status(stock.get('Negative-stock POs (used > delivered)', 0))),
        ('Over-delivered POs',
         stock.get('Over-delivered POs', 0),
         _status(stock.get('Over-delivered POs', 0))),
        ('Duplicate idempotency keys (live)',
         integrity.get('Duplicate idempotency keys (live)', 0),
         _status(integrity.get('Duplicate idempotency keys (live)', 0))),
    ]
    return {
        'checks': checks,
        'stale_sample': stale_rows,
        'heal_retirement_ready': stale_total == 0,
    }
