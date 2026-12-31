# Fresh Start — Phase 0: Safety & Baseline

**Status: IN PROGRESS · Started 2026-12-28 · Parent document: `PRD_FRESH_START.md` (§10 Phase 0)**
**Decisions adopted (owner may override any time):** SPA frontend on one API · stay on Python/Flask · single money journal · module-by-module strangler cutover · tool-rental & estimation as later satellites · hosting re-decided after startup-writes are designed out.

Phase 0 changes **no application code and no data**. Its job: prove we can always get back, freeze the old app's shape, and measure today's operator speed so every later phase is judged against real numbers.

---

## 1. Safety checklist (do these, in order)

Existing machinery (unchanged by this phase): `scripts/hdc_backup.py` creates checksummed `.zip` archives in the private `hdc-backups` Storage bucket, verifies them immediately, prunes on a grandfather-father-son ladder, and takes automatic pre-flight snapshots before restores/wipes/deploys. See `BACKUPS.md` for the full manual. Phase 0 adds the missing piece: an **automated restore rehearsal**.

- [ ] **1. Nightly backup actually running.** Run `.venv/bin/python scripts/hdc_backup.py status` — must exit 0 (newest archive < 26 h by default). Schedule `create --prune` at 02:00 PKT if not already scheduled (BACKUPS.md §3).
- [ ] **2. One off-site copy taken** (3-2-1 rule, BACKUPS.md §5): `supabase storage cp --recursive ss://hdc-backups/ ./hdc-backups-offsite/` then sync encrypted off-site. The live DB and its backups currently share one Supabase project — project loss takes both.
- [ ] **3. Automated restore drill passes against a production copy:**
  ```bash
  SUPABASE_DB_URL='postgresql://…' \
      .venv/bin/python scripts/restore_drill.py \
      --target-url 'postgresql://…/hdc_restore_drill'
  ```
  The target database name must contain `drill`/`scratch`/`rehearsal`/`restore_test` (the script refuses anything else, and refuses the source). Exit 0 = every table's row count matched the source exactly. Save the JSON output (it includes the dump SHA-256) with the date. Repeat **weekly** during the transition; quarterly thereafter.
- [ ] **4. Human spot-check after the drill:** point a throwaway instance at the restored database, log in, open Dashboard + one Story, confirm numbers match production (BACKUPS.md §6 step 4).
- [ ] **5. Archive a full data export** (like the 29 Dec 2026 snapshot used for Phase 0 audit) as the migration starting point; record its date here: `Export archived: __________`.

*Mechanism proven in CI:* `tests/test_restore_drill.py` runs the same dump → restore → count-compare round trip against the app's full 95-table schema on a disposable PostgreSQL and asserts the guards refuse unsafe targets. The production run (step 3) is the owner's one command — it cannot be run from the sandbox, which has no production credentials.

## 2. Freeze rules (old app, from today until cutover)

1. **No new parallel systems.** No new tables/masters/registers duplicating an existing concept (the W1 disease). New needs go on the fresh-start roadmap or extend the existing system of record.
2. **No new startup writes.** Schema/data changes ship as reviewed migrations or Data-Health-style previewed repairs — never as boot-time healing (W5). Existing heals stay until their replacement phase, untouched.
3. **Data fixes only via Data Health** (Reports → Data Health): preview, approve, Void/Restore. No ad-hoc SQL fixes, no one-off scripts against production.
4. **Bug fixes still welcome** in the old app — small, tested, reviewed like PRs #63–#69. The freeze is on *shape*, not on correctness.
5. **One living document per topic.** New findings go into this file / the PRD / `PHASE0_HEALTH_REPORT.md` — no new root-level audit files (W13).

## 3. Baseline timings (operator-measured — fill in with a stopwatch)

**Protocol:** pick realistic test data (a scratch project so production isn't disturbed, or time real work). Run each task **3 times**, record seconds and any wrong-door detours. Median is the baseline. A second person with the stopwatch is ideal; alone is fine.

| # | Task (start → done) | Run 1 (s) | Run 2 (s) | Run 3 (s) | Median | Wrong doors / searches noticed |
|---|---|---|---|---|---|---|
| T1 | Create a new project + 3 stages + add 1 worker, ready for first PO | | | | | |
| T2 | Enter a PO (existing supplier & material, with project/stage) | | | | | |
| T3 | Receive a delivery against that PO (paper challan in hand) | | | | | |
| T4 | Enter a usage against the PO's scope | | | | | |
| T5 | Record a supplier payment settling part of what we owe them | | | | | |
| T6 | Record a client receipt against a project | | | | | |
| T7 | Find one specific record from ~6 months ago (given its PO number) and open its full history | | | | | |
| T8 | Answer from screens only: "How much of material X is unused at site Y?" and "How much do we owe supplier Z?" | | | | | |

**Desk estimates from code/audit (to be replaced by the timed runs):** money entry form = 32 fields (`_new_transaction_form.html`) across 3 mount points; 395 routes / 8 sidebar sections to navigate; 78 of 92 workers hidden from pickers; 5 person masters to choose from when paying a human. If the timed T1–T8 come out far from these estimates, record why — surprises here are signal.

**Phase-gate rule:** no fresh-start phase ships unless its tasks time **faster** than this baseline with zero wrong-door detours (PRD §10/§12).

## 4. Phase 0 exit criteria

- [ ] `hdc_backup.py status` green and nightly schedule confirmed
- [ ] One off-site backup copy exists
- [ ] `restore_drill.py` exit 0 against a production copy; JSON saved; human spot-check done
- [ ] Timing sheet above filled (medians recorded)
- [ ] Freeze rules acknowledged by everyone who commits code

*On exit, Phase 1 (Foundations: app shell, design system, `/api/v1` envelope, role presets, migrations) begins.*
