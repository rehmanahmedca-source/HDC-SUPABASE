# Record Money — Requirements & Data Audit

**Date:** 2026-12-30 · **Code base:** `main` @ `76ffe55` (after PR #40)
**Data:** production backup `hdc_data_export.json`, generated 2026-12-29 20:12 PKT
(Supabase Postgres, 95 tables / 80,920 rows)
**Scope:** the unified Record Money form and everything behind it —
`_new_transaction_form.html` + `new_transaction.js` (3 surfaces),
`hdc/services/transaction_entry.py`, `hdc/services/cashflow_register.py`,
the `CashFlow*` models, and all downstream mirrors
(`AccountTransaction`, `OwnerPayment`, loans, `LabourLedger`, tip `Expense`).

Requirements baseline: `NEW_TRANSACTION_REPORT.md` (27 numbered requirements),
`RECORD_MONEY_ONE_FORM.md`, `CASHFLOW_MODEL.md`, `ACCOUNTS_NEW_TRANSACTION_AUDIT.md`.

---

## Verdict in one paragraph

**In code and tests, Record Money satisfies its requirements.**
**In production data, it has never been used — not once.** As of the
2026-12-29 backup, `hdc_cash_flow_entry` holds **0 rows** while Rs 17.1M of
receipts and Rs 14.1M of payments were posted bare through direct Accounts
postings with no party, project or reference attached. The form/engine answer
every requirement the documents set; what is "missing" is (1) adoption,
(2) the party directory data the picker is built on, and (3) three product
decisions — stage capture, how far settlement goes, supporting documents.

---

## 1. What the feature is (so the gaps below make sense)

One shared form on three surfaces — Record Money (`/hdc/accounts/money-center`),
`/hdc/accounts/new-transaction`, and the Cash Flow Register entry card — posting
through one engine: `create_entry_from_form` →
`save_manual_cash_flow_entry`. Internal callers (loans, shared expenses, amend)
use the same engine. Direction-first: **Received / Spent / Transfer**.

Each surface is guarded: login required, and `_admin_only()` (admin role or an
explicit per-user grant); the JSON pickers return a JSON 403 to non-money roles.

### Fields, per direction

| Field | Received | Spent | Transfer | Required by | Source of the rule |
|---|---|---|---|---|---|
| Direction | ✔ | ✔ | ✔ | always | fixed 3-way choice |
| Date | ✔ | ✔ | ✔ | always (defaults today) | form |
| Amount (Rs) | ✔ | ✔ | ✔ | always, > 0, paisa-exact | `validate_manual_cash_flow` |
| Account (cash/bank) | ✔ | ✔ | From ✔ | always, active cash/bank/company | 9 live money accounts in data |
| Destination account | – | – | ✔ | transfer only, ≠ source | engine |
| Category | ✔ | ✔ | – (hidden+disabled) | in/out; direction must match | `hdc_cash_flow_category` (16 rows) |
| Item / subcategory | optional | optional (itemised for Material) | – | belongs-to-category, server-checked | `hdc_cash_flow_subcategory` (37) |
| Project | per category | per category | – | `project_mode` required on receipt/material categories | category data + engine |
| Stage | **not offered** | **not offered** | – | engine validates *if* submitted | — see G3 |
| Party / person + type | per category | per category | – | `party_mode` + `party_types`; happy-path typed names become `other` | `hdc_cash_flow_party` — **empty**, see G2 |
| Worker + tip/advance split | – | Labour & Wages only | – | worker must exist & be active; split = Accounts payroll rule (PR #39) | worker snapshot |
| Material rows (≤20: qty, unit, price, brand/size) | – | Material & Purchase only | – | project + supplier + ≥1 priced row; total server-verified | engine `_cf_material_details` |
| Reference (invoice/cheque no.) | optional | optional | optional | exact-match active duplicate refused | engine |
| Details (description) | optional | optional | optional | defaults to "Category — Party" | engine |
| Note | hidden input only | hidden only | hidden only | — | see G6 |
| Supporting document | **absent** | **absent** | **absent** | — | see G5 |
| Idempotency key + CSRF | ✔ | ✔ | ✔ | double-click cannot double-post | form token |

### Server-side enforcement (authoritative; JS mirrors it for immediacy)

Direction enum; amount finite, > 0, rounded half-up to paisa; account must be an
active cash/bank/company account; transfer destination valid and distinct;
category required for in/out and its direction must match; subcategory must
belong to the category (stale pairs are *rejected*, not dropped); at most one
subcategory except Material & Purchase; material quantities ≤ 3 decimals,
prices > 0, line totals and grand total (cap Rs 1,000,000,000,000) recomputed
server-side; project/stage must exist and stage ∈ project; project-receipt
categories force the project's own client as party and cap the amount at the
established receivable; category `party_mode`/`project_mode` required enforced;
`party_types` enforced except for unclassified typed names (`other` always
passes — see G10); insufficient-balance guard on Spent/Transfer (integrity
read); day-lock guard (`assert_period_open`); exact-reference duplicate guard;
idempotency-key replay returns the original entry with `created=False`.

### Downstream effects (all in the same DB transaction)

- **1:1 ledger row** — one `AccountTransaction` per entry, back-linked
  (`source_type=cash_flow_entry_<direction>`, `source_id`, same reference,
  entry's `account_tx_id`). Counterparty/person account resolved (or created)
  for in/out; unnamed payees fall back to the control account.
- **Project mirror** — receipt categories create `OwnerPayment`
  (`project_effect='receipt'`), so `Project.total_received` follows the register.
- **Loan mirror** — `loan_effect` categories (take/give/repay/recover) post to
  the loan ledger via `hdc.services.loans`.
- **Worker mirror (PR #39)** — Labour & Wages posts one cash movement and mirrors
  payment/tip/advance into `LabourLedger` (tagged `CF_ENTRY_ID:<id>`); a tip also
  creates the same `Expense` the Accounts flow creates. Void/restore flips the
  mirrors; the Accounts reconciler recognises the tag and never re-posts cash.
- **Immutability** — no edits: amend = void + replace with a revision chain
  (`amends_entry_id` / `superseded_by_entry_id`); purchase quantities/prices are
  corrected by cancel-and-re-record (documented). Every create/amend/void/restore
  writes an audit snapshot (`CashFlowEntryAudit`) with actor and reason.

### Category configuration in your data (16 heads — all correctly data-driven)

| # | Category | Dir | Party | Project | Party types | Effect |
|---|---|---|---|---|---|---|
| 17 | Owner / Client Receipt | in | optional | **required** | client | receipt |
| 18 | Scrap & Salvage Sale | in | none | none | – | – |
| 19 | Loan Received | in | **required** | none | lender | take |
| 20 | Loan Recovery | in | **required** | none | borrower | recover |
| 21 | Other Income | in | optional | none | – | – |
| 22 | Material & Purchase | out | **required** | **required** | supplier | itemised |
| 23 | Labour & Wages | out | (worker picker) | optional* | worker only | wage mirror |
| 24 | Subcontractor Payment | out | optional | optional | subcontractor | cash only |
| 25 | Fuel & Transport | out | optional | optional | – | – |
| 26 | Equipment & Machinery | out | optional | optional | – | – |
| 27 | Office Expense | out | none | none | – | – |
| 28 | Staff Salary | out | optional | none | staff | cash only |
| 29 | Personal Expense | out | none | none | – | – |
| 30 | Loan Given | out | **required** | none | borrower | give |
| 31 | Loan Repayment | out | **required** | none | lender | repay |
| 32 | Miscellaneous | out | optional | optional | – | – |

\* becomes required the moment a tip is included (tip `Expense` needs a project).

---

## 2. Requirements coverage (the 27 numbered requirements + later decisions)

**Satisfied in code, and covered by tests** (`test_new_transaction_form`,
`test_record_money_worker_wages` — 52 tests re-run for this audit, all OK;
`test_money_center`, `test_cashflow_register`, `test_material_purchase_entry`):

1. Direction-first; it drives the field set for Received / Spent / Transfer. ✔
2. Transfer has no category/party/project; From ≠ To blocked in JS *and* server. ✔
3. Category → subcategory is a real, data-driven dependency; stale pairs cleared
   in UI and rejected on the server. ✔
4. Account / Party / Project are searchable comboboxes with `+ Add New …`
   (get-or-create, no page leave, nothing typed is lost). ✔
5. Right control per field; only those three are searchable. ✔
6. Validation next to the field, before submit and again on the server; a
   rejected POST replays everything typed (session draft). ✔
7. Save button locks while submitting; idempotency key makes double-submit a
   no-op; success flash names direction + amount. ✔
8. One engine on all three surfaces; same rules everywhere (incl. Money Center
   deep-link pre-fill; a rejected draft beats the query string). ✔
9. Project receipts mirror into `OwnerPayment`; over-receipt cap applies when a
   receivable is established; party forced to the project's client. ✔
10. Loans mirror when the category is tagged (take/give/repay/recover). ✔
11. Labour & Wages pays a real, active worker end-to-end with the Accounts
    payment/tip/advance split (PR #39). ✔
12. Material & Purchase is itemised and server-priced; details survive
    void/restore/correction and appear in history/exports/receipts. ✔
13. Exact reference duplicates refused (voided rows reusable for amend/replace);
    reference carried onto the linked ledger row. ✔
14. Period locks, balance guard, audit trail, void/restore cascades. ✔ (code)
15. Categories/subcategories/party types are never hard-coded in the form —
    all read from the register tables; rules rendered as data attributes and
    enforced identically in JS and the engine. ✔

**Partially / conditionally satisfied:**

16. *Tab order & progressive reveal incl. a Note field* — the field order is as
    specified, but **Note is now a hidden input only**; "Details" is the visible
    free-text. (G6)
17. *Mobile/desktop comfort* — the CSS contract exists (single column < 576px,
    16px inputs, 44px targets); per the source report this was **never verified
    on a real device/browser**. Code-complete, device-unverified.
18. *"Nothing removed" (feature contract)* — `qa/feature_contract.json` pins the
    routes; the shared form is additive. ✔ by CI contract checks.

---

## 3. What the production data actually says

| Table | Rows | Meaning |
|---|---|---|
| `hdc_cash_flow_entry` (+ items, audit) | **0** | Record Money/register has **never posted** |
| `hdc_cash_flow_party` | **0** | party directory never populated (picker starts empty) |
| `hdc_cash_day_lock` / `position` | **0** | day-close & counted-position never used |
| `hdc_loan` / `hdc_loan_movement` | **0** | loan categories never exercised |
| `hdc_account_reconciliation` | **0** | reconciliation chain never used |
| `hdc_cash_flow_category` / `subcategory` | 16 / 37 | vocabulary exists and is well-configured (§1) |
| `hdc_account_txn` | 3,384 (3,106 live) | money actually moved here, via module/direct flows |
| `hdc_labour_ledger` | 10,981 | wages paid from worker pages (528 payments, 239 advances, **0 `CF_ENTRY_ID` tags**) |
| `hdc_owner_payment` | 50 | all via project pages (`source_entry_id` null on 50/50) |

Live ledger by type: `party_receipt` 869 (Rs 17,098,446), `payroll` 536,
`office_management_payment` 449, `expense_general` 412, `advance_to_person` 238,
`party_payment` 173 (Rs 14,132,668), `transfer` 189 live, `expense_subcontractor`
205, `purchase` 103, `project_income` 45 (Rs 30,250,000), `personal_…` 47.
278 txns are voided (8.2%).

**Field discipline on what was actually posted (direct Accounts/module flows):**

- All 869 live `party_receipt` and all 173 live `party_payment` rows carry
  **no party name, no project and no reference** — the three things Record Money
  exists to capture. (Project money that *is* tracked, Rs 30.25M, arrived via
  `project_income` from project pages.)
- `reference_id` present on only 1,022 / 3,106 live txns (33%).
- `stage_id` present on 401 / 3,106 (13%) — stage tagging exists in module flows.
- `source_type` null on 1,231 / 3,106 live txns (40%) — no provenance link.
- `amount_minor` (exact paisa twin) is **NULL on all 3,106 live txns** — the
  engine populates it on new posts; legacy rows were never backfilled.
- Expenses: 419 rows, all project-linked, 4 tips — spend discipline exists, but
  it lives in the expense/worker flows, not Record Money.

---

## 4. Gaps — what is missing, and how much it matters

### G1 · Adoption: the feature has never been used in production — HIGH
Requirement-wise the form is complete, but as of 2026-12-29 not one entry exists.
Every protection Record Money offers (party/project capture, reference duplicate
guard, audit trail, day locks) is therefore inactive for the Rs 31M+ that moved
through bare `party_receipt`/`party_payment` postings. *Fix is operational, not
code:* make Record Money (Money Center) the default capture path, train to it,
and re-export to confirm. (If entries *were* posted after 2026-12-29, G1 shrinks
to "the backup predates adoption" — worth re-checking first.)

### G2 · Party picker has no data — MEDIUM
The Person/Business combobox is fed from `hdc_cash_flow_party`, which is empty.
Every entry would start from "+ Add New Party", and matching is exact
name+type, so "Aziz Traders" vs "Aziz Trader" forks the directory. A
workers-as-parties sync exists (`sync_workers_as_parties`) but has clearly never
run (0 rows including workers). *Fix:* one-time seed — sync workers, and import
distinct `party_name`s already on the 1,875 live txns + project clients +
suppliers — then the picker works as designed.

### G3 · Stage cannot be captured — MEDIUM (if stage reporting is required)
The engine, model and even a JSON endpoint validate `stage_id`, but neither the
template nor the JS has a stage field, so Record Money entries always post with
`stage_id = null`. 401 live txns prove stage is used elsewhere. *Fix (small):*
add a project-dependent stage picker; everything downstream already works.

### G4 · Settlement scope boundary — MEDIUM, needs your decision
Record Money **settles** workers (Labour & Wages mirror), project receipts
(OwnerPayment) and loans. For **suppliers, subcontractors, office staff and
generic project-linked spend it moves cash only** — the payable stays open, so
paying the same bill again on its owning page would double-pay unless the
operator is careful (this is the documented design in
`ACCOUNTS_NEW_TRANSACTION_AUDIT.md` §7 — a deliberate boundary, not a bug).
If your requirement is "Record Money settles everything", the supplier /
subcontractor / staff mirrors (and a generic project-cost `Expense`) are
missing. The mirror pattern to copy exists three times over.

### G5 · No supporting documents — LOW/MEDIUM (if required)
There is no attachment field on the form, model or engine. Reference *text*
exists (with duplicate protection), but an invoice/bill image cannot be attached
to a Record Money entry today.

### G6 · Note is hidden-only — LOW
The original field set included a visible Note; the current form carries it as a
hidden input (replay value only). "Details" covers the need functionally.

### G7 · Date & period discipline inactive — LOW
Future-dated entries are accepted (no max-date check in JS or server), and
backdating is guarded only by day locks — of which production has none. The
mechanisms exist; the routine (daily count + lock) has never been run.

### G8 · Historical paisa twins unpopulated — LOW/INFO
`amount_minor` is NULL on every live txn. New engine posts fill it; older rows
rely on the float fallback. A one-off backfill would complete the exact-money
guarantee the cashflow model promises.

### G9 · Category creation is off-page — INFO (by design)
Adding a category/subcategory happens in register settings, not on the form
(keeps one taxonomy). All 16 seeded heads are correctly configured.

### G10 · Typed names bypass party-type guard — INFO (by design)
An unclassified typed name is filed as `other`, which every category accepts.
The party-type restriction therefore guides rather than blocks — except where it
matters most (worker-only Labour & Wages forces the worker picker; project
receipts force `client`; material forces `supplier`).

---

## 5. Recommendations (in priority order)

1. **Re-export current data** and re-run the §3 counts — confirm whether G1 is
   "never used" or merely "as of Dec 29". (5 minutes, settles the headline.)
2. **Seed the party directory** (G2): run the workers sync + import existing
   names/clients/suppliers; then route daily capture through Record Money (G1).
3. **Decide G4**: either confirm "cash-only for supplier/sub/staff, settle on
   owning pages" as policy (and train to it), or commission the mirrors.
4. **Add the stage picker** (G3) if stage-wise Received/Spent reporting is a
   requirement — small, everything below the UI already supports it.
5. **Backfill `amount_minor`** (G8) and start the daily day-close routine (G7)
   so locks, duplicate-reference and reconciliation protections are live.
6. **Optional:** supporting-document attachment (G5), future-date guard (G7),
   visible Note field (G6).

## Resolution (implemented 2026-12-30)

| Gap | Resolution |
|---|---|
| G1 adoption | Operational, still open for the operator: parties auto-seed on first form render and the Money Center is the capture path; re-export to confirm first posts |
| G2 empty party directory | `seed_cashflow_party_directory()` + `scripts/seed_cashflow_parties.py`; form seeds once when empty |
| G3 stage capture | Stage picker added (project-dependent, engine-validated) |
| G4 settlement scope | **Implemented**: supplier credit, subcontractor payment (capped at payable), staff salary payment, generic project-cost Expense — tagged mirrors, void/restore cascades, Accounts post guards. Material purchases remain cash-only (Purchase V2 owns stock/cost) |
| G5 supporting documents | Attachment field (PDF/image ≤ 8 MB) → Supabase Storage, register link, amend carry-over |
| G6 hidden Note | Visible Note field restored |
| G7 date discipline | Future dates refused at the form; day-close routine remains operational |
| G8 paisa twins | `backfill_amount_minor()` + `scripts/backfill_amount_minor.py` |
| G9/G10 | Unchanged, by design |

Coverage: `tests/test_record_money_gaps.py` (15 tests) + neighbouring suites
(166 tests) green; `RECORD_MONEY_ONE_FORM.md` updated with the new contract.

## 6. Method & evidence

Code read in full: `hdc/routes/new_transaction.py`,
`hdc/services/transaction_entry.py`, `save_manual_cash_flow_entry` and effects in
`hdc/services/cashflow_register.py`, `hdc/models/cashflow.py`,
`_new_transaction_form.html`, `new_transaction.js` (structure + validators),
`money_center`/`cashflow_register` route callers, `_admin_only`.
Data: every count above computed from the 2026-12-29 export (80,920 rows,
cross-checked against the known total). Tests re-run for this audit:
`tests.test_new_transaction_form` + `tests.test_record_money_worker_wages`
— **52 tests, OK**. Compileall + layer check green in CI on this commit.
