# HDC ERP on Supabase

HDC is **Supabase-only**. There is exactly one backend:

| Concern | Where it lives |
| --- | --- |
| Business data | Supabase Postgres through Flask-SQLAlchemy (95 `hdc_*` tables) |
| Stage drawings | Private `hdc-stage-drawings` Storage bucket |
| Tool/serial photos | Private `hdc-tool-photos` Storage bucket |
| Backup archives | Private `hdc-backups` Storage bucket |
| Identity and password | Supabase Auth (GoTrue); HDC stores only the linked `supabase_id`/`auth_email` |
| HDC authorization | `hdc_user` role and permission columns in Supabase Postgres |

Startup **fails closed**: without a Supabase Postgres URL and the Auth/Storage
API keys the app refuses to boot. There is no SQLite mode, no local password
hash, and no filesystem fallback for drawings, photos, or backups.
`HDC_INSTANCE_DIR` is scratch space for temporary backup/restore processing
only — it is never a data store.

## 1. What was converted

- All 95 ORM tables, including `hdc_runtime_flag`, are represented in
  `supabase/schema.sql`. Identifier columns are Postgres `BIGINT` (see
  `supabase/migrations/002_bigint_identifiers.sql` for widening an older
  database), timestamps/dates use Postgres types, and money retains the float
  plus integer minor-unit mirror columns.
- Cyclic project/stage/estimation/subcontractor foreign keys are created after
  all tables. The 193 foreign-key blocks are named and guarded so running the
  generated script again does not duplicate them.
- `supabase/migrations/001_postgres_backfills.sql` contains the additive
  backfills for upgraded databases; the app also heals missing columns/indexes
  on Postgres at bootstrap (`hdc/core/postgres.py`).
- `hdc_user` holds `supabase_id` and `auth_email` only. There are no password
  hash or password-vault columns, and passwords cannot be viewed or recovered
  by administrators — Auth owns them.
- Drawings, tool photos, and backup archives use a server-side Supabase
  Storage adapter. Buckets are private; reads use short-lived signed URLs.
- Backups are PostgreSQL custom-format dumps (`pg_dump`, `.dump`) inside a
  checksummed ZIP manifest, uploaded to the `hdc-backups` bucket. Restores are
  validated with `pg_restore --list` before the live database is touched.

## 2. Prerequisites

1. Create a Supabase project and note its **Project URL**, **anon public key**,
   **service_role secret key**, and direct Postgres connection string from
   **Project Settings → API / Database**.
2. Install the Python requirements, including psycopg:

   ```bash
   python -m venv .venv
   .venv/bin/pip install -r requirements.txt
   ```

3. For the app's backup/restore buttons, install the PostgreSQL client tools
   (`pg_dump` and `pg_restore`) in the app/deployment image. Deployment hosts
   need them; they are not needed just to serve pages.
4. In Supabase **Authentication → Providers**, enable **Email** authentication.
   Administrator-created users are confirmed by the app through the Admin API.

## 3. Create the database schema

For a **new** database, open the Supabase SQL editor and run
`supabase/schema.sql`. It contains the complete ORM-derived schema, constraints,
and indexes. Review it before applying it to an existing database; always take
a backup first.

To create the three private buckets in advance, run `supabase/storage.sql`, or
create them in **Storage → Buckets** with these exact names and **Public = off**:

- `hdc-stage-drawings`
- `hdc-tool-photos`
- `hdc-backups`

The app also creates a missing bucket on first use when the service-role key is
available. Bucket names can be overridden with the environment variables below.

To regenerate the artifacts after changing a model, run:

```bash
.venv/bin/python scripts/generate_supabase_schema.py
```

For an **existing** Postgres database, apply the SQL files in
`supabase/migrations/` in order after taking a backup. No SQLite migration
script is shipped: this deployment targets Supabase Postgres only.

## 4. Configure the application

Copy `.env.example` to `.env` or set these variables in the deployment
environment. Do not put the service-role key in browser JavaScript, templates,
logs, or a public environment variable.

| Variable | Required | Purpose |
| --- | --- | --- |
| `SUPABASE_DB_URL` | Yes | Direct Supabase Postgres URL (`postgres://` is normalized) |
| `SUPABASE_URL` | Yes | Supabase project URL for Auth and Storage HTTPS APIs |
| `SUPABASE_ANON_KEY` | Yes | Publishable anon key used for password/token API calls |
| `SUPABASE_SERVICE_ROLE_KEY` | Yes | Server-only Admin API and private Storage access |
| `HDC_SECRET_KEY` | No | Flask session signing secret; auto-generated and persisted under `hdc_instance/` when omitted (set explicitly for multi-host deploys) |
| `HDC_BOOTSTRAP_ADMIN_PASSWORD` | No | First administrator password in Supabase Auth; auto-generated and printed once at first boot when omitted |
| `SUPABASE_AUTH_EMAIL_DOMAIN` | No | Domain for username-derived Auth emails; default `hdc.local` |
| `SUPABASE_SIGNED_URL_EXPIRES` | No | Signed read URL lifetime in seconds; default `3600` |
| `SUPABASE_HTTP_TIMEOUT` | No | Supabase HTTP timeout; default `20` seconds |
| `SUPABASE_DRAWINGS_BUCKET` | No | Drawing bucket; default `hdc-stage-drawings` |
| `SUPABASE_TOOL_PHOTOS_BUCKET` | No | Photo bucket; default `hdc-tool-photos` |
| `SUPABASE_BACKUPS_BUCKET` | No | Backup bucket; default `hdc-backups` |

Missing configuration fails closed instead of silently using a local password
or writing operator files to disk. Start the app with the usual WSGI command
after setting the variables.

For usernames without `@`, the default Auth email is
`username@<SUPABASE_AUTH_EMAIL_DOMAIN>` (lowercased). An username that is
already an email address is used as the Auth email directly.

## 5. Authorization model

Supabase Auth is the identity/session provider; it does not store HDC's
business permission model. After a successful password grant, the app
validates the access token with GoTrue, restores/refreshes the session, and
loads the matching local `hdc_user` row.

The local row continues to enforce:

- `role` (`admin`, `manager`, `accountant`, `staff`);
- `permissions_json` page grants;
- `stage_scope_enabled`, `allowed_stage_ids_json`, and `write_stage_ids_json`;
- `record_scope_enabled` and `record_permissions_json`;
- `is_active` and `auth_version` suspension/session revocation.

Suspending, resetting, or deleting a user also updates the Supabase identity
when it is linked. Passwords cannot be revealed because Auth passwords are not
recoverable; use the administrator reset flow.

## 6. Backups and restores

The Settings backup action (and `scripts/hdc_backup.py`) creates a Postgres
custom-format dump, adds the XLSX export and current drawing/photo objects,
writes a checksum manifest, and uploads the ZIP to `hdc-backups`. Verify,
download, prune, and restore operations use the same Storage adapter. Restore
requires the PostgreSQL client tools, is admin-only, and validates the dump
before replacing data. Always take a preflight backup and test a restore in a
non-production project first.

## 7. Security and operations

- Keep the service-role key server-side and rotate it if exposed. The anon key
  is publishable but is not a substitute for the service-role key.
- Use a direct Postgres connection with least privilege. Do not expose the
  database password through Supabase client-side code.
- Private Storage objects are read through signed URLs. Do not make the buckets
  public merely to make images work.
- Supabase Auth and direct Postgres are separate trust boundaries. Protect the
  app's admin routes and database connection as you would any ERP deployment.
- The generated SQL is a deployment artifact. Review it and test against a
  disposable Supabase project before touching production.

## 8. Checks

Regression tests run against a disposable PostgreSQL server (the optional
`pgserver` test dependency) or a dedicated `HDC_TEST_DATABASE_URL`, with fake
Supabase Auth/Storage HTTP transports — no real project is contacted:

```bash
PYTHONPATH=tests .venv/bin/python -m unittest discover -s tests -p 'test_*.py'
.venv/bin/python scripts/qa_inventory.py --output /tmp/hdc-inventory.json
.venv/bin/python scripts/audit_data_integrity.py --database-url "$SUPABASE_DB_URL"
.venv/bin/python -m compileall -q hdc scripts tests
```

Live verification still requires a real Supabase project for final cloud
connection, Auth, Storage, and `pg_dump`/`pg_restore` checks.
