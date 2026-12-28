# Client QR Code Portal — Architecture & Implementation Plan

## 1. Goal
Give each construction **Project** a printable / shareable **QR code** for the project owner (client). When the client scans it on their phone, they land on a **Cloudflare Worker** URL (hiding the internal Vercel ERP URL) that fetches safe, read-only project status data from this app and displays:

- **Project Overview & Status** (code, name, location, status, timeline)
- **Financial Summary** (contract total, paid amount, remaining balance, % paid)
- **Payment History** (non-void owner payments only)
- **Work Status / Stages** (stage names, status, % progress, timeline)
- **Optional — Materials Delivered / Used** (item name, quantity, unit, date — **no supplier prices**)
- **Optional — Workforce Attendance Summary** (date & headcount by trade — **no worker names/phones/wages**)

---

## 2. Why Put a Cloudflare Worker in Front?
1. **Hides the ERP URL** — Clients only ever see a branded domain (e.g. `https://status.yourdomain.com/p/<share_token>`), never `hdc-veri.vercel.app`.
2. **Double-locked API** — The ERP exposes one read-only JSON endpoint protected by a shared secret header (`X-Portal-Key`). Even if someone discovers the Vercel URL, requests without the valid key get `401 Unauthorized`.
3. **Edge caching** — Cloudflare caches each project's JSON/HTML for 30–60 seconds, keeping Supabase & Vercel usage tiny even when multiple stakeholders scan at once.
4. **Rate limiting & bot protection** — Handled at the Cloudflare edge for free.

```
[Client Phone]
     │  scans QR -> https://status.yourdomain.com/p/<share_token>
     ▼
[Cloudflare Worker]
     │  GET https://<VERCEL_ORIGIN>/hdc/api/public/project/<share_token>
     │  Header: X-Portal-Key: <PORTAL_API_KEY>
     ▼
[HDC ERP (Flask on Vercel)]
     │  verifies X-Portal-Key, looks up hdc_project.share_token, checks share_enabled
     │  returns sanitized JSON (no costs, margins, wages, or internal IDs)
     ▼
[Cloudflare Worker]
     └─ renders clean, mobile-first HTML status page (cached 30–60s)
```

---

## 3. Existing Codebase Mapping
Everything needed for the client portal already exists in the database:

| Section | Source Model / Table | Safe Fields to Expose | Fields to **EXCLUDE** |
|---|---|---|---|
| **Project Header** | `Project` (`hdc_project`) in `hdc/models/projects.py` | `project_code`, `name`, `client`, `location`, `status`, `start_date`, `planned_start`, `planned_end`, `total_constructed_sqft`, `contract_type` | `id`, `client_party_id`, `budget_total`, `total_cost`, `total_expense_cost`, `total_tip_expense`, `total_labour_cost`, `total_material_cost`, `total_subcontract_cost`, `gross_margin`, `net_profit` |
| **Contract & Balance** | `Project` properties (`owner_contract_value`, `total_received`, `remaining_receivable`) | `contract_total`, `paid_total`, `balance_due`, `paid_percent` | Any internal cash/bank account IDs or balances |
| **Payment History** | `OwnerPayment` (`hdc_owner_payment`) in `hdc/models/accounts.py` | `date`, `amount`, payment method/reference/remarks (filtered `is_void = False`) | `is_void`, `void_reason`, internal account ledger pointers |
| **Work Stages** | `Stage` (`hdc_stage`) in `hdc/models/projects.py` | `name`, `status`, `progress`, `start_date`, `end_date` | `estimated_cost`, `assigned_subcontractor_id`, subcontractor cost/rate fields |
| **Materials (Optional)** | `UsageLogV2` / `MaterialUsage` / `MaterialV2` in `hdc/models/materials.py` | Material `name`, `unit`, `qty`, `used_at` (non-void only) | `unit_price`, `cost`, `rate`, `total`, `supplier_id`, supplier phone/email |
| **Workforce (Optional)** | `Attendance` + `TimeEntry` + `Worker` in `hdc/models/workforce.py` | Daily date + aggregate count by `role_type` (e.g. `{"Mason": 4, "Helper": 6}`) | Worker `name`, `worker_code`, `base_daily_wage`, `hourly_rate`, `rate_per_sqft`, `total_wage`, `LabourLedger`, tips, advances |

> **Important Note on `UsageLogV2` vs `MaterialUsage`:** `Project.total_material_cost` sums both legacy `Purchase` and `UsageLogV2` (where `is_void == False`). If Materials are enabled for the client view, aggregate **quantities only** from both active `UsageLogV2` and legacy `MaterialUsage` (excluding voided rows) so numbers stay consistent without leaking prices.

> **Important Note on `Attendance` vs `TimeEntry`:** `Project.total_labour_cost` already avoids double-counting migrated attendance rows by excluding `Attendance` rows that have a linked `TimeEntry`. Use the same deduplication rule when computing daily headcount by `role_type`.

---

## 4. Database Changes (Minimal, Additive)
Add nullable/defaulted columns to `hdc_project` (matching the repo's additive schema convention in `hdc/core/postgres.py`):

| Column | Type | Default | Purpose |
|---|---|---|---|
| `share_token` | `VARCHAR(48)` UNIQUE INDEX | `NULL` | Cryptographically random URL-safe token (`secrets.token_urlsafe(24)`) |
| `share_enabled` | `BOOLEAN` | `FALSE` | Master on/off switch for this project's QR portal |
| `share_show_materials` | `BOOLEAN` | `FALSE` | Per-project toggle to include delivered/used material quantities |
| `share_show_workforce` | `BOOLEAN` | `FALSE` | Per-project toggle to include daily workforce headcount by trade |

No existing tables or routes are modified destructively.

---

## 5. Environment Variables
### On Vercel (Production)
- `PORTAL_API_KEY` — long random secret shared with the Cloudflare Worker (required for `/hdc/api/public/*`)
- `CLIENT_PORTAL_URL` — base URL of the Cloudflare Worker (e.g. `https://status.yourdomain.com`) used when rendering the QR code in the ERP admin UI

### On Cloudflare Worker (Secrets)
- `ERP_ORIGIN` — `https://hdc-veri.vercel.app`
- `PORTAL_API_KEY` — exact same secret as Vercel

---

## 6. ERP API & Admin UI Changes
### A. Public Read-Only JSON Endpoint
- **Route:** `GET /hdc/api/public/project/<share_token>`
- **Auth:** Constant-time compare (`hmac.compare_digest`) of request header `X-Portal-Key` against `os.environ.get('PORTAL_API_KEY')`. Return `401` if missing/invalid, `503` if `PORTAL_API_KEY` is not configured.
- **Lookup:** Query `Project.query.filter_by(share_token=token, share_enabled=True).first()`. Return `404` if not found or disabled.
- **Response (`200 JSON`):**
  ```json
  {
    "project": {
      "code": "HDC-001",
      "name": "Example Villa",
      "client": "Owner Name",
      "location": "Islamabad",
      "status": "Active",
      "start_date": "2026-01-10",
      "planned_end": "2026-12-30",
      "contract_type": "sqft",
      "constructed_sqft": 3200
    },
    "financials": {
      "contract_total": 12000000.0,
      "paid_total": 7500000.0,
      "balance_due": 4500000.0,
      "paid_percent": 62.5
    },
    "payments": [
      { "date": "2026-02-01", "amount": 2500000.0, "remarks": "Mobilization" }
    ],
    "stages": [
      { "name": "Grey Structure", "status": "Active", "progress": 75.0, "start_date": "2026-01-15", "end_date": null }
    ],
    "materials": null,
    "workforce": null,
    "generated_at": "2026-12-28T08:30:00+05:00"
  }
  ```
- **Headers:** `Cache-Control: private, max-age=30` (Cloudflare Worker controls public edge caching).

### B. Admin UI (Inside Project Detail Page)
Add a **"Client QR Code"** card/modal for authenticated staff:
- **Toggle:** Enable / Disable client portal
- **Optional toggles:** Show Materials (qty only) / Show Workforce (headcount by trade)
- **QR Code SVG:** Generated inline (zero storage needed on Vercel) pointing to `${CLIENT_PORTAL_URL}/p/${share_token}`
- **Actions:** Copy Link, Print QR Sheet, **Regenerate Token** (immediately invalidates old printed QR codes)

---

## 7. Cloudflare Worker Responsibilities
1. Match `GET /p/:token` (reject all other paths with `404`).
2. Check Cloudflare edge cache (`caches.default`) for a 30–60s cached response.
3. Fetch `GET ${env.ERP_ORIGIN}/hdc/api/public/project/${token}` with `X-Portal-Key: env.PORTAL_API_KEY`.
4. Render a fast, mobile-first HTML status card (works smoothly on any phone after scanning) showing:
   - Project name, code, status badge, timeline
   - Progress bar for **Paid vs. Contract Total** + bold **Balance Due**
   - Stage list with completion bars
   - Collapsible **Payment History**
   - Conditional **Materials** and **Daily Workforce** tables (only if returned non-null by the ERP)
5. Never expose `env.ERP_ORIGIN` or `env.PORTAL_API_KEY` in HTML or client-side JavaScript.

---

## 8. Security Checklist
- [ ] Unguessable `share_token` (`secrets.token_urlsafe(24)`), never sequential `project.id`
- [ ] Constant-time `X-Portal-Key` verification on the ERP endpoint
- [ ] Strictly read-only `GET` endpoint (no mutations, no login cookies)
- [ ] Zero internal financial data (expenses, tips, profit margins, supplier prices, worker wages)
- [ ] `share_enabled = False` by default on every existing project (opt-in only)
- [ ] One-click token regeneration to revoke a leaked QR code immediately
- [ ] Optional future enhancement: 4–6 digit client PIN stored hashed on `hdc_project`

---

## 9. Phased Rollout
1. **Phase 1 (Core MVP):** DB columns on `hdc_project`, `GET /hdc/api/public/project/<share_token>`, Admin QR modal (enable/disable/regenerate/SVG), and Cloudflare Worker rendering **Status + Contract/Paid/Balance + Payments + Stages**.
2. **Phase 2 (Transparency Toggles):** Enable `share_show_materials` (qty + unit + date, no costs) and `share_show_workforce` (daily headcount by trade, deduplicating `Attendance` vs `TimeEntry`).
3. **Phase 3 (Polish):** Branded print-ready QR poster (with project name & code), optional client PIN, and WhatsApp share button.
