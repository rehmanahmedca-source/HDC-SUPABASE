# HDC ERP on Supabase

This repository supports two explicit backends:

| Concern | Local development / tests | Full Supabase mode |
| --- | --- | --- |
| Business data | SQLite through Flask-SQLAlchemy | Supabase Postgres through the same SQLAlchemy models |
| Stage drawings | `hdc_instance/stage_drawings` | Private `hdc-stage-drawings` Storage bucket |
| Tool/serial photos | `static/hdc/tool-images` | Private `hdc-tool-photos` Storage bucket |
| Backup ZIPs | `hdc_instance/backups` | Private `hdc-backups` Storage bucket |
| Identity and password | Existing local Flask-Login/password hash | Supabase Auth (GoTrue) |
| HDC authorization | `hdc_user` role and permission columns | The same `hdc_user` row in Supabase Postgres |

**Supabase mode is enabled by `SUPABASE_DB_URL`.** If it is unset, the app keeps
its SQLite/filesystem/local-login behavior. An explicit `HDC_DB_PATH` or a
SQLAlchemy SQLite factory override also selects SQLite for isolated tests.
For an explicit rollout check, set `HDC_MODE=full_baas` (or `FULL_BAAS=1` /
`HDC_FULL_BAAS=1`); this requires a Postgres URL and fails closed if it is
missing rather than silently selecting SQLite.

## 1. What was converted

- All 95 ORM tables, including `hdc_runtime_flag`, are represented in
  `supabase/schema.sql`. Integer primary keys become Postgres `SERIAL` columns,
  dates/times become Postgres timestamp/date types, and money retains the
  existing float plus integer minor-unit mirror.
- Cyclic project/stage/estimation/subcontractor foreign keys are created after
  all tables. The 193 foreign-key blocks are named and guarded so running the
  generated script again does not duplicate them.
- `supabase/migrations/001_legacy_backfills.sql` contains portable replacements
  for the old SQLite `datetime()`/`printf()` backfills and partial indexes.
- `hdc_user` now has nullable `supabase_id` and `auth_email` columns. The old
  password columns remain for local mode and migrated-row auditing, but are not
  used for Supabase login.
- Drawings, tool photos, and backup archives use a server-side Supabase Storage
  adapter. Buckets are private; reads use short-lived signed URLs.
- Postgres backup archives use `pg_dump` custom format (`.dump`) inside the same
  ZIP/manifest format. SQLite backups remain `.db` snapshots in local mode.
- `scripts/migrate_sqlite_to_supabase.py` copies an existing SQLite database to
  an empty Supabase database in one transaction, including IDs and sequences.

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
   (`pg_dump` and `pg_restore`) in the app/deployment image. They are not needed
   for ordinary SQLite development. Supabase's dashboard backups remain a
   useful additional safety net.
4. In Supabase **Authentication → Providers**, enable **Email** authentication.
   Administrator-created users are confirmed by the app through the Admin API.

No Supabase project is required to run or test the SQLite fallback.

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

Do not run the old SQLite schema migration module against Postgres. The app
selects the PostgreSQL schema path automatically.

## 4. Configure the application

Copy `.env.example` to `.env` or set these variables in the deployment
environment. Do not put the service-role key in browser JavaScript, templates,
logs, or a public environment variable.

| Variable | Required in full mode | Purpose |
| --- | --- | --- |
| `SUPABASE_DB_URL` | Yes | Direct Supabase Postgres URL; enables Postgres mode |
| `HDC_MODE` | Optional | Set `full_baas` to require the full backend; `FULL_BAAS`/`HDC_FULL_BAAS` boolean aliases are also accepted |
| `SUPABASE_URL` | Yes | Supabase project URL for Auth and Storage HTTPS APIs |
| `SUPABASE_ANON_KEY` | Yes | Publishable anon key used for password/token API calls |
| `SUPABASE_SERVICE_ROLE_KEY` | Yes | Server-only Admin API and private Storage access |
| `SUPABASE_AUTH_EMAIL_DOMAIN` | No | Domain for username-derived Auth emails; default `hdc.local` |
| `SUPABASE_SIGNED_URL_EXPIRES` | No | Signed read URL lifetime in seconds; default `3600` |
| `SUPABASE_HTTP_TIMEOUT` | No | Supabase HTTP timeout; default `20` seconds |
| `SUPABASE_DRAWINGS_BUCKET` | No | Drawing bucket; default `hdc-stage-drawings` |
| `SUPABASE_TOOL_PHOTOS_BUCKET` | No | Photo bucket; default `hdc-tool-photos` |
| `SUPABASE_BACKUPS_BUCKET` | No | Backup bucket; default `hdc-backups` |

`SUPABASE_AUTH_ENABLED=0` and `SUPABASE_STORAGE_ENABLED=0` are deliberate
DB-only test/deployment overrides. In normal full mode they are not needed.
Missing Auth or Storage configuration fails closed instead of silently using a
local password or writing operator files to disk.

Set a strong `HDC_SECRET_KEY`; production also requires the existing production
secret/cookie settings. Start the app with the usual WSGI command after setting
the variables.

## 5. Migrate an existing SQLite database

The SQL schema and data copy are separate steps. Use a new/empty Supabase
database, not the database that is serving live traffic.

1. Apply `supabase/schema.sql` to the empty target.
2. Back up the SQLite source and confirm the target has no business rows.
3. Run the migration with explicit confirmation:

   ```bash
   export SUPABASE_DB_URL='postgresql://...'
   .venv/bin/python scripts/migrate_sqlite_to_supabase.py \
     --source /path/to/hdc_erp.db --yes
   ```

   Add `--files` to copy `hdc_instance/stage_drawings` and
   `static/hdc/tool-images` to Storage. Set `SUPABASE_URL`, the keys, and bucket
   variables first when using that option. The script refuses a non-empty
   target, preserves explicit IDs, resets Postgres sequences, and restores all
   dropped foreign-key constraints before commit. A failure rolls back the copy
   and constraint changes.

4. Migrate Auth identities separately. **Password hashes and the encrypted
   password vault are not copied into Supabase Auth.** For the bootstrap admin,
   set `HDC_BOOTSTRAP_ADMIN_PASSWORD` once while starting the app to create/link
   its identity. Other users can be created/reset from **Users** in the app, or
   created in Supabase Auth and linked by an administrator using their Auth UUID
   and email in `hdc_user.supabase_id` / `hdc_user.auth_email`.

For usernames without `@`, the default Auth email is
`username@hdc.local` (lowercased). Set `SUPABASE_AUTH_EMAIL_DOMAIN` to use a
different domain, or set `auth_email` explicitly on a migrated row. An username
that is already an email address is used as the Auth email directly.

## 6. Hybrid authorization model

Supabase Auth is the identity/session provider; it is not being asked to store
HDC's business permission model. After a successful password grant, the app
validates the access token with GoTrue, restores/refreshes the session, and loads
the matching local `hdc_user` row.

The local row continues to enforce:

- `role` (`admin`, `manager`, `accountant`, `staff`);
- `permissions_json` page grants;
- `stage_scope_enabled`, `allowed_stage_ids_json`, and `write_stage_ids_json`;
- `record_scope_enabled` and `record_permissions_json`;
- `is_active` and `auth_version` suspension/session revocation.

Suspending, resetting, or deleting a user also updates the Supabase identity
when it is linked. Password reveal is disabled in Supabase mode because Auth
passwords cannot be recovered; use the administrator reset flow.

## 7. Backups and restores

In full mode, the Settings backup action creates a Postgres custom-format dump,
adds the XLSX export and current drawing/photo objects, writes a checksum
manifest, and uploads the ZIP to `hdc-backups`. Verify, download, prune, and
restore operations use the same Storage adapter. Restore requires the PostgreSQL
client tools and is admin-only. Always take a preflight backup and test a restore
in a non-production project first.

## 8. Security and operations

- Keep the service-role key server-side and rotate it if exposed. The anon key
  is publishable but is not a substitute for the service-role key.
- Use a direct Postgres connection with least privilege. Do not expose the
  database password through Supabase client-side code.
- Private Storage objects are read through signed URLs. Do not make the buckets
  public merely to make images work.
- Supabase Auth and direct Postgres are separate trust boundaries. Protect the
  app's admin routes and database connection as you would any ERP deployment.
- The generated SQL and migration scripts are deployment artifacts. Review them
  and test against a disposable Supabase project before touching production.

## 9. Checks

```bash
# SQLite regression tests (no Supabase credentials needed)
PYTHONPATH=tests .venv/bin/python -m unittest \
  tests.test_tool_photos tests.test_backup_hardening \
  tests.test_user_permissions tests.test_password_viewing

# Python syntax check for the new integration modules
.venv/bin/python -m compileall -q hdc scripts
```

The integration adapters are designed for fake-transport/unit testing. A live
Supabase project is still required for final cloud connection, Auth, Storage,
and `pg_dump`/`pg_restore` verification.
