# Fresh Start Phase 7 — Migration & cutover runbook

Phases 1–6 built the fresh-start surface (`/api/v1` + `/v2`) **on the
same tables** as the legacy app — stock and money needed no data
migration because both apps read and write `hdc_purchase_v2`,
`hdc_delivery`, `hdc_usage_log_v2`, `hdc_supplier_ledger`,
`hdc_account_txn`, `hdc_cash_flow_entry`, etc. What remained for
Phase 7: (1) the unified **Person** backfill, (2) a **reconciliation
report** proving no number moved, group by group, and (3) the
**legacy-readonly switch** for cutover day. This runbook sequences
them. Tick each box only after looking at the actual numbers.

## Principles (non-negotiable)

- **Old app stays bookable** until the switch flips; rollback is
  unsetting one env var (see step 4).
- **Preview before apply.** The ETL defaults to dry-run; the report
  is read-only SELECTs.
- **No legacy number changes.** The ETL only INSERTs into the new
  `hdc_person*` tables; legacy masters are never written.
- **Nothing hidden.** Inactive workers migrate with inactive roles;
  voided counts are shown next to live counts in the report.

## Step 0 — Safety (before anything)

- [ ] Fresh backup taken and restore drill current
      (`scripts/hdc_backup.py`, `scripts/restore_drill.py` — Phase 0)
- [ ] App version with migrations 0001–0003 deployed
      (`python scripts/migrate.py` at deploy time)

## Step 1 — Baseline reconciliation (before ETL)

```
python scripts/cutover_reconciliation.py --output before.md
```

- [ ] **Masters** group approved (worker/subcontractor/staff counts
      look like the people you know — remember most subcontractors
      have `active_status` NULL in production, shown as active)
- [ ] **Stock** group approved (purchased/delivered/used totals;
      negative-stock and over-delivered PO counts — expect the
      known Data-Health scopes, no new surprises)
- [ ] **Money** group approved (supplier billed/paid/net matches
      the supplier pages; receipts/expenses/subcontract totals
      match the project pages)
- [ ] **Integrity** group approved (duplicate idempotency keys = 0)

## Step 2 — Person ETL preview

```
python scripts/migrate_persons.py        # preview, writes nothing
```

Sources: `hdc_worker` → worker role, `hdc_subcontractor` →
subcontractor role, `hdc_office_staff` → office_staff role.
Suppliers stay their own master (they are companies in this
business); cash-flow parties are counterparty *names*, mostly
companies/projects/clients, so they are deliberately **not**
migrated as persons. Wage rates are **not** copied (daily/hourly/
per-sqft units differ; legacy payroll stays source of truth).

- [ ] `persons_to_create` ≈ unique humans across the three masters
- [ ] `merges` listed are truly the same human (same name in two
      masters). Any wrong merge → fix the legacy name first, re-run
- [ ] `inactive_roles` matches the inactive-master counts

## Step 3 — Apply the ETL (maintenance window, app idle)

```
python scripts/migrate_persons.py --apply
python scripts/cutover_reconciliation.py --output after.md
```

- [ ] Masters group: persons/roles counts match the preview;
      legacy counts unchanged
- [ ] Stock + Money groups **identical** to `before.md`
      (the ETL cannot affect them — if anything moved, stop)
- [ ] Re-running `--apply` reports everything already migrated
      (idempotency proof)

## Step 4 — Parallel run (recommended: one month-end cycle)

Both apps bookable; new flows (`/v2`) used alongside legacy.
Weekly: re-run the reconciliation script; money/stock groups must
stay consistent with legacy pages (they read the same tables, so
any divergence is a new-app bug to report, not a migration issue).

- [ ] Operators trained on the timed flows: PO chain (Stock),
      Record Money (Money), find-a-record (Today search)
- [ ] One full month-end close answers every question from
      `/v2/reports` reconciliation without opening a legacy page

## Step 5 — Cutover (the switch)

```
HDC_LEGACY_READONLY=1
```

Legacy UI + legacy JSON APIs refuse writes with `503 legacy_readonly`;
legacy reads, login/logout, and the entire fresh-start surface
(`/api/v1`, `/v2`) keep working. Reads of old pages remain available
for history.

- [ ] Env var set in production; smoke-test: legacy page loads,
      legacy form POST refused, `/v2` entry posts fine
- [ ] **Rollback if needed:** unset `HDC_LEGACY_READONLY` and
      restart — full legacy booking restored immediately. The
      person ETL is additive-only; migrated rows can be voided via
      the persons API if ever required.

## Step 6 — After cutover (Phase 8 pointers)

- [ ] Legacy app archived read-only; legacy-write code paths frozen
- [ ] Startup heals retire with the old app (PRD Phase 8)
- [ ] Outstanding parity items from `FRESH_START_PHASE6_PARITY.md`
      (stage report, profitability/salary/materials exports, labour
      card) scheduled as new-API group by group

## Known limitations (accepted, documented)

- Name-matching merges only auto-attach to persons the migration
  itself created; natively-created persons with a coincidental name
  match stay separate records for a human to merge deliberately.
- Person ETL does not carry wage rates (see step 2).
- The read-only switch is all-or-nothing per deployment; a
  per-module freeze would come from the access-matrix presets if
  ever needed.
