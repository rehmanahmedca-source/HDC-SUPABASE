# Phase 0 — Health Report (read-only audit)

- Snapshot: `2026-12-29 20:12:06` · 95 tables
- **No app code and no data were changed to prepare this report.** It only counts and lists what is in the export.
- Note: this snapshot **predates** the mandatory Project/Stage binding on purchases (PR #60), so `hdc_purchase_v2` has no project column here. Until that deploy + backfill, a purchase's project is known only from its deliveries/usages.

## 1. Headline counts (live vs void)

| Records | Total | Live | Void |
|---|---:|---:|---:|
| Purchase orders (Purchase V2) | 343 | 261 | 82 |
| Deliveries | 422 | 285 | 137 |
| Material usages | 376 | 266 | 110 |
| Supplier ledger entries | 446 | 357 | 89 |
| Account transactions | 3384 | 3106 | 278 |
| Client receipts (owner payments) | 50 | 45 | 5 |
| Project expenses | 419 | 396 | 23 |
| Subcontractor payments | 205 | 185 | 20 |

## 2. Records that are hidden by design defaults

- **Projects by status:** {'active': 15, 'planned': 2} — pickers across the app use active projects only, so non-active projects disappear from dropdowns (their records still exist).
- **Stages by status:** {'Active': 58, 'completed': 1}
- **Workers inactive:** 78 of 92 (hidden from active pickers).
- **Materials voided:** 1 of 40; **suppliers voided:** 0 of 31.
- **Subcontractors `active_status` unset (null): 28 of 28** — legacy rows never got the flag. Any picker that treats null as "inactive" hides *all* subcontractors there. Worth a Phase 4 fix (treat null as active / backfill).
- **App users:** 2 (admin/active, manager/active). Menu items/buttons are permission-gated, so an operator simply never sees some pages — records exist, the door is locked.
- **Beyond page 1:** Deliveries 285 live, Usages 266 live, Supplier ledger 357 live, Account txns 3106 live, Expenses 396 live, Subcontract payments 185 live — every list paginates, so most records are never on screen at once (expected, but it feeds the 'missing' feeling).

## 3. Loans — categories exist, loan book is empty in this snapshot

- `hdc_loan`: **0 loans** · `hdc_loan_movement`: **0 movements** → Accounts → Loans is correctly empty for this data.
- Loan categories configured: Loan Received (take), Loan Recovery (recover), Loan Given (give), Loan Repayment (repay).
- Cash-flow register entries (`hdc_cash_flow_entry`): **0**. Account transactions (`hdc_account_txn`): 3384 rows, types {'transfer': 210, 'party_receipt': 946, 'payroll': 536, 'advance_to_person': 238, 'expense_general': 412, 'expense_subcontractor': 205, 'project_income': 50, 'office_management_payment': 449, 'purchase': 103, 'personal_management_payment': 47, 'party_payment': 188} — no loan_taken/loan_given type present. Only 1 txn mentions a loan in its note (Rs 14,331, 1 May 2026, "loan installment payment").

## 4. Legacy / duplicate systems (same concept, two homes)

- Legacy `hdc_purchase` (what Reports → Materials Export reads): **0 rows** vs Purchase V2 live **261** — the old report is empty by design of the old table, not because purchases are missing.
- Legacy `hdc_material`: **0 rows** vs Material V2: 40.
- Client receipts not mirrored from the cash-flow register (`source_entry_id` empty): 45 of 45 live receipts (booked from the Projects page instead) — normal, but two doors into the same money.

## 5. Unlinked / unattributable records

- Live purchase orders by delivery footprint: **236 delivered to exactly one project** (startup backfill can bind these), **1 split across projects** (stay unbound, deliveries keep free choice), **24 with no live delivery yet** (Rs 1,709,967 ordered-not-received).
- Live usages with no PO link (`purchase_id` empty): **0** — their cost can never follow a PO price change.
- Live usages with no stage: 0 · Live deliveries with no stage: 0.
- Supplier payments (live credits): **96 entries, Rs 16,959,039**; with a PO reference: 0, **without: 96** — supplier payments are booked per supplier, so they cannot be honestly attributed to one project/PO (why Project Story excludes them).
- Party money transactions (receipts/payments) live: 1042; without project link: 1042; `party_name` text empty on all 1042 — the person is instead identified by the from/to **account** (e.g. a *person* account → Drawer Cash), and no `source_type` pointer exists on these rows. Identity exists, but only as an account — there is no named party/project link to follow.

## 6. Integrity — messed records needing a decision (nothing auto-fixed)

- **Over-delivered POs:** 0
- **Negative stock scopes (used more than delivered at PO+project+stage): 4**
  - PO #8 (Sanitary material mix) · Syed Tasawer 6.5 Marla · Sanitary Work: delivered 0.00, used 1.00, deficit -1.00; live usage ids [11]; related voided delivery ids [19]
  - PO #157 (Sand) · Syed Tasawer 6.5 Marla · Mumty Floor Brick Work: delivered 0.00, used 1.00, deficit -1.00; live usage ids [183]; related voided delivery ids [205]
  - PO #286 (Sanitary material mix) · Waheed Rupowal 5 Marla · Sanitary Work: delivered 0.00, used 1.00, deficit -1.00; live usage ids [301]; related voided delivery ids [340]
  - PO #309 (Sand) · Syed Tasawer 6.5 Marla · Plastering: delivered 0.00, used 1.00, deficit -1.00; live usage ids [323]; related voided delivery ids [365]
- **Materials used more than delivered overall: 2** (Sanitary material mix: delivered 5.00, used 7.00) (Sand: delivered 97.00, used 99.00)
- Material mismatch vs PO: deliveries **0**, usages **0** (0 expected).
- Rows whose stage belongs to a different project: deliveries 0, usages 0, expenses 0, subcontract payments 0.
- Deliveries/usages pointing at missing projects: 0, 0.
- Live POs whose supplier is voided: 0; whose material is voided: 0.
- Live rows with non-positive quantity: POs 0, deliveries 1, usages 0. The single delivery is **Delivery #17 — quantity −5,000 on 2026-04-22, "Transfer out … Stock Transfer"**: a legitimate stock-transfer leg, not an error.
- Live rows with no date: POs 0, deliveries 0, usages 0.
- **Stale usage costs** (stored cost ≠ current PO price × qty): **5 usages**, net difference Rs -6,702. (Fix already built in PR #58 — startup repair on deploy reprices these; this snapshot predates that deploy.)
  - Usage #30 · 2026-05-27 · DG CEMENT · Waheed Rupowal 5 Marla: stored Rs 217,500 vs PO-rate Rs 226,500 (diff -9,000)
  - Usage #126 · 2026-08-10 · DG CEMENT · Mehr Mehdi Khan JPS 8M: stored Rs 56,880 vs PO-rate Rs 55,695 (diff +1,185)
  - Usage #202 · 2026-09-06 · DG CEMENT · Mehr Mehdi Khan JPS 8M: stored Rs 53,280 vs PO-rate Rs 52,170 (diff +1,110)
  - Usage #192 · 2026-08-26 · DG CEMENT · Mehr Mehdi Khan JPS 8M: stored Rs 27,360 vs PO-rate Rs 26,790 (diff +570)
  - Usage #177 · 2026-08-14 · DG CEMENT · Al Riaz Plaza JPS: stored Rs 50,433 vs PO-rate Rs 51,000 (diff -567)
- Duplicate idempotency keys in account transactions: 0 extra rows sharing a key (0 expected).

## 7. Money totals in this snapshot (live rows)

- Purchased (PO totals): **Rs 16,044,935** (261 POs)
- Delivered value (qty × PO rate): **Rs 11,543,356** (285 deliveries)
- Used (stored usage cost): **Rs 11,457,513** (266 usages) — note this includes the stale-cost difference above
- Still-unused value (delivered − used): **Rs 85,843**
- Client receipts (live): Rs 30,160,000 · Project expenses (live): Rs 910,697 · Subcontractor payments (live): Rs 4,930,350
- Supplier ledger (live): purchases/debits Rs 16,044,935 vs paid/credits Rs 16,959,039 → **net advance Rs 914,104** (credits exceed recorded purchases — advances/tips/settlements included in credits)

## 8. What this means — fix groups for later phases (NOT applied)

- **G1 Negative scopes (Section 6):** caused by 23 Nov 2026 void cleanup where deliveries were voided but usages stayed live. Safe fix already explained earlier: record the small fresh deliveries (or void the usages) — needs your approval per item.
- **G2 Stale usage costs:** already fixed in code (PR #58 startup repair); deploy heals them, no manual work.
- **G3 Unattributable supplier payments:** not a data error — a design limit. Phase 1 Supplier Story shows them honestly as supplier-level; never guess-assign to a project.
- **G4 Hidden-by-default:** Phase 4 front-end work — counts, All/Closed/Void pills, global search — makes every record one click away.
- **G5 Legacy empty tables:** Phase 5 — warn/redirect old reports so an empty legacy page never looks like missing data.
- **G6 Empty loan book:** not an error in this snapshot (no loan contracts ever created; money booked under general categories). Future loans via Loan Received category or Accounts → Loans appear automatically.

*End of Phase 0 report. Zero changes made. Next step only on approval.*
