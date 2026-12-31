# Fresh Start Phase 6 — Reports parity checklist

Phase 6 shipped the reporting core on `/api/v1` (reconciliation,
supplier + project statements, CSV/XLSX exports) and the `/v2/reports`
page. This checklist records, item by item, where every legacy report
stands. **Status key:** ✅ covered on the new API · 🟡 partially
covered (core numbers match; presentation differs) · ⏸️ legacy-only
for now (strangler — old page untouched and still the source until
Phase 7 cutover moves it, group by group, with owner approval).

Evidence = the automated test that pins the new number to the same
source tables the legacy page reads.

| # | Legacy report (old home) | New home | Status | Evidence |
|---|--------------------------|----------|--------|----------|
| 1 | Purchased / Delivered / Used totals (dashboard, project pages, purchase pages) | `GET /api/v1/reports/reconciliation` totals + per-PO lines | ✅ | `test_api_v1_reports.test_reconciliation_gaps_and_totals` |
| 2 | "Why is there a gap?" (operator month-end question; previously answered by hand across 4 pages) | Reconciliation `gaps` codes per PO: `awaiting_delivery`, `unused_stock`, `over_delivered`, `negative_stock`, `settled` | ✅ (new capability) | same test; `gap_counts` |
| 3 | Supplier payable / advance position (money center pending, supplier pages) | Reconciliation `suppliers[]`: purchased vs billed vs paid → `payable_minor` / `advance_minor` | ✅ | `test_reconciliation_supplier_summary` |
| 4 | Supplier ledger statement (supplier page / accounts) | `GET /api/v1/reports/statements/supplier/<id>` with running balance; voided rows excluded | ✅ | `test_supplier_statement_running_balance` |
| 5 | Supplier × Project statement (`/hdc/purchase-v2/supplier-project-statement`) | Per-PO reconciliation lines filterable by `?project_id=&supplier_id=` (stock side). Money-side per-project slicing of ledger payments is **not** in the ledger (payments carry no project) — legacy view's payment attribution is by PO linkage only | 🟡 | reconciliation filters; legacy page remains for the payment-attribution view until Phase 7 |
| 6 | Project report — money side (receipts, expenses, subcontract) (`/hdc/reports?section=project`) | `GET /api/v1/reports/statements/project/<id>`; totals taken from `project_story_events` so report ≡ story | ✅ | `test_project_statement_matches_story` |
| 7 | Project report — stock side (ordered/received/used per project) | Project story totals + reconciliation lines | ✅ | Phase 5 story tests + reconciliation test |
| 8 | Stage report (`/hdc/reports?section=stage`) | ⏸️ Stage-scoped reconciliation via PO `stage_id` is available in data but no stage statement endpoint yet | ⏸️ | — (Phase 7 candidate) |
| 9 | Glance report (`/hdc/reports/glance`) | `GET /api/v1/today` attention queue covers the "needs attention" half; glance dashboard aggregates stay legacy | 🟡 | Phase 5 today tests |
| 10 | Profitability export (`/hdc/reports/export/profitability.csv`) | ⏸️ Legacy export untouched; values derivable from reconciliation + project statement on demand | ⏸️ | — (Phase 7 candidate) |
| 11 | Salary export (`/hdc/reports/export/salary`) | ⏸️ Payroll flows still legacy (Phase 7 person/attendance unification) | ⏸️ | — |
| 12 | Materials export (`/hdc/reports/export/materials`) | ⏸️ Legacy export untouched (reads PurchaseV2 since old Phase 5 fix) | ⏸️ | — (Phase 7 candidate) |
| 13 | Project report CSV/XLSX/PDF (`/hdc/reports/project/<pid>/csv|xlsx|pdf`) | Project statement `?format=csv|xlsx`; PDF = browser print of `/v2/reports` (one print path, `@media print` in the v2 shell) | 🟡 | `test_exports_csv_and_xlsx` (reconciliation); statement lines reuse the same builder |
| 14 | Worker statement (`/hdc/workers/<wid>/statement`) | Party story (Phase 5) covers counterparty money; worker-specific statement (wages/advances/tips) stays legacy until Phase 7 attendance unification | 🟡 | Phase 5 party story tests |
| 15 | Labour card (`/hdc/labour-card`) | ⏸️ Legacy-only | ⏸️ | — |
| 16 | Financial position (`financial_position.py`) | ⏸️ Legacy-only; account balances served by `GET /api/v1/money/accounts` (Phase 4) | 🟡 | Phase 4 money tests |

## Rules kept during parity

- **One fetcher, two shapes:** project-statement totals come from
  `project_story_events` — the report cannot disagree with the story.
- **Exports are generated from the JSON builders**, never re-queried.
- **Voided rows never count** in any new report (live-only), matching
  the legacy pages; search (Phase 5) is the one surface that *labels*
  voided rows instead of hiding them.
- Nothing on this list changed a legacy number; legacy pages are
  byte-identical.

## Owner sign-off

- [ ] Items 1–7 verified against production data (spot-check one
      supplier + one project statement vs the legacy pages)
- [ ] Item 5 decision: keep legacy supplier×project payment
      attribution, or accept PO-line slicing only
- [ ] Items 8–16 scheduled into Phase 7 cutover groups
