# HDC Supabase Database Audit

Fresh audit run against a disposable PostgreSQL 16.2 server (the same
`pgserver` fixture the test suite uses). The shipped `supabase/schema.sql`
was applied with `psql ON_ERROR_STOP=1`, the app was booted on the
schema-built database, and both read-only audit CLIs were run against it.

**Headline: 1 critical defect found and fixed during this audit** — see §6.
Everything else verified clean.

---

## 1. Physical inventory (verified by applying `supabase/schema.sql`)

| Item | Count |
| --- | --- |
| Tables (public schema) | **95** |
| Columns total | 1,139 |
| Foreign keys | **193** (0 unvalidated) |
| Indexes (incl. PK/unique backing) | 357 |
| Unique constraints | 81 |
| Primary keys in `public` | 95 (one per table) |
| Sequences | 94 (one per `BIGSERIAL id`; `hdc_runtime_flag` has no `id`) |
| Views / functions / triggers | 0 / 0 / 0 |
| Row Level Security enabled | 95 / 95 tables (deny-by-default for Data-API roles; app connects as owner) |
| CHECK constraints in `public` | 0 (validation is application-level) |
| Extensions | `plpgsql` only (supplied by PostgreSQL itself) |

Column types: `varchar` 334 · `bigint` 311 · `timestamp` 166 ·
`double precision` 158 · `boolean` 73 · `date` 52 · `integer` 28
(non-identifier counters such as `sort_order`) · `text` 16 · `numeric` 1.

All identifier columns (`id` and every `*_id`) are `BIGINT` — verified by
inserting id `9007199254741017` (> 2⁵³) into `hdc_project` successfully.
Re-running `schema.sql` a second time is a clean no-op (idempotent), as are
both files in `supabase/migrations/`.

Most-referenced parent tables (incoming FK count): `hdc_project` 25 ·
`hdc_stage` 22 · `hdc_user` 16 · `hdc_account` 15 · `hdc_worker` 9 ·
`hdc_tool_rental` 9 · `hdc_cash_flow_entry` 8 · `hdc_tool` 8 ·
`hdc_subcontractor` 8 · `hdc_account_txn` 7.

## 2. ORM ↔ schema parity

- ORM metadata tables: **95** = database tables **95** (no drift either way)
- Per-table column sets: **0 mismatches** across all 1,139 columns
- ORM foreign-key constraints: **193** = database FKs **193**

## 3. Tables by functional domain (model module → tables)

| Model module | Tables | Domain |
| --- | --- | --- |
| `tool_rental.py` | 18 | Tools inventory, serials/movements, purchases, scraps, rentals, items, payments, discounts, returns, transfers, physical audit sheets/lines, movement log |
| `materials.py` | 14 | Suppliers (+sites/categories/ledger), materials v1+v2, categories/subcategories/classifications, purchases, deliveries, usage logs |
| `workforce.py` | 11 | Workers, trades, rates & rate history, attendance/day/marks, time entries, labour ledger, payroll runs/items |
| `cashflow.py` | 10 | Cash-flow entries/items/audit, parties, categories/subcategories, shared… (see below) |
| `accounts.py` | 9 | Accounts, account transactions (the unified ledger), reconciliations, owner payments, expenses, day-close positions/locks, intent rules |
| `projects.py` | 8 | Projects, stages, stage definitions & rate history, stage drawings |
| `subcontract.py` | 8 | Subcontractors, events, payments, attendance, labour workers/payments/attendance, team attendance |
| `office.py` | 7 | Office staff, attendance, staff ledger, allowances + categories, office expenses |
| `shared_expenses.py` | 4 | Shared expenses, parties, shares, settlements |
| `auth.py` | 3 | `hdc_user` (Auth-linked identities + HDC permissions), user activity + one more auth table |
| `loans.py` | 2 | Loans and loan movements |
| `core.py` | 1 | `hdc_runtime_flag` (bootstrap/migration flags; the only table without an `id`) |

Every table participates in at least one FK (either side) — there are no
orphan tables with no referential links.

## 4. Migrations

| File | Purpose | Verified |
| --- | --- | --- |
| `supabase/schema.sql` | Full fresh-install schema (tables → ORM indexes → guarded FK blocks → extra indexes), in one transaction | ✅ applies twice cleanly |
| `migrations/001_postgres_backfills.sql` | Additive `COALESCE` backfills (`activity_at`, `is_void`, codes, defaults) for upgraded DBs | ✅ applies |
| `migrations/002_bigint_identifiers.sql` | Widens legacy 32-bit `integer` id/FK columns to `BIGINT`, dropping/restoring all FKs in one transaction; early-returns when already widened | ✅ applies + re-runs |
| `supabase/storage.sql` | Creates the 3 private buckets | ⚠️ requires the Supabase `storage` schema (fails on vanilla PostgreSQL by design; works in a real Supabase project) |

## 5. Runtime behaviour verified on the schema-built DB

- App boots with **no schema healing needed** (358 routes), bootstrap
  creates exactly one admin (provisioned in Supabase Auth) and is idempotent.
- `scripts/audit_data_integrity.py` → `clean: true`, read-only (orphans,
  scope mismatches, unvalidated FKs all checked).
- `scripts/labour_audit.py` → “No inconsistencies found.”
- Bootstrap serialization uses a PostgreSQL advisory lock
  (`hdc/core/bootstrap.py`); missing ORM columns self-heal additively via
  `_ensure_model_columns` (`ADD COLUMN IF NOT EXISTS`) for upgraded DBs.

## 6. Defect found by this audit (fixed)

**`supabase/schema.sql` did not apply on a fresh database.** Every generated
FK guard block was missing the semicolon after
`ALTER TABLE … ADD CONSTRAINT … REFERENCES …`, producing
`syntax error at or near "END"` on the first FK block. The app masked this
in tests/dev by creating tables through SQLAlchemy, but a fresh Supabase
project following `SUPABASE.md` would have failed at step 1.

Fix: one character in `scripts/generate_supabase_schema.py`
(`f'    {alter}'` → `f'    {alter};'`), schema regenerated (193 FK lines),
and the full apply → re-apply → migrate → boot chain re-verified above.

Also fixed: `scripts/audit_data_integrity.py` crashed with
`ModuleNotFoundError: hdc` when run as `python scripts/…` (same `sys.path`
bug previously fixed in `labour_audit.py`); it now inserts the repo root.

## 7. Functionality map (database → app behaviour)

- **Identity & access** — `hdc_user` stores only `supabase_id`/`auth_email`
  plus role, page grants, stage/record scopes, `auth_version`. Supabase Auth
  owns passwords; login validates the GoTrue token then loads this row.
- **Money core** — `hdc_account` + `hdc_account_txn` are the unified ledger;
  cash-flow entries, owner payments, expenses, loans, tool-rental payments
  and discounts all post into it with `source_type`/`source_id` back-links
  (unique partial index `uq_hdc_account_txn_source` prevents double-posting).
  Minor-unit mirror columns (`*_minor` BIGINT) sit beside the float amounts.
- **Projects & stages** — project/stage trees with rate history, estimations
  and formulas, stage drawings (metadata in `hdc_stage_drawing`, bytes in
  the `hdc-stage-drawings` Storage bucket).
- **Workforce** — workers, rate cards/history, attendance → time entries →
  labour ledger → payroll; `labour_audit.py` re-derives every figure.
- **Materials** — suppliers/parties, purchase orders, deliveries, stage
  usage, stock positions per project/stage/material.
- **Tools** — owned stock by tool/serial, movement log as the stock ledger,
  rentals/transfers/returns between store, sites and customers, physical
  count audits with adjustments.
- **Subcontractors** — contracts by lump-sum or sqft, events, payments,
  labour teams and attendance.
- **Office & shared** — staff, allowances, office expenses, shared-expense
  splits and settlements; personal expenses.
- **Reporting/audit** — `hdc_activity_log` + `hdc_user_activity` audit
  trails (sensitive values redacted), XLSX exports, integrity audits.
- **Backups** — `pg_dump` custom-format archives + XLSX + Storage objects
  in a checksummed ZIP in the private `hdc-backups` bucket; restore is
  validated (`pg_restore --list`) before the live DB is touched.

No triggers, views, or stored procedures exist — all integrity rules
(uniqueness beyond the 81 unique constraints, void semantics, scope checks)
are enforced by the application services, with the database providing types,
FKs, unique indexes and partial unique indexes for idempotency.

## 8. Second-pass verification (post-merge, PR #3)

Re-checked on the merged `main` state with enforcement probes, not just
catalog counts:

- **FK enforcement**: inserting a stage with a non-existent `project_id`
  is rejected (`fk_hdc_stage_project_id_hdc_project`); a valid
  project → stage chain inserts fine, via both raw SQL and the ORM.
- **Unique enforcement**: duplicate `(worker_id, date)` in
  `hdc_attendance_day` is rejected (`uq_attendance_day_worker_date`).
- **NOT NULL**: inserting a project without `name` is rejected.
- **Partial unique index**: a second active account whose name differs
  only by case/whitespace is rejected
  (`uq_hdc_account_name_active_ci`); voided duplicates are allowed, as
  designed by the `WHERE is_void = FALSE` predicate.
- **Sequences**: inserts without an explicit id receive sequence values.
- **Audits**: `audit_data_integrity.py` and `labour_audit.py` both clean
  on the schema-built, app-bootstrapped database (now runnable directly
  as `python scripts/…` after the `sys.path` fix).
- **Backup round-trip**: `pg_dump -Fc` (431 KB) → `pg_restore --list`
  (1,131 entries) → restore into a fresh database → all 95 tables with
  data intact (projects and the bootstrap admin present).
