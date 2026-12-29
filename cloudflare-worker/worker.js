/**
 * HDC ERP — Client QR Code Portal (Cloudflare Worker)
 *
 * Environment variables / secrets to configure in Cloudflare Dashboard:
 *   ERP_ORIGIN      e.g. https://hdc-veri.vercel.app
 *   PORTAL_API_KEY  exact same random secret set in Vercel as PORTAL_API_KEY
 *
 * Route:
 *   GET /p/<share_token>
 */

const CACHE_TTL_SECONDS = 45;

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    const match = url.pathname.match(/^\/p\/([A-Za-z0-9_-]{12,64})\/?$/);
    if (!match || request.method !== 'GET') {
      return new Response('Not found', { status: 404 });
    }

    const token = match[1];
    const cache = caches.default;
    const cacheKey = new Request(url.toString(), request);
    const cached = await cache.match(cacheKey);
    if (cached) return cached;

    if (!env.ERP_ORIGIN || !env.PORTAL_API_KEY) {
      return new Response('Worker not configured (missing ERP_ORIGIN or PORTAL_API_KEY).', { status: 500 });
    }

    const apiUrl = `${env.ERP_ORIGIN.replace(/\/+$/, '')}/hdc/api/public/project/${encodeURIComponent(token)}`;
    const doFetch = () => fetch(apiUrl, {
      headers: { 'X-Portal-Key': env.PORTAL_API_KEY, 'Accept': 'application/json' },
    });
    let apiRes = null;
    try { apiRes = await doFetch(); } catch (e) { apiRes = null; }
    // One retry: the first hit on a cold-starting ERP function can fail or
    // return 5xx while it boots; a QR scan should not pay for that.
    if (!apiRes || apiRes.status >= 500) {
      await new Promise((resolve) => setTimeout(resolve, 400));
      try { apiRes = await doFetch(); } catch (e) { apiRes = null; }
    }
    if (!apiRes) {
      return new Response('Unable to reach project server. Please try again shortly.', { status: 502 });
    }

    if (apiRes.status === 404) {
      return htmlResponse(renderError('Link Unavailable', 'This project status link is disabled or invalid.'), 404);
    }
    if (!apiRes.ok) {
      return htmlResponse(renderError('Temporarily Unavailable', `Could not load project status right now. (Server status ${apiRes.status})`), 502);
    }

    const data = await apiRes.json();
    const response = htmlResponse(renderPortal(data), 200, {
      'Cache-Control': `public, max-age=${CACHE_TTL_SECONDS}`,
    });
    ctx.waitUntil(cache.put(cacheKey, response.clone()));
    return response;
  },
};

function esc(v) {
  return String(v ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function money(v) {
  const n = Number(v || 0);
  return n.toLocaleString('en-US', { maximumFractionDigits: 0 });
}

function htmlResponse(html, status = 200, extraHeaders = {}) {
  return new Response(html, {
    status,
    headers: { 'Content-Type': 'text/html; charset=utf-8', ...extraHeaders },
  });
}

function renderError(title, msg) {
  return `<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
  <title>${esc(title)}</title>
  <style>body{font-family:system-ui,-apple-system,sans-serif;background:#f4f6f9;color:#1f2937;display:flex;min-height:100vh;align-items:center;justify-content:center;margin:0;padding:16px}
  .card{background:#fff;border-radius:14px;padding:28px;max-width:420px;width:100%;text-align:center;box-shadow:0 4px 20px rgba(0,0,0,.06)}h1{margin:0 0 8px;font-size:20px}p{margin:0;color:#6b7280;font-size:14px}</style>
  </head><body><div class="card"><h1>${esc(title)}</h1><p>${esc(msg)}</p></div></body></html>`;
}

function renderPortal(d) {
  const p = d.project || {};
  const f = d.financials || {};
  const pct = Math.min(100, Math.max(0, Number(f.paid_percent || 0)));
  const st = (p.status || 'Active').toLowerCase();
  const stBg = st === 'completed' ? '#6b7280' : (st === 'stopped' || st === 'planned' ? '#d97706' : '#059669');

  const stagesHtml = (d.stages || []).map(s => {
    const sp = Math.min(100, Math.max(0, Number(s.progress || 0)));
    const barColor = sp >= 100 ? '#10b981' : (sp >= 50 ? '#0ea5e9' : '#f59e0b');
    return `<div class="item">
      <div class="row"><strong>${esc(s.name)}</strong><span class="pill">${esc(s.status)}</span></div>
      <div class="bar"><div style="width:${sp}%;background:${barColor}"></div></div>
      <div class="muted small">${sp}% complete${s.end_date ? ' · Due ' + esc(s.end_date) : ''}</div>
    </div>`;
  }).join('') || '<div class="muted small">No stages recorded yet.</div>';

  const paymentsHtml = (d.payments || []).map(pay =>
    `<tr><td>${esc(pay.date || '—')}</td><td class="num green">PKR ${money(pay.amount)}</td><td class="muted">${esc(pay.remarks || '—')}</td></tr>`
  ).join('') || '<tr><td colspan="3" class="muted center">No payments recorded yet.</td></tr>';

  const materialsHtml = Array.isArray(d.materials) ? `
    <div class="card"><h2>Materials Used / Delivered</h2>
      <table><thead><tr><th>Date</th><th>Material</th><th class="num">Qty</th></tr></thead>
      <tbody>${d.materials.map(m => `<tr><td>${esc(m.date || '—')}</td><td>${esc(m.name)}</td><td class="num">${esc(m.qty)} ${esc(m.unit)}</td></tr>`).join('') || '<tr><td colspan="3" class="muted center">No materials logged.</td></tr>'}</tbody></table>
    </div>` : '';

  const workforceHtml = Array.isArray(d.workforce) ? `
    <div class="card"><h2>Daily Workforce Headcount</h2>
      <table><thead><tr><th>Date</th><th class="num">Total</th><th>By Trade</th></tr></thead>
      <tbody>${d.workforce.map(w => `<tr><td>${esc(w.date)}</td><td class="num"><strong>${esc(w.total)}</strong></td><td class="muted">${Object.entries(w.roles || {}).map(([r, c]) => `${esc(r)}: ${esc(c)}`).join(', ')}</td></tr>`).join('') || '<tr><td colspan="3" class="muted center">No attendance logged.</td></tr>'}</tbody></table>
    </div>` : '';

  return `<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
  <title>${esc(p.name)} — Project Status</title>
  <style>
    *{box-sizing:border-box}
    body{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:#f1f5f9;color:#0f172a;margin:0;padding:16px}
    .wrap{max-width:680px;margin:0 auto}
    .hero{background:#0f2942;color:#fff;border-radius:16px;padding:20px;margin-bottom:14px}
    .hero h1{margin:6px 0 4px;font-size:22px}
    .hero .meta{font-size:13px;color:#cbd5e1}
    .badge{display:inline-block;padding:4px 10px;border-radius:999px;font-size:12px;font-weight:600;color:#fff;background:${stBg};text-transform:capitalize}
    .card{background:#fff;border-radius:14px;padding:16px;margin-bottom:14px;box-shadow:0 1px 4px rgba(15,23,42,.06)}
    .card h2{margin:0 0 12px;font-size:15px;color:#0f2942}
    .kpis{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin-bottom:12px}
    .kpi{background:#f8fafc;border-radius:10px;padding:10px}
    .kpi .lbl{font-size:11px;color:#64748b;text-transform:uppercase}
    .kpi .val{font-size:16px;font-weight:700;margin-top:2px}
    .green{color:#059669}.amber{color:#d97706}.blue{color:#0284c7}
    .bar{height:8px;background:#e2e8f0;border-radius:999px;overflow:hidden;margin:6px 0}
    .bar>div{height:100%;border-radius:999px}
    .item{padding:10px 0;border-bottom:1px solid #f1f5f9}.item:last-child{border-bottom:none}
    .row{display:flex;justify-content:space-between;align-items:center;gap:8px}
    .pill{font-size:11px;padding:2px 8px;border-radius:999px;background:#e0f2fe;color:#0369a1;font-weight:600}
    .muted{color:#64748b}.small{font-size:12px}.center{text-align:center}.num{text-align:right;white-space:nowrap}
    table{width:100%;border-collapse:collapse;font-size:13px}
    th,td{padding:8px 6px;border-bottom:1px solid #f1f5f9;text-align:left}
    th{font-size:11px;text-transform:uppercase;color:#64748b}
    .footer{text-align:center;font-size:11px;color:#94a3b8;padding:8px 0 20px}
    @media(max-width:480px){.kpis{grid-template-columns:1fr}}
  </style></head><body><div class="wrap">
    <div class="hero">
      <div class="row"><span class="small" style="opacity:.8">${esc(p.code)}</span><span class="badge">${esc(p.status)}</span></div>
      <h1>${esc(p.name)}</h1>
      <div class="meta">${esc(p.client || 'Owner')}${p.location ? ' · ' + esc(p.location) : ''}${p.planned_end ? ' · Target: ' + esc(p.planned_end) : ''}</div>
    </div>
    <div class="card">
      <h2>Payment Summary</h2>
      <div class="kpis">
        <div class="kpi"><div class="lbl">Contract Total</div><div class="val blue">PKR ${money(f.contract_total)}</div></div>
        <div class="kpi"><div class="lbl">Paid Amount</div><div class="val green">PKR ${money(f.paid_total)}</div></div>
        <div class="kpi"><div class="lbl">Balance Due</div><div class="val amber">PKR ${money(f.balance_due)}</div></div>
      </div>
      <div class="bar"><div style="width:${pct}%;background:#10b981"></div></div>
      <div class="small muted">${pct}% paid</div>
    </div>
    <div class="card"><h2>Work Stages</h2>${stagesHtml}</div>
    <div class="card"><h2>Payment History</h2>
      <table><thead><tr><th>Date</th><th class="num">Amount</th><th>Note</th></tr></thead><tbody>${paymentsHtml}</tbody></table>
    </div>
    ${materialsHtml}
    ${workforceHtml}
    <div class="footer">Read-only project status · Updated ${esc((d.generated_at || '').slice(0, 16).replace('T', ' '))}</div>
  </div></body></html>`;
}
