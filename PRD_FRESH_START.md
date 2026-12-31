# PRD — HDC ERP Fresh Start

**Product Requirements Document · Version 1.0 · 2026-12-28 · Status: Draft for owner approval**
**Prepared from:** a fresh audit of the current codebase (`main` @ `ae3312d`) + the Phase 0 production data snapshot (29 Dec 2026, 95 tables) + six phases of hands-on work in this app (PRs #63–#69).
**Companion docs:** `PHASE0_HEALTH_REPORT.md` (data truth), `BEGINNER_OPERATOR_FULL_CYCLE_GUIDE.md`, `HUMAN_E2E_AUDIT.md`.

> **How to read this document.** §2–§3 are the facts. §4–§5 list everything wrong or doubtful, with evidence. §6 is the most important section: your working day as a data-entry operator, step by step — eyes, hands, brain. §7–§10 are the fresh-start proposal. §13 lists the decisions only you can make. Nothing in this PRD changes any data or code by itself; it is the plan you asked for before any change.

---

## 1. Executive summary — my honest verdict

**Yes, there are a lot of problems — but the root problem is not that the app was built badly. It is that it was never built once, as one product. It grew as ~30 separate additions, and every addition brought its own small system for the same concepts.** The result: 95 database tables and 395 routes for a two-user construction business; the same money enterable through several doors; the same person existing in up to five masters; old systems never retired; and repairs applied as startup patches instead of corrections to the design.

Underneath that, there are genuinely strong bones worth carrying into a fresh start:

- The **money posting discipline** (idempotency keys, cash day-lock, balance guards, audit log) is battle-tested and correct.
- The **stock chain** PO → Delivery → Usage, with the supplier ledger, is the right model.
- The **Story engine, global search, Today page and listing pattern** (Phases 2–5) prove the target experience: sequence-first, nothing hidden.
- The **test suite** (108 test files, ~35,800 lines) is unusually strong for an app this size.

**Recommendation in one line:** *Fresh start the architecture and the operator experience — one door per job, one person, one money journal, one API style, one list pattern — but migrate strangler-style behind the working app, porting the proven rules, so your old data and daily work never stop.* A big-bang rewrite that throws away the posting rules and data would repeat the same mistakes, slower.

---

## 2. What the app is today (measured, not remembered)

| Fact | Count / value | Evidence |
|---|---|---|
| Database tables | **95** | `hdc/models/*.py` `__tablename__` census |
| Routes (`@app.route`) | **395** | `hdc/routes/**` census |
| `jsonify` call sites | **262** | scattered across route files |
| API dialects in use | **≥4** (`/hdc/api/…`, `/api/v2/…`, `/api/accounts/…`, page-local `…/api/…`) | route prefix census |
| Templates | **160** HTML files; 68 contain inline `<script>` | `templates/hdc/**` |
| Static JS files | 24 (core + per-page dialects) | `static/hdc/js/` |
| Route code | ~29,981 lines; largest file `purchase_v2.py` **3,194 lines** | `wc -l` |
| Service code | ~36,625 lines; largest `services/accounts.py` **4,872 lines** | `wc -l` |
| Money service modules | **4** competing homes: `accounts.py`, `cashflow_register.py`, `money_hub.py`, `transaction_entry.py` | `hdc/services/` |
| Test code | 108 files, ~35,816 lines | `tests/` |
| Root-level audit/report `.md` files | **30+** (`APP_REPORT.md`, `LABOUR_AUDIT.md`, `UI_ROOT_CAUSE_AUDIT.md`, …) | repo root |
| App users in production snapshot | **2** (1 admin, 1 manager) | Phase 0 report §2 |
| Stack | Python/Flask + Jinja + Bootstrap, PostgreSQL via Supabase, hand-rolled Supabase Auth over HTTPS + Flask-Login, deployed serverless (Vercel) with gunicorn in requirements | `requirements.txt`, `hdc/app.py` |

**The five business flows** (what the app really is): Projects & Stages · People (workers, subcontractors, office staff, parties) · Stock (order → deliver → use) · Money (receipts, payments, expenses, loans, advances) · Tools & rentals. Plus reports/prints everywhere.

---

## 3. What "wrong" means here

A practice is listed as **Wrong (W)** when it directly produces today's operator pain or data risk. **Doubtful (D)** means it is a smell that will produce pain later or makes every change slower/riskier. Severity: 🔴 high · 🟠 medium · 🟢 low.

### 4. Wrong practices

**W1 🔴 Parallel systems for the same concept — "two truths".**
Legacy `hdc_purchase`/`hdc_material` beside `_v2` tables (the old Materials Export read the empty legacy pair for years — Phase 5 had to patch it). A whole cash-flow register (`hdc_cash_flow_entry`, **0 rows** in production) built beside `hdc_account_txn` (**3,384 rows**). Four expense tables (`hdc_expense`, `hdc_office_expense`, `hdc_personal_expense`, `hdc_shared_expense`). Five person masters (`hdc_worker`, `hdc_subcontractor`, `hdc_office_staff`, `hdc_cash_flow_party`, `hdc_shared_party`) — the same human can exist three times, with three balances. `hdc_stage` beside `hdc_stage_definition` and a "stage library". Eight attendance-related tables (`hdc_attendance`, `_day`, `_mark`, subcontract ×3, office staff, `hdc_time_entry`). *Operator impact:* "I entered it — where did it go?" is usually "you entered it in the other system."

**W2 🔴 Many doors into the same money.**
The Record Money form alone is mounted in three places (money-center, new-transaction, cash-flow register), client receipts can also be booked from the Projects page, supplier payments from supplier pages, loans auto-created from categories — and if you settle a payable in the wrong door, the money **double-posts** (a known, warned-about trap: don't open a Loans-page loan for an already-booked payment). *Operator impact:* the brain must memorise which door is safe for which job. That is a design failure, not a training failure.

**W3 🔴 A person's identity is an account, not a person.**
1,042 live party money rows have empty `party_name` and no project link; who they paid is only knowable from the from/to **account** ("Drawer Cash" = which human?). Phase 0 §5. *Operator impact:* eyes must decode account nicknames; balances can't be honestly attributed.

**W4 🔴 Records hidden by default.**
Inactive workers (78 of 92) vanish from pickers; `planned` projects and `completed` stages vanish; subcontractors with unset `active_status` (28/28 legacy rows) vanished from every picker until Phase 4; permission-gated menus make whole pages invisible to the person who needs them; every list paginates (pre-Phase-5 without totals). *Operator impact:* "missing record" panic that is really a filter.

**W5 🔴 The app writes to the database when it starts.**
`hdc/extensions.py` runs schema-healing, backfills and cost-repricing on the request path (`_ensure_db_runtime_ready`, `_repair_stale_usage_costs_once`), guarded only per-process — on serverless that means per-instance, racy, and invisible. Deploys silently change numbers; bugs get patched at boot instead of fixed; first-load latency and failures hide here. *Operator impact:* numbers change "by themselves" (e.g. Al Riaz Plaza's Rs 787 mystery, explained only by a hunt).

**W6 🔴 Void exists, Restore mostly doesn't.**
Deliveries/usages/POs can be voided but (until Phase 6's Data Health) had no restore path in the purchase flows. The 23 Nov 2026 cleanup voided deliveries and left usages live → the 4 negative stock scopes (G1) that Phase 6 now has to repair. *Operator impact:* one-way doors create messed records that need forensic fixes.

**W7 🟠 God files and inverted layers.**
Routes file of 3,194 lines (`purchase_v2.py`), service file of 4,872 lines (`accounts.py`); business logic lives inside route handlers and templates; services import models directly and reach across domains. Every change risks unrelated breakage — which is why the test suite needs 35,800 lines just to hold still.

**W8 🟠 API anarchy.**
Four URL dialects, 262 ad-hoc `jsonify` sites, no shared response envelope (Phase 5's listing pattern is the first attempt), HTML form POSTs and JSON APIs duplicating the same operations (purchase flows exist as both `purchase_v2.py` pages and `api_purchase.py`). Any future frontend/mobile must be written four ways.

**W9 🟠 Auth machinery sized for an enterprise, used by two people.**
Hand-rolled Supabase Auth over raw HTTPS (no SDK), Flask-Login token validation, an access matrix in `extensions.py`, a second matrix in `core/route_access.py`, a 1,046-line `record_permissions.py`, per-user custom permission JSON… *Operator impact:* doors appear/disappear per user in ways nobody can explain at the desk (see W4).

**W10 🟠 Frontend accretion, no design system.**
160 templates; 68 carry their own inline scripts; per-page JS dialects (`accounts_workspace.js`, `purchase_delivery.js`, …); the sidebar is generated from a Python data file plus three JS behaviours; one money form has **32 fields**. Every page solves the same problems (tables, pickers, dialogs) slightly differently, so nothing is ever learned by the hands.

**W11 🟠 Money stored two ways, totals that drift.**
Purchase/usage amounts are floats (`unit_price`, `total_amount`, `cost` are `Float`) while account transactions carry both `amount` **and** `amount_minor`. Usage cost is a snapshot that drifts from the PO rate (5 stale usages, net −Rs 6,702 in Phase 0) — patched by startup heals (W5) instead of being impossible by construction. Supplier credits exceed debits by Rs 9.14 lakh of advances with no page that explains it in one place.

**W12 🟠 Statuses are free-text strings with case/space variants.**
Code must defend with `str(p.status).lower() in ('active', 'planned', 'active ')` — including a trailing-space variant. `Active` vs `completed` vs `planned` casings coexist. Filters silently miss rows (feeds W4).

**W13 🟠 Knowledge fragmented into 30+ root audit documents.**
Each feature/phases produced its own report (`APP_REPORT`, `LABOUR_AUDIT`, `UI_ROOT_CAUSE_AUDIT`, `CSS_UI_AUDIT`…) instead of one living document. Reports contradict each other over time; onboarding means archaeology. (This PRD should be the last one-off; see §10, documentation rule.)

**W14 🟢 Side modules as big as the core.**
Tool rental alone is ~9,000 route lines across 8 files — larger than projects+workers combined — yet estimation, tools and rentals share tables/patterns with the core money/stock systems. Focus and risk are inverted.

### 5. Doubtful practices (smells that become tomorrow's W-list)

- **D1 🟠 Hand-rolled auth protocol client** (direct HTTPS to Supabase Auth): token refresh/expiry edges are home-made (`_access_token_expiry`, transient-error retries). Prefer a maintained SDK or a boring cookie session.
- **D2 🟠 Dual money representation** (`amount` float + `amount_minor` int on the same row): two columns that can disagree; pick minor units only.
- **D3 🟠 Stringly-typed everything:** statuses, entry types, `reference_type`s as free strings across hundreds of sites; no DB-level allowed values.
- **D4 🟢 Print templates as the printing/reporting strategy** (`*_print.html` multiplying per register): printing should be one report renderer over story-shaped data.
- **D5 🟢 Date handling scattered** through PKT helper copies (`_pkt_today` imported from many places): timezone truth should live in one tested utility (it mostly does — but copies keep appearing).
- **D6 🟢 Idempotency/audit only where money was hurt before:** posting paths have keys and logs; many master-data writes don't. Consistency should be the platform default, not per-feature effort.
- **D7 🟢 Location of "core" logic in `extensions.py`:** the framework file also holds access matrices, nav globals, healing and CSRF — five jobs in the file every import touches.
- **D8 🟢 Requirements/Git hygiene:** `pgserver` (test-only) ships in production requirements; long-lived feature branches per phase; 30-doc root (W13).

---

## 6. The operator's day — eyes, hands, brain

*You asked where work starts. It starts earlier than the first form: it starts with "which door, which system, which search, which person-record am I in today?" Here is the full flow as your hands and brain currently live it.*

### Step 0 — Login and "where do I start?" 👀🧠
**Eyes:** an 8-section sidebar (Overview, Projects & Estimation, Workforce, Costs & Overheads, Materials & Tools, Accounts, Parties, Administration…) with 30+ links, some missing per your permissions. **Brain:** recall which section owns today's job; remember that receipts also live behind Projects; remember Money Center vs Cash Flow vs New Transaction. **Hands:** hunt, backtrack. *Until Phase 4 there was no "what happened today / needs attention" front door at all; Today page fixed the top of the morning, but the sidebar still opens thirty doors.*

### Step 1 — New project 👀🖐️🧠
Form is light (8 fields) — the **brain cost is after**: status `planned` makes the project invisible in pickers ("I created it, why can't I select it?"); project codes are free-text conventions nobody enforces; nothing yet reminds you to add stages, team, or budget. Creation is a dead end, not the start of a guided setup.

### Step 2 — Stages 👀🖐️🧠
A separate 13-field form per stage, plus a stage library/`stage_definition` concept beside it (W1). **Brain:** which stages does this project template need? Copying means retyping. **Hands:** create-stage, save, create-stage, save… **Eyes:** "Active" vs "completed" stage casing (W12).

### Step 3 — People: workers, subcontractors, staff 👀🖐️🧠
**The same human** may need records in Workers (daily wage), Subcontractors (contract), Office Staff (salary), Parties (loans/advances) — five masters (W1). Rates live in rate-history tables; attendance lives in up to eight tables across timekeeping/subcontract/office modules. Inactive people vanish from pickers (W4) — 78/92 workers are inactive in the snapshot, so pickers are mostly empty and "missing worker" is a weekly feeling. **Brain:** which record do I pay this human from today? The wrong answer double-pays (W2).

### Step 4 — Suppliers & materials 👀🖐️🧠
Material hierarchy (category → classification → subcategory) beside a flat V2 list; suppliers with categories and "supplier sites". **Hands:** dropdown hunting; creating a master mid-entry means leaving the form (historically) and losing your place. **Eyes:** two material systems (W1) — picking from the wrong one produced years of "empty report" (legacy export).

### Step 5 — Purchase order 👀🖐️🧠
**Brain (heavy):** before touching the keyboard you must pre-decide project + stage scope (mandatory since PR #60), supplier, material, rate, challan — the form punishes late decisions. **Hands:** a long form; quantity × rate mental maths; challan number typed from paper. **Eyes:** totals that must be sanity-checked by eye because stored floats (W11) hide rounding. A PO with no delivery yet (24 in snapshot, Rs 17.1 lakh) sits in registers with no "still waiting" queue until the Today page (Phase 4).

### Step 6 — Delivery at site 👀🖐️🧠
**Eyes:** compare paper challan ↔ PO ↔ form — three-way matching by eye. **Brain:** deliveries must land in the PO's bound scope; over-delivery and wrong-material are blocked by rules you only learn by being refused. **Hands:** re-select supplier/material/project/stage again (chain pre-fill is recent and partial). Voiding a delivery here once created G1's negative scopes (W6).

### Step 7 — Usage (material consumed) 👀🖐️🧠
Same re-selection burden. **Brain:** the cost stored is a snapshot that later PO-rate edits silently supersede — the startup heal (W5) fixed numbers behind your back, which *feels* like data changing by itself. **Eyes:** stock balances per scope must be assembled mentally from delivered − used across pages.

### Step 8 — Money out/in 👀🖐️🧠 (the highest brain load in the app)
Supplier payment, client receipt, expense, worker wage, subcontractor payment, loan taken/given, advance — **five-plus doors, one shared form, different settlement semantics per door** (W2). The form itself has 32 fields (W10). **Brain rules that must never be forgotten:** don't settle a payable and also pay cash or you double-pay; a loan category auto-creates a loan but repayment needs an existing one; supplier payments are per-supplier and can never honestly belong to one project (Phase 0 G3) — yet every instinct says "assign it to the project." **Hands:** switches between Money Center, supplier page, worker page, project page for the same morning's entries.

### Step 9 — Reports & month-end 👀🧠
**Eyes:** the same truth in many shapes — registers, prints, supplier×project statement, stories (now), exports (one of which was silently empty for years, W1). Purchased ≠ Delivered ≠ Used ≠ Paid, and until the Story/Today work nobody showed the *sequence* that explains the gaps (unused stock + rate changes + advances). Month-end becomes detective work.

**Summary of the operator tax:** every step charges re-orientation (which system/door/person-record?), re-selection (same supplier/material/scope typed again), and memory (rules that live only in your head). The fixes in Phases 3–6 (search, stories, Today, listing pattern, Data Health) each refunded one part of that tax. The fresh start in §7–§10 refunds all of it by design.

---

## 7. Fresh-start definition — the product we intend to build

### 7.1 Principles (non-negotiable, carried from the golden rules)
1. **One door per job.** Every job (order, receive, use, pay, receive money) has exactly one door, reachable from anywhere.
2. **One person, one record.** A human has one master record with roles (worker / subcontractor / staff / party) and one running balance story.
3. **One money journal.** All money movement is one append-only journal with entry kinds; subledgers (supplier, worker, loan…) are views, never separate systems.
4. **Nothing hidden.** Every list shows totals + "Showing 1–25 of N"; filters always visible with counts; voided/closed/inactive are one click away, labelled.
5. **Sequence is the UI.** Every entity has a Story (its events in order); pages agree because they read the same events.
6. **Chain pre-fill.** Each step starts from the previous record (PO → its delivery → its usage; person → their payment) — the operator confirms, rarely retypes.
7. **Void/Restore symmetry.** Every reversible action can be undone the same way; nothing hard-deletes.
8. **No writes on startup.** Schema changes ship as migrations; data fixes ship as previewed, approved repairs (Data Health pattern). The app never changes numbers unasked.
9. **Boring technology, one API style, one list pattern, one design system.** New screens are assembled from proven parts (Phase 5 listing pattern generalised), not invented.
10. **Operator time is the metric.** Every phase ships with timed operator tasks (§12); a feature that slows the desk does not ship.

### 7.2 Target operator journey (the fresh-start flow)
**Morning:** open app → **Today** ("what happened, what needs me") → act from the queue.
**New project (one sitting, guided):** Project → Stages (pick a template or blank set, edit inline) → Team (add/search people once; assign roles later) → done, with a checklist card on the project page ("stages 6 · team 12 · first PO?").
**Daily stock flow:** Search or scan → PO (context pinned: current project/stage remembered) → **Receive** (opens pre-filled from PO; challan photo/scan optional) → **Use** (pre-filled from stock scope; warns *before* saving if it would go negative — prevention replacing Phase 6 repair).
**Money:** one **Record money** door everywhere; kind-first form (≤8 visible fields, rest progressive); settlement suggestions inline ("this supplier has Rs X to pay — settle it?"); impossible double-posts structurally excluded.
**People:** one Person page = their Story (attendance, advances, wages, loans, payments) with role tabs; payments post into the same journal.
**Month-end:** Stories + one reconciliation view that *explains* gaps (unused stock, rate changes, advances) instead of hiding them; exports generated from the same events.

### 7.3 Information architecture (target)
Five areas only: **Today · Projects · People · Stock · Money** (+ Settings/Admin). Everything else is found by global search or by following Story links. The 30-link sidebar retires.

---

## 8. Target architecture

### 8.1 Frontend
- **Decision (see §13 Q1):** one-page application shell (no page reloads mid-entry; keyboard-first forms; pickers are search-first combos with inline-create) consuming the single API (§8.3). Rationale: entry speed and chain pre-fill need client state; 160 near-duplicate Jinja templates (W10) are the cost being paid today. Server-rendered alternative (disciplined Jinja + one design system) is viable and cheaper — the PRD's patterns (one door, chain pre-fill, list honesty) matter more than the rendering choice; decide once, then standardise without exceptions.
- One component library: data table (with totals/showing-text/pills), form fields, money input (minor units, Rs formatting), person/project/material pickers, story timeline, confirm dialog. No per-page JS dialects, no inline scripts in templates.
- Site-office realities: works on low-end laptops and slow links; forms autosave drafts locally; print = one renderer fed by Story data (retires `*_print.html` sprawl, D4).

### 8.2 Backend
- **Layered, boring:** HTTP handlers thin → domain services (pure rules, no request objects) → repositories/models. No logic in routes/templates (fixes W7).
- **One journal core:** `journal_entries` (append-only; kinds: receipt, payment, expense, advance, loan_*, settlement…) with lines; supplier/worker/loan balances are projections — Story/Today materialise from the same events (fixes W1/W2/W3/W11).
- **One person model:** `persons` + role assignments + rate history; attendance is events on the person/project (retires 5 masters + 8 attendance tables).
- **Money exactly:** integer minor units everywhere (paise); floats banned from money columns (fixes W11/D2).
- **Enumerations in the DB** for statuses/kinds (fixes W12/D3); timezone/date logic in one utility (D5).
- **Migrations as code** (Alembic-style) run at deploy — never at request time (fixes W5). Data repairs run through the Data Health preview/approve pattern only.
- **Platform defaults:** idempotency keys + audit log on *every* write (D6), optimistic locking on masters, structured errors.

### 8.3 API (single style, replacing the four dialects — W8)
- One base: `/api/v1/…`. One envelope for all responses: `{ ok, data, meta: { total, page, per_page, pages, showing_text }, error: { code, message } }` (generalises Phase 5 `listing.py`).
- One list pattern: `?q=` search (escaped, multi-field), `?page=&per_page=` (clamped), filters explicit with counts. HTML pages become *consumers* of this API, never parallel implementations.
- Errors are codes + operator-readable messages; unknown ids return JSON 404s (Phase 5 story-API shape becomes the house style).
- Auth: one boring session/cookie (or maintained SDK) + role presets (Admin / Operator / Viewer; optional Accountant) — retires the access-matrix machinery (W9/D1). Permissions attach to the five areas, not 395 routes.

### 8.4 Data model (target sketch — entities, not tables yet)
`Person · RoleAssignment · Project · Stage · Supplier(=Person/Org) · Material · PurchaseOrder · Delivery · Usage · StockScope(projection) · JournalEntry · JournalLine · LoanAgreement(projection of journal) · Tool((in/out)) · Attachment · AuditEvent`. Target ≈ **20–25 core tables** vs today's 95 — the reduction *is* the simplification (projections/views instead of parallel stored systems).

### 8.5 Infrastructure & ops
One deploy target that matches the architecture (no startup writes → serverless becomes safe, or a small container host); scheduled backups + **tested restore**; health endpoint + log/metric basics; secrets via env only; production-dependency hygiene (test-only packages out of prod requirements, D8).

---

## 9. Keep / Merge / Retire

| Verdict | Items |
|---|---|
| **Keep & port** (proven rules) | Money posting discipline (idempotency, day-lock, balance guard, audit); PO→Delivery→Usage chain rules (scope binding, over-delivery/mismatch guards); supplier ledger semantics; Story engine concept + event shape; global search; Today attention queries; listing pattern; Data Health preview/approve pattern; the test *discipline* (rewrite tests against new contracts, keep scenarios) |
| **Merge into one** | 5 person masters → Person; 8 attendance tables → person events; 4 expense systems → journal kinds; 4 money route dialects → one door; legacy+V2 materials/purchases → one stock chain; stage + stage_definition → Stage with templates; cash_flow_entry register → journal (it has 0 rows: retire outright) |
| **Retire** | Startup self-heals/backfills (→ migrations + Data Health); access-matrix machinery (→ role presets); 30 root audit docs (archive; this PRD + Phase 0 report become the living pair); per-page print templates; inline-script templates; dual amount/amount_minor |

---

## 10. Phased development plan (strangler-style — the old app keeps working throughout)

> Rule for every phase: old app stays live and bookable until its replacement is proven; new modules are introduced behind the same URLs or a `/v2` door; **no phase changes a number silently**; each phase ends with timed operator tests (§12) and a reconciliation check.

**Phase 0 — Safety & baseline (before any new code).** Verified backup + restore drill; full export archived; baseline timings (create project+stages, enter PO/delivery/usage/payment, find-a-record, month-end questions); freeze on new parallel systems in the old app. *Exit:* restore proven; baseline sheet signed off.

**Phase 1 — Foundations.** New app shell + design system (table/form/picker/dialog/story components); auth with role presets; migration tooling; `/api/v1` envelope + listing pattern; health/logging; CI running the ported scenario tests. *Acceptance:* a demo list+form+picker built only from components; API contract tests green.

**Phase 2 — Masters (one-time setup done right).** Person (single master, roles, inline-create), Project + Stage wizard (templates, team assignment), Supplier, Material (one hierarchy, categories as tags). *Acceptance:* operator sets up a project with stages+team in one sitting, timed faster than baseline; creating a person once serves every later flow.

**Phase 3 — Stock chain.** PO → Delivery → Usage with chain pre-fill, scope inferred (not re-typed), negative-stock *prevention* with override reason, challan capture, stock balances as projections. *Acceptance:* timed PO→delivery→usage beats baseline; G1-style negatives are structurally impossible without an explicit, logged override.

**Phase 4 — Money (one door).** Journal + Record Money (kind-first, ≤8 primary fields), settlements suggested inline, supplier/client/worker/subcontractor/loan flows as journal kinds, day-lock + idempotency ported. *Acceptance:* double-posting scenarios from W2 are unrepresentable; timed payment entry beats baseline; balances reconcile to old app to the rupee on parallel-run data.

**Phase 5 — Story layer.** Stories for project/person/supplier/account/PO-chain, global search, Today queue — all reading journal/stock events. *Acceptance:* every Phase 3–4 screen's numbers trace to a story; "where is this record?" answered by search in <10 seconds in timed tests.

**Phase 6 — Reports & parity.** Reconciliation view (explains Purchased/Delivered/Used/Paid gaps), statements, exports (CSV/XLSX from events), one print renderer. Parity checklist against old reports signed item-by-item.

**Phase 7 — Migration & cutover.** ETL from old tables with a **reconciliation report** (totals before/after per account/project/supplier) presented for approval group-by-group (Data Health pattern); parallel-run month; operator training on the timed flows; cutover; old app read-only, then archived. *Rollback:* old app remains bookable until cutover criteria met.

**Phase 8 — Decommission & care.** Archive old codebase/data export, delete startup heals with the old app, hypercare list, quarterly Data-Health-style review becomes routine.

*Tool rental & estimation:* treat as satellite modules re-platformed after Phase 4 (same journal/pickers), or keep on old app if rarely used — **owner decision Q5 (§13)**. They must not block the core cutover.

---

## 11. Migration & data-safety rules (the golden rules, restated for the fresh start)

1. Old data stays: every live record migrates or is explicitly void-mapped — nothing vanishes (the Phase 0 counts are the migration checklist).
2. No number changes silently: ETL emits before/after reconciliation; differences are explained (unused stock, rate snapshots → reprice policy decided per group, approved).
3. Preview + approval per group, Void/Restore only — exactly the Data Health pattern proven in Phase 6.
4. Supplier payments stay per-supplier (never guess-assigned to projects — Phase 0 G3 becomes a designed feature: "unattributed by design", visible in Supplier Story).
5. Parallel-run at least one month-end before cutover.

## 12. Success metrics (measured in Phase 0, judged every phase)

- Minutes & clicks: new project+stages+team; PO entry; delivery entry; usage entry; one money entry; find-a-specific-record.
- "Where is my record?" incidents reported by operator → target **zero**.
- Month-end reconciliation time; unexplained-difference count → target **zero unexplained**.
- Negative-stock occurrences → target **zero without logged override**.
- Page/API budgets: lists <1s at 10k records; form submit <1s on office broadband.

## 13. Decisions needed from the owner

- **Q1 Frontend:** SPA vs disciplined server-rendered (recommendation: SPA shell on the single API — decide once).
- **Q2 Stack:** stay on Python/Flask (recommendation: yes — team knowledge + ported rules) vs change language (only if a maintainer demands it).
- **Q3 Journal boldness:** full single-journal core (recommendation: yes, phased in Phase 4) vs keep subledger tables with a unified door.
- **Q4 Cutover style:** module-by-module strangler (recommendation) vs one flag-day per area after parallel-run.
- **Q5 Scope satellites:** tool rental & estimation in the fresh start, later, or leave on old app?
- **Q6 Hosting:** container host vs serverless (either works once startup writes are gone).

## 14. Risks of a fresh start — stated honestly

- **Freeze risk:** building the new while the old must run daily. Mitigation: strangler phases are independently useful (Phase 1–2 patterns can land in the old app too).
- **Rule regression:** the posting/stock rules encode years of money mistakes. Mitigation: §9 "keep & port" + scenario tests rewritten *before* each module.
- **Retraining:** habits change. Mitigation: chain pre-fill and one-door design reduce retraining; timed tests with the real operator gate each phase.
- **Dual-running cost:** time-boxed by Phase 7 criteria; old app is feature-frozen from Phase 0.

---

## Appendix A — Evidence index
Counts: §2 table. Key files: `hdc/extensions.py` (startup heals, access matrix), `hdc/core/navigation.py` (sidebar data), `hdc/routes/purchase_v2.py` (3,194 lines), `hdc/services/accounts.py` (4,872), `hdc/services/record_permissions.py` (1,046), `hdc/services/story.py` (Story engine), `hdc/services/listing.py` (Phase 5 pattern), `hdc/services/data_health.py` (Phase 6 repairs), `templates/hdc/accounts/_new_transaction_form.html` (32 fields), `PHASE0_HEALTH_REPORT.md` (data snapshot facts cited: 0-row legacy/cash-flow register, 1,042 party rows, 78/92 inactive workers, 4 negative scopes, Rs 9.14L supplier advance).

## Appendix B — Current inventory by area (routes)
Accounts 56 · Tool rental 48 · Purchases 42 · `/hdc/api` 33 · `/api/v2` 20 · Office 19 · Subcontractors 17 · Projects 17 · `/api/accounts` 15 · Workers 13 · Stages 13 · Reports 9 · Payroll/Timekeeping/Parties/Expenses/Data-Health ≈ 20. Total 395.

## Appendix C — Glossary
**PO** purchase order · **Challan** supplier delivery note number · **Scope** PO+project+stage slice of stock · **Story** an entity's events in sequence (Phases 1–3) · **Journal** the single append-only money record proposed in §8.2 · **Strangler** replacing a system module-by-module while the old one keeps running.

*End of PRD v1.0 — no code or data was changed to produce this document. Next step: your decisions on §13, then Phase 0 of the fresh-start plan.*
