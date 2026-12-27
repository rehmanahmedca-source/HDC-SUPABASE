# Deploying HDC ERP on Vercel

HDC is ready to run on Vercel's Python serverless runtime. The database,
Auth, and file storage all live in Supabase — Vercel only runs the Flask
app (`api/index.py` → `wsgi.py`), so there is no server to maintain.

## 1. Supabase project (one-time)

1. Create the project (or use an existing one).
2. **SQL Editor** → run `supabase/storage.sql` (the 3 private buckets).
   *Optional:* run `supabase/schema.sql` too — the app creates/heals all
   tables, indexes, and RLS at first boot either way.
3. **Authentication → Providers** → enable **Email**.
4. Copy these four values (Project Settings → **API** / **Database**):
   - `SUPABASE_DB_URL` — direct connection string, port **5432**
     (or the **session-mode** pooler on port 5432; avoid transaction
     pooling on 6543 — bootstrap uses a session-level advisory lock)
   - `SUPABASE_URL`
   - `SUPABASE_ANON_KEY`
   - `SUPABASE_SERVICE_ROLE_KEY`

## 2. Vercel project

Import the GitHub repo in Vercel (**Add New → Project**). No build
settings are needed:

- `vercel.json` rewrites `/hdc_static/*` to the CDN (`static/hdc/`) and
  everything else to the Python function in `api/index.py`
- `.python-version` pins Python 3.11; dependencies come from
  `requirements.txt`; `.vercelignore` keeps the bundle lean

Environment variables (Project → Settings → Environment Variables,
Production + Preview):

| Variable | Required | Notes |
| --- | --- | --- |
| `SUPABASE_DB_URL` | ✅ | Step 1 above |
| `SUPABASE_URL` | ✅ | |
| `SUPABASE_ANON_KEY` | ✅ | |
| `SUPABASE_SERVICE_ROLE_KEY` | ✅ | Server-only; never expose to the browser |
| `HDC_ENV` | recommended | Set `prod` (Secure cookies) |
| `HDC_SECRET_KEY` | optional | On Vercel, when unset, a stable secret is derived from the service-role key. Set it explicitly to decouple session signing from API-key rotation |
| `HDC_BOOTSTRAP_ADMIN_PASSWORD` | first deploy only | If unset, a strong password is generated and printed in the function logs at first boot — copy it from **Deployments → Functions logs**, sign in, change it, then remove the variable |

Deploy. First boot creates the 95 tables and the `admin` user; check
`/healthz` for a 200, then sign in at `/hdc/login`.

## 3. Serverless adaptations already built in

Detected automatically when Vercel sets `VERCEL=1`:

- **Scratch dir** defaults to `/tmp/hdc_instance` (the only writable
  path; nothing persistent is stored there)
- **Session secret** derived deterministically from the Supabase keys
  (no writable filesystem needed; stable across instances)
- **Connections**: SQLAlchemy `NullPool` — no connection pooling across
  invocations, so a fleet of functions can’t exhaust Supabase’s pool
- **Static files** served by the Vercel CDN via rewrite; templates and
  static assets bundled into the function by `includeFiles`
- Function `maxDuration` is 60 s (raise it on Pro/Enterprise if heavy
  reports need longer)

## 4. Known limits on Vercel

- **In-app Backup/Restore needs `pg_dump`/`pg_restore`**, which
  serverless functions don’t have. The Settings backup actions fail
  with a clear message; run `scripts/hdc_backup.py` from any machine
  with `postgresql-client` installed, or enable **Supabase point-in-time
  recovery** for the database. (Pre-deploy safety snapshots are
  best-effort and simply warn.)
- **Request size**: Vercel caps function request bodies (~4.5 MB).
  Tool-photo uploads above that fail at the platform before reaching
  the app’s own 12 MB check — compress/resize large photos, or upload
  through a desktop instance.
- **Filesystem**: nothing written by the app persists between
  invocations except in Supabase (Postgres + Storage) — by design.

## 5. Updating

Push to `main` (or redeploy from the dashboard). Schema changes are
additive and self-healing at boot; regenerate `supabase/schema.sql`
only if you want the SQL-editor artifact in sync (see `SUPABASE.md`).
