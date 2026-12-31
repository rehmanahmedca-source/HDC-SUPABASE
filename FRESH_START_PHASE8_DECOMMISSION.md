# Fresh Start Phase 8 — Decommission & care

PRD Phase 8: *archive old codebase/data export, delete startup heals
with the old app, hypercare list, quarterly Data-Health-style review
becomes routine.* This runbook sequences what's left, separating
what code now guarantees from the owner-operated steps only you can
sign off. Nothing here runs automatically — every step is a
deliberate operator action.

## Startup work inventory (what actually runs at boot today)

| Startup work | Class | Phase 8 fate |
|---|---|---|
| Additive schema heal (`ensure_additive_schema_once` — columns/indexes/RLS, idempotent DDL) | Infrastructure | **Keep permanently.** New columns arrive via code; migrations 0001–0003 cover only fresh-start tables. Not data rewriting. |
| First-boot bootstrap (`_bootstrap_hdc`, break-glass admin, material/cashflow/party seeds) | Infrastructure | **Keep.** The money engine depends on cashflow category seeds; the admin guarantee prevents lockout. Runs only on fresh DB / missing admin. |
| QR-portal additive columns on the lightweight path | Infrastructure | **Keep** (harmless, idempotent). |
| **Usage-cost repair + legacy purchase scope backfill** (`_repair_stale_usage_costs_once`) | **Legacy data rewriting at startup** | **Retire via switch** (below). The only heal that *rewrites business data* at boot — exactly what the fresh-start rules ban. |

## Retiring the startup data-repair heal

New code keeps usage costs in sync at edit time, and the Phase 3
chain writes correct costs at booking — so the heal only serves
rows booked before that sync existed. Retirement is gated, never
deleted blind:

1. Run the care check:
   ```
   python scripts/care_check.py
   ```
2. When **"Stale usage costs" reads 0 at two consecutive quarterly
   checks**, set permanently:
   ```
   HDC_SKIP_STARTUP_REPAIRS=1
   ```
   Startup then logs `Startup purchase repair skipped` once per
   process and rewrites nothing. Unsetting restores today's
   behaviour instantly (the repair is idempotent).
3. The other two heals in that function (scope backfill) retire
   with the same switch — `care_check` covers the cost half; scope
   backfill is a no-op once every legacy PO carries
   `project_id`/`stage_id` (verify in the Stock chain: legacy unbound
   POs show with a scope warning instead of failing).

- [ ] Care check: stale usage costs = 0 (quarter 1: date ______ )
- [ ] Care check: stale usage costs = 0 (quarter 2: date ______ )
- [ ] `HDC_SKIP_STARTUP_REPAIRS=1` set in production
- [ ] Boot log shows the skip line; spot-check a usage page total

## Hypercare list (first 90 days after the read-only flip)

| # | Watch | Cadence | Tool |
|---|-------|---------|------|
| 1 | Negative-stock scopes (used > delivered) | Weekly → monthly | `scripts/care_check.py` (attention verdict) |
| 2 | Duplicate idempotency keys | Monthly | care check |
| 3 | Over-delivered POs | Monthly | care check |
| 4 | Supplier payable vs legacy page (during parallel run only) | Weekly | `/v2/reports` reconciliation |
| 5 | New-app-only flows (chain override audit trail) | Monthly | PO chain story |
| 6 | Backup restore drill | Quarterly | `scripts/restore_drill.py` (Phase 0) |

Action rule (unchanged): Data-Health pattern — preview first,
approve per group, Void/Restore only, never silent edits.

## Archive checklist (when the rollback window closes)

- [ ] `HDC_LEGACY_READONLY=1` has survived one full month-end close
- [ ] Final full backup taken **and** restore-drill verified against
      it (`scripts/hdc_backup.py` → `scripts/restore_drill.py`)
- [ ] Final cutover reconciliation exported
      (`scripts/cutover_reconciliation.py --output archive-before.md`)
- [ ] Codebase tagged (`git tag legacy-archive-<date>`) — the legacy
      app remains runnable from the tag if ever needed
- [ ] Legacy deployment decommissioned or left read-only serving
      history; `HDC_LEGACY_READONLY` stays set either way
- [ ] Parity leftovers from `FRESH_START_PHASE6_PARITY.md` formally
      scheduled or retired (stage report, profitability/salary/
      materials exports, labour card)

## Quarterly care routine (the permanent loop)

1. `python scripts/care_check.py` — all four verdicts `ok`?
2. `python scripts/cutover_reconciliation.py` — integrity group
   clean? Any new duplicate keys / missing-supplier POs?
3. `scripts/restore_drill.py` — restore still proven?
4. Any `attention` verdict → Data Health page (`/hdc/data-health`
   while legacy lives; `/v2/reports` + void/restore APIs after)
   preview → owner approval → repair. Never at startup.

## Explicitly NOT done in code (owner decisions)

- Deleting the heal *code*: the switch makes it dead weight only
  when you set it; deleting outright is a Phase 8-follow-up PR once
  the switch has proven out for a quarter.
- Deleting legacy tables/code: archive-then-delete is a separate,
  deliberate project after the tag + backup above exist.
- Tool rental / estimation satellites: still legacy (PRD §13 Q5
  decision pending) — unaffected by everything above.
