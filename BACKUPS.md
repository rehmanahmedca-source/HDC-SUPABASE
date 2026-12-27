# Backups

Short version: **a backup you have not restored is a hypothesis, not a
backup.** Everything below is aimed at making the other half automatic.

HDC is Supabase-only. Backups are PostgreSQL `pg_dump` archives stored in the
private Supabase Storage `hdc-backups` bucket — never on the app host's disk
(`HDC_INSTANCE_DIR` is scratch space used while an archive is built or
restored). Restore commands run `pg_restore`, so the PostgreSQL client tools
must be installed wherever backups are taken or restored.

---

## 1. What a backup actually contains

One checksummed `.zip` per point in time, uploaded to the `hdc-backups`
Storage bucket:

| Member | What it is | Needed to restore |
| --- | --- | --- |
| `hdc_erp.dump` | PostgreSQL custom-format dump (`pg_dump`) of the Supabase database | **yes** |
| `hdc_data_export.xlsx` | Every table as a sheet. Human-readable, deliberately *not* a restore source | no |
| `files/tool-images/…` | Tool photos copied out of the `hdc-tool-photos` bucket | no — but you will miss them |
| `files/stage_drawings/…` | Stage drawings copied out of the `hdc-stage-drawings` bucket | no — but you will miss them |
| `backup_manifest.json` | Schema version, kind, when it was taken, table/file counts, and a **SHA-256 of every member** | no — but it is what lets you *prove* the archive is intact |

The dump is validated before it is accepted: `_verify_extracted_backup`
requires `hdc_erp.dump` plus the manifest, checks every manifest checksum,
and runs `pg_restore --list` to prove the dump is readable and contains the
required tables. Archives that fail any step are rejected before the live
database is touched.

## 2. Making one

**By hand:** Settings → Backup → *Create Backup Now*, or the CLI:

```bash
SUPABASE_DB_URL='postgresql://...' \
    .venv/bin/python scripts/hdc_backup.py create --prune          # nightly
SUPABASE_DB_URL='postgresql://...' \
    .venv/bin/python scripts/hdc_backup.py create --no-xlsx --no-files --prune   # hourly, small
```

`--database-url` overrides `SUPABASE_DB_URL`; `--instance` overrides the
scratch directory. `create` writes the archive, uploads it to Storage, then
**verifies it immediately** and fails the run (exit 1) if the archive does not
check out. A backup job that cannot notice its own failure is worse than no
job.

## 3. Scheduling it

Point any scheduler (cron, PythonAnywhere scheduled task, CI cron) at the
nightly command above with `SUPABASE_DB_URL` and the Supabase API keys in its
environment. A daily run at a quiet hour (02:00 PKT is good — the night shift
is not entering data) plus `--prune` is the baseline.

Environment knobs:

| Variable | Default | Meaning |
| --- | --- | --- |
| `HDC_BACKUP_KEEP_RECENT` | `10` | always keep the newest N archives |
| `HDC_BACKUP_KEEP_DAILY` | `7` | then one per day |
| `HDC_BACKUP_KEEP_WEEKLY` | `4` | then one per week |
| `HDC_BACKUP_KEEP_MONTHLY` | `6` | then one per month |
| `HDC_BACKUP_MAX_BYTES` | `0` (off) | hard cap on total backup bytes in the bucket |
| `SUPABASE_BACKUPS_BUCKET` | `hdc-backups` | bucket the archives are stored in |

## 4. Retention: a ladder, not "the last ten clicks"

A flat "keep the newest 10" has a nasty failure mode: ten backups taken in
one afternoon while fixing a bug destroy *months* of history. Retention is
grandfather-father-son — the newest N outright, then one surviving archive
per day, per week, per month. `HDC_BACKUP_MAX_BYTES` adds a hard ceiling;
**the single newest archive is never deleted**, however small the cap.

The Settings → Cleanup button applies the same ladder.

## 5. Get one copy off Supabase

The `hdc-backups` bucket lives in the same Supabase project as the live
database. Project loss or compromise takes both. Target 3-2-1: **3** copies,
**2** kinds of media, **1** off-site.

```bash
# Download archives with the Supabase CLI or the Storage API, then sync them
# off-site (rclone / S3-compatible store / a laptop copy), encrypted at rest.
supabase storage cp --recursive ss://hdc-backups/ ./hdc-backups-offsite/
rclone sync ./hdc-backups-offsite remote:hdc-backups --bwlimit 2M
```

Encrypt off-site copies. A backup contains the entire financial ledger — it
is not a file to leave in a consumer Drive folder.

## 6. Prove it: verify and drill

```bash
.venv/bin/python scripts/hdc_backup.py verify supabase://hdc-backups/<archive>.zip
.venv/bin/python scripts/hdc_backup.py status        # freshness, exits 1 if stale
.venv/bin/python scripts/hdc_backup.py list
```

`status` is also the monitoring hook: exit 1 and `NEEDS ATTENTION` when no
backup exists or the newest is older than `--max-age-hours` (26 h default).
Point any uptime checker at it.

**Quarterly drill** — restore into a throwaway Supabase project or a local
disposable PostgreSQL, never into production:

1. Create the backup (Settings or CLI) and download the `.zip`.
2. `scripts/hdc_backup.py verify <archive>` on the downloaded copy.
3. Restore it against the throwaway database: Settings → Backup → *Restore*
   on an instance pointed at that database, or upload a bare `.dump` there.
   Restores are admin-only, validated with `pg_restore --list` first, and a
   preflight snapshot of the target is taken before anything is replaced.
4. Log in and check a few screens.

Fifteen minutes, and it is the difference between "we have backups" and "we
have restores".

## 7. Automatic safety snapshots

Before anything destructive, HDC takes its own archive — named
`hdc_preflight_<reason>_<timestamp>_<hex>.zip`, fast path (no workbook):

| Trigger | Reason slug |
| --- | --- |
| Restore (saved archive or upload) | `restore` |
| Wipe data | `wipe` |
| Deploy (`/deploy` webhook) | `deploy` |

These never block the operation they protect. If a snapshot fails you get a
loud warning and can decide, rather than being locked out of a restore
because the backup machinery is the thing that is broken.

The deploy snapshot is armed by `HDC_PRE_DEPLOY_BACKUP=1`, which
`wsgi_dispatch_snippet.py` sets via `os.environ.setdefault`. Set it to `0` to
turn it off.

## 8. What is *not* covered

- **The off-site copy.** See §5. This is the one remaining manual step. (For
  managed continuous protection, enable Supabase point-in-time recovery on
  the project.)
- **An audit trail.** Snapshots give disaster recovery, not replay. For money
  data, an append-only change log is the complement worth considering.
- **Concurrency.** Restores assume other workers are quiesced: stop the app
  (or drain it) before restoring into a live database.

## 9. Quick reference

```bash
.venv/bin/python scripts/hdc_backup.py create --prune                 # take one, then tidy
.venv/bin/python scripts/hdc_backup.py create --no-xlsx --no-files    # small and fast
.venv/bin/python scripts/hdc_backup.py list                           # what have we got
.venv/bin/python scripts/hdc_backup.py verify <archive> [<archive>…]  # is it restorable
.venv/bin/python scripts/hdc_backup.py status [--json] [--exit-zero]  # are we protected
.venv/bin/python scripts/hdc_backup.py prune --max-bytes 209715200    # cap at 200 MB
.venv/bin/python scripts/hdc_backup.py --database-url "$SUPABASE_DB_URL" status
```

Exit status is `0` on success and `1` on failure, so a scheduled task that
breaks shows up as a failed task instead of a silent gap in your history.

## 10. Tests

```bash
PYTHONPATH=tests .venv/bin/python -m unittest tests.test_backup_hardening  # this work
PYTHONPATH=tests .venv/bin/python -m unittest tests.test_recovery           # safety gates
```

Both run against a disposable PostgreSQL with fake Supabase Auth/Storage
transports — no real project is contacted. `test_backup_hardening.py` covers
archive contents, manifest checksums and tamper detection, unsafe archives,
the retention ladder and byte cap, pre-flight snapshots, the settings
screen, and the CLI. `test_recovery.py` pins the restore gates: corrupt,
wrong-extension, empty, and unsafe archives are rejected **before** live data
is touched, and a real Storage round-trip restores.
