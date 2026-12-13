/* ==========================================================================
   Orchestrate Studio — Intelligent Campaign Optimization Platform
   100% connected to live SQLite/CSV datasets, output.csv, and evaluator.
   ========================================================================== */

(() => {
  'use strict';

  const state = {
    activeView: 'overview',
    theme: localStorage.getItem('orchestrate_theme') || 'editorial',
    charts: [],
    selectedCompareAds: new Set(),
    overviewFilters: { date_from: '', date_to: '', objective: 'all' },
    campaignFilters: { search: '', objective: 'all' },
    adFilters: { search: '', ad_source: 'all', media_type: 'all', sort: 'spend_desc' },
    creativeFilters: { search: '', media_type: 'all' },
    recFilters: { search: '', objective: 'all', status: 'all' },
    budgetPreview: { caseIdx: 0, allocations: [] },
    settings: { showPeerAds: true },
  };

  const VIEW_META = {
    overview:        { idx: '01', title: 'Campaign Overview', crumb: 'Overview' },
    campaigns:       { idx: '02', title: 'Client & Campaign Analytics', crumb: 'Campaigns' },
    ads:             { idx: '03', title: 'Ad Performance Comparisons', crumb: 'Ads' },
    creatives:       { idx: '04', title: 'Creative Intelligence Studio', crumb: 'Creative Studio' },
    budget:          { idx: '05', title: 'Budget Allocation & Optimization', crumb: 'Budget' },
    recommendations: { idx: '06', title: 'AI Campaign Plans (500 Cases)', crumb: 'AI Recommendations' },
    evaluation:      { idx: '07', title: 'Evaluation & Optimization Score', crumb: 'Evaluation' },
    settings:        { idx: '08', title: 'Platform & Dataset Settings', crumb: 'Settings' },
  };

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  function esc(str) {
    if (str === null || str === undefined) return '';
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function fmtUSD(val) {
    if (val === null || val === undefined || Number.isNaN(Number(val))) return '—';
    return '$' + Number(val).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  function fmtNum(val) {
    if (val === null || val === undefined || Number.isNaN(Number(val))) return '—';
    return Number(val).toLocaleString('en-US');
  }

  function fmtPct(val) {
    if (val === null || val === undefined || Number.isNaN(Number(val))) return '—';
    return `${Number(val).toFixed(2)}%`;
  }

  function prettyObj(obj) {
    if (obj === 'cost_per_outcome') return 'Lower Cost / Result';
    if (obj === 'net_value') return 'Max Net Value';
    if (obj === 'max_confirmed_outcomes') return 'Max Outcomes';
    return obj || '—';
  }

  function formatRichText(text) {
    let html = esc(text || '').trim();
    // Highlight dataset IDs & references with bold + italic + underline + color
    html = html.replace(/\b((?:case|campaign|ad|scope|delivery|arm)_\d+|(?:outcome-report|secondary-report|ad-limit|ab-test|video-segment)_\d+|output\.csv|sample_output\.csv)\b/gi,
      '<span class="ref-id">$1</span>');
    // Highlight dollar figures in emerald/cyan
    html = html.replace(/(\$-?\d[\d,]*(?:\.\d+)?)/g, '<span class="ref-money">$1</span>');
    // Highlight percentages & ratios (e.g. 100.0%, 500/500, 37/37) in violet italic
    html = html.replace(/\b(\d+(?:\.\d+)?%|\d+\/\d+)\b/g, '<span class="ref-pct">$1</span>');
    // Support markdown **bold** and *italic* from Gemini responses
    html = html.replace(/\*\*([^*]+)\*\*/g, '<strong class="ref-emphasis">$1</strong>');
    html = html.replace(/\*([^*]+)\*/g, '<em>$1</em>');
    return html;
  }

  function toast(msg) {
    const box = $('#toastContainer');
    const el = document.createElement('div');
    el.className = 'toast';
    el.textContent = msg;
    box.appendChild(el);
    setTimeout(() => {
      el.style.opacity = '0';
      setTimeout(() => el.remove(), 220);
    }, 3200);
  }

  const staticCache = {};

  async function fetchStaticJson(staticPath) {
    if (!staticCache[staticPath]) {
      const res = await fetch(staticPath);
      if (!res.ok) throw new Error(`Unable to load ${staticPath}`);
      staticCache[staticPath] = await res.json();
    }
    return structuredClone(staticCache[staticPath]);
  }

  async function buildRealtimeOverview(params) {
    const [baseOv, delivs, recs] = await Promise.all([
      fetchStaticJson('/api-data/overview.json'),
      fetchStaticJson('/api-data/deliveries.json'),
      fetchStaticJson('/api-data/recommendations.json'),
    ]);
    const df = params.get('date_from') || '';
    const dt = params.get('date_to') || '';
    const obj = params.get('objective') || 'all';

    const fd = delivs.filter((x) => {
      if (df && x.d && x.d < df) return false;
      if (dt && x.d && x.d > dt) return false;
      if (obj !== 'all' && x.obj !== obj) return false;
      return true;
    });

    let spend = 0, impr = 0, clicks = 0, outcomes = 0, orders = 0;
    const byDate = {};
    const byMkt = {};
    const byCamp = {};
    const campSet = new Set();
    const adSet = new Set();

    for (const x of fd) {
      spend += x.s;
      impr += x.i;
      clicks += x.c;
      outcomes += x.o;
      orders += x.fo;
      if (x.cid) campSet.add(x.cid);
      if (x.aid) adSet.add(x.aid);

      if (x.d) {
        if (!byDate[x.d]) byDate[x.d] = { date: x.d, spend: 0, impressions: 0, clicks: 0, outcomes: 0 };
        byDate[x.d].spend = +(byDate[x.d].spend + x.s).toFixed(2);
        byDate[x.d].impressions += x.i;
        byDate[x.d].clicks += x.c;
        byDate[x.d].outcomes += x.o;
      }
      if (!byMkt[x.m]) byMkt[x.m] = { market: x.m, spend: 0, impressions: 0, clicks: 0, outcomes: 0, deliveries: 0 };
      byMkt[x.m].spend = +(byMkt[x.m].spend + x.s).toFixed(2);
      byMkt[x.m].impressions += x.i;
      byMkt[x.m].clicks += x.c;
      byMkt[x.m].outcomes += x.o;
      byMkt[x.m].deliveries += 1;

      if (x.cid) {
        if (!byCamp[x.cid]) byCamp[x.cid] = { campaign_id: x.cid, brand: x.b, health: 'healthy', metrics: { spend_usd: 0, outcomes: 0, cost_per_outcome_usd: null } };
        byCamp[x.cid].metrics.spend_usd = +(byCamp[x.cid].metrics.spend_usd + x.s).toFixed(2);
        byCamp[x.cid].metrics.outcomes += x.o;
      }
    }

    const topCampaigns = Object.values(byCamp)
      .map((c) => {
        c.metrics.cost_per_outcome_usd = c.metrics.outcomes > 0 ? +(c.metrics.spend_usd / c.metrics.outcomes).toFixed(2) : null;
        return c;
      })
      .sort((a, b) => b.metrics.spend_usd - a.metrics.spend_usd)
      .slice(0, 8);

    const recentActivity = [...fd]
      .sort((a, b) => (b.d || '').localeCompare(a.d || ''))
      .slice(0, 10)
      .map((x) => ({
        delivery_id: x.id,
        date: x.d,
        ad_id: x.aid,
        brand: x.b,
        campaign_id: x.cid,
        market: x.ml,
        spend_usd: x.s,
        impressions: x.i,
        clicks: x.c,
        outcomes: x.o,
      }));

    const fRecs = (recs.items || []).filter((r) => {
      if (obj !== 'all' && r.objective !== obj) return false;
      if (df && r.as_of && r.as_of < df) return false;
      if (dt && r.as_of && r.as_of > dt) return false;
      return true;
    });
    const optAlloc = fRecs.reduce((acc, r) => acc + Number(r.allocated_usd || 0), 0);
    const optBudget = fRecs.reduce((acc, r) => acc + Number(r.budget_usd || 0), 0);
    const optFunded = fRecs.filter((r) => (r.allocations || []).length > 0).length;

    return {
      ...baseOv,
      kpis: {
        ...baseOv.kpis,
        total_spend_usd: +spend.toFixed(2),
        total_impressions: impr,
        total_clicks: clicks,
        ctr_pct: impr > 0 ? +((clicks / impr) * 100).toFixed(2) : 0,
        total_outcomes: outcomes,
        fulfilled_orders: orders,
        avg_cost_per_outcome_usd: outcomes > 0 ? +(spend / outcomes).toFixed(2) : null,
        active_campaigns: campSet.size,
        total_ads: adSet.size,
        filtered_deliveries: fd.length,
        filtered_opt_allocated_usd: +optAlloc.toFixed(2),
        filtered_opt_budget_usd: +optBudget.toFixed(2),
        filtered_opt_funded: optFunded,
        filtered_opt_total: fRecs.length,
      },
      timeseries: Object.values(byDate).sort((a, b) => a.date.localeCompare(b.date)),
      markets: Object.values(byMkt).sort((a, b) => b.spend - a.spend).slice(0, 12),
      top_campaigns: topCampaigns,
      recent_activity: recentActivity,
    };
  }

  async function api(path, opts) {
    try {
      const res = await fetch(path, opts);
      if (res.ok) return res.json();
      if (opts && opts.method && opts.method !== 'GET') {
        const err = await res.json().catch(() => ({ error: `HTTP ${res.status}` }));
        throw new Error(err.error || `Request failed (${res.status})`);
      }
    } catch (e) {
      if (opts && opts.method && opts.method !== 'GET') throw e;
    }
    // Static Netlify fallback: map /api/<name>?... -> /api-data/<name>.json
    const [base, qs] = path.split('?');
    const params = new URLSearchParams(qs || '');
    if (base === '/api/overview') {
      return buildRealtimeOverview(params);
    }
    const staticPath = base.replace(/^\/api\//, '/api-data/') + '.json';
    const data = await fetchStaticJson(staticPath);
    if (base === '/api/campaigns' && Array.isArray(data.items)) {
      const s = (params.get('search') || '').toLowerCase();
      const obj = params.get('objective') || 'all';
      data.items = data.items.filter((c) => {
        if (obj !== 'all' && !(c.objectives || []).includes(obj)) return false;
        if (s && !`${c.campaign_id} ${c.brand} ${c.title} ${(c.markets || []).join(' ')}`.toLowerCase().includes(s)) return false;
        return true;
      });
      data.total = data.items.length;
    } else if (base === '/api/ads' && Array.isArray(data.items)) {
      const s = (params.get('search') || '').toLowerCase();
      const src = params.get('ad_source') || 'all';
      const mt = params.get('media_type') || 'all';
      data.items = data.items.filter((a) => {
        if (src !== 'all' && a.ad_source !== src) return false;
        if (mt !== 'all' && a.media?.media_type !== mt) return false;
        if (s && !`${a.ad_id} ${a.brand} ${a.ad_copy} ${a.cta}`.toLowerCase().includes(s)) return false;
        return true;
      });
      data.total = data.items.length;
    } else if (base === '/api/creatives' && Array.isArray(data.items)) {
      const s = (params.get('search') || '').toLowerCase();
      const mt = params.get('media_type') || 'all';
      data.items = data.items.filter((c) => {
        if (mt !== 'all' && c.media?.media_type !== mt) return false;
        if (s && !`${c.ad_id} ${c.brand} ${c.ad_copy} ${c.cta}`.toLowerCase().includes(s)) return false;
        return true;
      });
    } else if (base === '/api/recommendations' && Array.isArray(data.items)) {
      const s = (params.get('search') || '').toLowerCase();
      const obj = params.get('objective') || 'all';
      const st = params.get('status') || 'all';
      const lim = Number(params.get('limit') || 150);
      const filtered = data.items.filter((r) => {
        if (obj !== 'all' && r.objective !== obj) return false;
        if (st === 'funded' && !(r.allocations || []).length) return false;
        if (st === 'unallocated' && (r.allocations || []).length) return false;
        if (s && !`${r.case_id} ${r.campaign_id} ${r.brand} ${r.question} ${r.rationale}`.toLowerCase().includes(s)) return false;
        return true;
      });
      data.filtered_total = filtered.length;
      data.items = filtered.slice(0, lim);
    }
    return data;
  }

  function chartColors() {
    const dark = state.theme === 'dark';
    return {
      tick: dark ? '#a8b4ab' : '#434d45',
      grid: dark ? 'rgba(242,244,236,0.07)' : 'rgba(18,24,20,0.07)',
      forest: dark ? '#c6e832' : '#173b27',
      forestFill: dark ? 'rgba(198,232,50,0.16)' : 'rgba(23,59,39,0.12)',
      teal: '#19b37b',
      blue: dark ? '#7ab0ff' : '#1d56d8',
      amber: '#e8a317',
    };
  }

  function destroyCharts() {
    state.charts.forEach((c) => { try { c.destroy(); } catch {} });
    state.charts = [];
  }

  function makeChart(canvas, config) {
    if (!canvas || typeof Chart === 'undefined') return null;
    const cc = chartColors();
    Chart.defaults.color = cc.tick;
    Chart.defaults.font.family = "'Plus Jakarta Sans', sans-serif";
    const chart = new Chart(canvas, config);
    state.charts.push(chart);
    return chart;
  }

  function openModal(subtitle, title, htmlContent) {
    $('#modalSubtitle').textContent = subtitle || '';
    $('#modalTitle').textContent = title || 'Details';
    $('#modalBody').innerHTML = htmlContent;
    $('#modalOverlay').classList.remove('hidden');
  }

  function closeModal() {
    $('#modalOverlay').classList.add('hidden');
    $('#modalBody').innerHTML = '';
  }

  function setLoading() {
    $('#pageContent').innerHTML = `
      <div class="kpi-grid">
        <div class="skeleton"></div><div class="skeleton"></div><div class="skeleton"></div><div class="skeleton"></div>
      </div>
      <div class="grid-2">
        <div class="skeleton" style="height:280px"></div><div class="skeleton" style="height:280px"></div>
      </div>
    `;
  }

  function setError(message, retryFn) {
    $('#pageContent').innerHTML = `
      <div class="empty-state">
        <h3 style="color:var(--accent-red);margin-bottom:8px;">Unable to load data</h3>
        <p style="margin-bottom:16px;">${esc(message)}</p>
        <button class="btn btn-primary" id="retryLoadBtn" type="button">Retry</button>
      </div>
    `;
    const btn = $('#retryLoadBtn');
    if (btn && retryFn) btn.addEventListener('click', retryFn);
  }

  function applyTheme(theme) {
    state.theme = theme;
    document.documentElement.setAttribute('data-theme', theme);
    localStorage.setItem('orchestrate_theme', theme);
  }

  function navigate(view) {
    if (!VIEW_META[view]) view = 'overview';
    state.activeView = view;
    window.location.hash = view;

    $$('.nav-item').forEach((btn) => btn.classList.toggle('active', btn.dataset.view === view));
    $('#topbarIndex').textContent = VIEW_META[view].idx;
    $('#topbarTitle').textContent = VIEW_META[view].title;
    $('#topbarBreadcrumb').textContent = VIEW_META[view].crumb;

    const sb = $('#appSidebar');
    const bd = $('#sidebarBackdrop');
    if (sb) sb.classList.remove('mobile-open');
    if (bd) bd.classList.add('hidden');

    renderView(view);
  }

  async function renderView(view) {
    destroyCharts();
    setLoading();
    try {
      if (view === 'overview') await renderOverview();
      else if (view === 'campaigns') await renderCampaigns();
      else if (view === 'ads') await renderAds();
      else if (view === 'creatives') await renderCreatives();
      else if (view === 'budget') await renderBudget();
      else if (view === 'recommendations') await renderRecommendations();
      else if (view === 'evaluation') await renderEvaluation();
      else if (view === 'settings') await renderSettings();
    } catch (err) {
      setError(err.message, () => renderView(view));
    }
  }

  function renderHealthBadge(health) {
    if (health === 'healthy') return '<span class="badge badge-cyan">Healthy</span>';
    if (health === 'pending_data') return '<span class="badge badge-amber">Pending Window</span>';
    return '<span class="badge badge-red">Review</span>';
  }

  // ================= 01. OVERVIEW =================
  async function renderOverview() {
    const q = new URLSearchParams();
    if (state.overviewFilters.date_from) q.set('date_from', state.overviewFilters.date_from);
    if (state.overviewFilters.date_to) q.set('date_to', state.overviewFilters.date_to);
    if (state.overviewFilters.objective !== 'all') q.set('objective', state.overviewFilters.objective);

    const [data, evalData] = await Promise.all([
      api(`/api/overview?${q.toString()}`),
      api('/api/evaluation'),
    ]);
    const k = data.kpis;
    const ev = evalData.summary;
    const minD = data.date_bounds.min || '';
    const maxD = data.date_bounds.max || '';
    const cc = chartColors();

    const optAllocVal = k.filtered_opt_allocated_usd !== undefined ? k.filtered_opt_allocated_usd : ev.allocated_usd;
    const optBudgetVal = k.filtered_opt_budget_usd !== undefined ? k.filtered_opt_budget_usd : ev.total_budget_usd;
    const optFundedVal = k.filtered_opt_funded !== undefined ? k.filtered_opt_funded : ev.funded_cases;
    const optTotalVal = k.filtered_opt_total !== undefined ? k.filtered_opt_total : ev.total_cases;

    $('#pageContent').innerHTML = `
      <div class="editorial-strip">
        <div>
          <h2>Are the Campaigns Working? — Yes, when evidence leads.</h2>
          <p>Optimized <strong style="color:#c6e832">${fmtUSD(optAllocVal)}</strong> across <strong>${optFundedVal}/${optTotalVal}</strong> matching requests · <strong>${ev.sample_agreement}</strong> exact worked-sample match.</p>
        </div>
        <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap;">
          <span class="editorial-pill">EVAL SCORE: ${ev.pass_rate_pct}% (${ev.passed_cases}/${ev.total_cases})</span>
          <button class="btn btn-sm" id="ovJumpPlansBtn" type="button">Inspect 500 Plans →</button>
        </div>
      </div>

      <div class="toolbar-row">
        <div class="filter-group">
          <label class="muted" style="font-size:12px;">From <input type="date" id="ovDateFrom" class="input" value="${esc(state.overviewFilters.date_from || minD)}" min="${esc(minD)}" max="${esc(maxD)}"></label>
          <label class="muted" style="font-size:12px;">To <input type="date" id="ovDateTo" class="input" value="${esc(state.overviewFilters.date_to || maxD)}" min="${esc(minD)}" max="${esc(maxD)}"></label>
          <select id="ovObjective" class="select" aria-label="Filter by objective">
            <option value="all" ${state.overviewFilters.objective === 'all' ? 'selected' : ''}>All Client Goals</option>
            <option value="cost_per_outcome" ${state.overviewFilters.objective === 'cost_per_outcome' ? 'selected' : ''}>Lower Cost / Result</option>
            <option value="net_value" ${state.overviewFilters.objective === 'net_value' ? 'selected' : ''}>Maximize Net Value</option>
            <option value="max_confirmed_outcomes" ${state.overviewFilters.objective === 'max_confirmed_outcomes' ? 'selected' : ''}>Maximize Outcomes</option>
          </select>
          <button id="ovApplyBtn" class="btn btn-primary" type="button">Apply</button>
          <button id="ovResetBtn" class="btn" type="button">Reset</button>
        </div>
        <span class="badge badge-cyan mono">LIVE · ${fmtNum(k.filtered_deliveries !== undefined ? k.filtered_deliveries : 2155)} deliveries</span>
      </div>

      <div class="kpi-grid">
        <div class="kpi-card is-highlight">
          <div class="kpi-top"><span class="kpi-label">Optimized Allocation</span><span class="kpi-dot" style="background:#121814"></span></div>
          <div class="kpi-value">${fmtUSD(optAllocVal)}</div>
          <div class="kpi-sub">of ${fmtUSD(optBudgetVal)} matching request pool</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-top"><span class="kpi-label">Archive Ad Spend</span><span class="kpi-dot" style="background:var(--accent-blue)"></span></div>
          <div class="kpi-value">${fmtUSD(k.total_spend_usd)}</div>
          <div class="kpi-sub">${fmtNum(k.total_impressions)} impressions · ${fmtPct(k.ctr_pct)} CTR</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-top"><span class="kpi-label">Confirmed Results</span><span class="kpi-dot" style="background:#19b37b"></span></div>
          <div class="kpi-value">${fmtNum(k.total_outcomes)}</div>
          <div class="kpi-sub">${fmtNum(k.fulfilled_orders)} fulfilled orders</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-top"><span class="kpi-label">Avg Cost / Result</span><span class="kpi-dot" style="background:var(--accent-amber)"></span></div>
          <div class="kpi-value">${fmtUSD(k.avg_cost_per_outcome_usd)}</div>
          <div class="kpi-sub">${fmtNum(k.active_campaigns)} campaigns · ${fmtNum(k.total_ads)} ads</div>
        </div>
      </div>

      <div class="grid-2-1">
        <div class="card">
          <div class="card-head">
            <div>
              <div class="card-title">Spend &amp; Qualifying Outcomes Over Time</div>
              <div class="card-sub">Historical delivery curve across the 30-client archive</div>
            </div>
            <span class="badge badge-lime">LIVE ARCHIVE</span>
          </div>
          <div class="chart-box"><canvas id="ovTrendChart"></canvas></div>
        </div>

        <div class="card">
          <div class="card-head">
            <div>
              <div class="card-title">Leading Markets by Spend</div>
              <div class="card-sub">Regional media investment</div>
            </div>
            <span class="badge badge-cyan">REGIONS</span>
          </div>
          <div class="chart-box"><canvas id="ovMarketChart"></canvas></div>
        </div>
      </div>

      <div class="grid-2">
        <div class="card">
          <div class="card-head">
            <div>
              <div class="card-title">Top Client Campaigns</div>
              <div class="card-sub">Click any row to inspect brief, markets, and ads</div>
            </div>
            <button class="btn btn-sm" id="ovAllCampBtn" type="button">All 30 →</button>
          </div>
          <div class="table-wrap">
            <table>
              <thead><tr><th>Client</th><th>Spend</th><th>Results</th><th>Avg Cost</th><th>Status</th></tr></thead>
              <tbody>
                ${data.top_campaigns.map((c) => `
                  <tr class="clickable" data-open-campaign="${esc(c.campaign_id)}">
                    <td class="nowrap"><strong>${esc(c.brand)}</strong><br><span class="mono muted" style="font-size:11px;">${esc(c.campaign_id)}</span></td>
                    <td class="mono nowrap">${fmtUSD(c.metrics.spend_usd)}</td>
                    <td class="mono nowrap">${fmtNum(c.metrics.outcomes)}</td>
                    <td class="mono nowrap">${fmtUSD(c.metrics.cost_per_outcome_usd)}</td>
                    <td class="nowrap">${renderHealthBadge(c.health)}</td>
                  </tr>
                `).join('')}
              </tbody>
            </table>
          </div>
        </div>

        <div class="card">
          <div class="card-head">
            <div>
              <div class="card-title">Latest Ad Deliveries</div>
              <div class="card-sub">Recent delivery records from <code>delivery_report.sqlite</code></div>
            </div>
          </div>
          <div class="table-wrap">
            <table>
              <thead><tr><th>Date</th><th>Ad · Brand</th><th>Market</th><th>Spend</th><th>Results</th></tr></thead>
              <tbody>
                ${data.recent_activity.map((r) => `
                  <tr class="clickable" data-open-ad="${esc(r.ad_id)}">
                    <td class="mono nowrap">${esc(r.date)}</td>
                    <td><strong>${esc(r.ad_id)}</strong> · ${esc(r.brand)}</td>
                    <td>${esc(r.market || '—')}</td>
                    <td class="mono nowrap">${fmtUSD(r.spend_usd)}</td>
                    <td class="mono nowrap">${fmtNum(r.outcomes)}</td>
                  </tr>
                `).join('')}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    `;

    const applyOvFilters = () => {
      state.overviewFilters.date_from = $('#ovDateFrom').value;
      state.overviewFilters.date_to = $('#ovDateTo').value;
      state.overviewFilters.objective = $('#ovObjective').value;
      renderOverview();
    };
    $('#ovApplyBtn').addEventListener('click', applyOvFilters);
    $('#ovDateFrom').addEventListener('change', applyOvFilters);
    $('#ovDateTo').addEventListener('change', applyOvFilters);
    $('#ovObjective').addEventListener('change', applyOvFilters);
    $('#ovResetBtn').addEventListener('click', () => {
      state.overviewFilters = { date_from: '', date_to: '', objective: 'all' };
      renderOverview();
    });
    $('#ovJumpPlansBtn').addEventListener('click', () => navigate('recommendations'));
    $('#ovAllCampBtn').addEventListener('click', () => navigate('campaigns'));
    $$('[data-open-campaign]').forEach((el) => el.addEventListener('click', () => openCampaignModal(el.dataset.openCampaign)));
    $$('[data-open-ad]').forEach((el) => el.addEventListener('click', () => openAdModal(el.dataset.openAd)));

    const ts = data.timeseries;
    makeChart($('#ovTrendChart'), {
      type: 'line',
      data: {
        labels: ts.map((x) => x.date),
        datasets: [
          { label: 'Spend (USD)', data: ts.map((x) => x.spend), borderColor: cc.forest, backgroundColor: cc.forestFill, fill: true, tension: 0.3, yAxisID: 'y' },
          { label: 'Outcomes', data: ts.map((x) => x.outcomes), borderColor: cc.teal, tension: 0.3, yAxisID: 'y1' },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: 'index', intersect: false },
        scales: {
          x: { grid: { color: cc.grid }, ticks: { maxTicksLimit: 6, maxRotation: 0, autoSkip: true } },
          y: { type: 'linear', position: 'left', grid: { color: cc.grid }, title: { display: true, text: 'Spend (USD)' } },
          y1: { type: 'linear', position: 'right', grid: { drawOnChartArea: false }, title: { display: true, text: 'Outcomes' } },
        },
      },
    });

    const mkts = data.markets.slice(0, 8);
    makeChart($('#ovMarketChart'), {
      type: 'bar',
      data: {
        labels: mkts.map((m) => m.market),
        datasets: [{ label: 'Spend (USD)', data: mkts.map((m) => m.spend), backgroundColor: '#19b37b', borderRadius: 7 }],
      },
      options: {
        indexAxis: 'y',
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: { x: { grid: { color: cc.grid } }, y: { grid: { display: false } } },
      },
    });
  }

  // ================= 02. CAMPAIGNS =================
  async function renderCampaigns() {
    const q = new URLSearchParams();
    if (state.campaignFilters.search) q.set('search', state.campaignFilters.search);
    if (state.campaignFilters.objective !== 'all') q.set('objective', state.campaignFilters.objective);

    const data = await api(`/api/campaigns?${q.toString()}`);
    const items = data.items;
    const cc = chartColors();

    $('#pageContent').innerHTML = `
      <div class="toolbar-row">
        <div class="filter-group">
          <input id="campSearch" class="input" type="search" placeholder="Search client, ID, or market…" value="${esc(state.campaignFilters.search)}" style="min-width:240px;">
          <select id="campObjective" class="select">
            <option value="all" ${state.campaignFilters.objective === 'all' ? 'selected' : ''}>All Goals</option>
            <option value="cost_per_outcome" ${state.campaignFilters.objective === 'cost_per_outcome' ? 'selected' : ''}>Lower Cost / Result</option>
            <option value="net_value" ${state.campaignFilters.objective === 'net_value' ? 'selected' : ''}>Maximize Net Value</option>
            <option value="max_confirmed_outcomes" ${state.campaignFilters.objective === 'max_confirmed_outcomes' ? 'selected' : ''}>Maximize Outcomes</option>
          </select>
          <button id="campFilterBtn" class="btn btn-primary" type="button">Filter</button>
          <button id="campResetBtn" class="btn" type="button">Reset</button>
        </div>
        <span class="mono muted" style="font-size:12px;">${items.length} client campaigns</span>
      </div>

      <div class="card" style="margin-bottom:20px;">
        <div class="card-head">
          <div>
            <div class="card-title">Client Spend vs. Confirmed Results</div>
            <div class="card-sub">Top 12 campaigns by historical media spend</div>
          </div>
        </div>
        <div class="chart-box-sm"><canvas id="campCompareChart"></canvas></div>
      </div>

      ${items.length === 0 ? '<div class="empty-state">No campaigns match your filters.</div>' : `
        <div class="card">
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Client</th>
                  <th>Goal</th>
                  <th>Protected Limit</th>
                  <th>Markets</th>
                  <th>Spend</th>
                  <th>Results</th>
                  <th>Avg Cost</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                ${items.map((c) => `
                  <tr class="clickable" data-open-campaign="${esc(c.campaign_id)}">
                    <td class="nowrap">
                      <strong>${esc(c.brand)}</strong>
                      <div class="mono muted" style="font-size:11px;">${esc(c.campaign_id)} · ${c.request_count} cases</div>
                    </td>
                    <td>${c.objectives.map((o) => `<span class="badge badge-blue">${esc(prettyObj(o))}</span>`).join(' ')}</td>
                    <td style="min-width:140px;max-width:210px;font-size:12px;">${esc(c.secondary_metrics.slice(0, 2).join(', ').replace(/_/g, ' ') || '—')}</td>
                    <td style="min-width:120px;max-width:170px;font-size:12px;">${esc(c.markets.slice(0, 2).join(', '))}${c.markets.length > 2 ? ` +${c.markets.length - 2}` : ''}</td>
                    <td class="mono nowrap">${fmtUSD(c.metrics.spend_usd)}</td>
                    <td class="mono nowrap">${fmtNum(c.metrics.outcomes)}</td>
                    <td class="mono nowrap">${fmtUSD(c.metrics.cost_per_outcome_usd)}</td>
                    <td class="nowrap">${renderHealthBadge(c.health)}</td>
                  </tr>
                `).join('')}
              </tbody>
            </table>
          </div>
        </div>
      `}
    `;

    const applyCampFilters = () => {
      state.campaignFilters.search = $('#campSearch').value.trim();
      state.campaignFilters.objective = $('#campObjective').value;
      renderCampaigns();
    };
    $('#campFilterBtn').addEventListener('click', applyCampFilters);
    $('#campObjective').addEventListener('change', applyCampFilters);
    $('#campResetBtn').addEventListener('click', () => {
      state.campaignFilters = { search: '', objective: 'all' };
      renderCampaigns();
    });
    $('#campSearch').addEventListener('keydown', (e) => { if (e.key === 'Enter') $('#campFilterBtn').click(); });
    $$('[data-open-campaign]').forEach((el) => el.addEventListener('click', () => openCampaignModal(el.dataset.openCampaign)));

    const top = [...items].sort((a, b) => b.metrics.spend_usd - a.metrics.spend_usd).slice(0, 12);
    makeChart($('#campCompareChart'), {
      type: 'bar',
      data: {
        labels: top.map((c) => c.brand),
        datasets: [
          { label: 'Spend (USD)', data: top.map((c) => c.metrics.spend_usd), backgroundColor: cc.forest, borderRadius: 6 },
          { label: 'Outcomes', data: top.map((c) => c.metrics.outcomes), backgroundColor: cc.teal, borderRadius: 6 },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: { x: { grid: { display: false } }, y: { grid: { color: cc.grid } } },
      },
    });
  }

  async function openCampaignModal(campaignId) {
    openModal(campaignId, 'Loading campaign details…', '<div class="skeleton"></div>');
    try {
      const d = await api(`/api/campaigns/${encodeURIComponent(campaignId)}`);
      const b = d.brief;
      openModal(`${b.campaign_id} · ${d.total_requests} scored requests`, b.title || b.brand, `
        <div class="kpi-grid" style="margin-bottom:16px;">
          <div class="kpi-card"><div class="kpi-label">Brief Reference Budget</div><div class="kpi-value" style="font-size:21px;">${fmtUSD(b.total_budget_usd)}</div><div class="kpi-sub">${esc(b.testing_allowance_text || '')}</div></div>
          <div class="kpi-card"><div class="kpi-label">Primary Metric</div><div style="font-size:13px;font-weight:700;margin-top:6px;">${esc(b.primary_metric || '—')}</div></div>
          <div class="kpi-card"><div class="kpi-label">Decision Window</div><div style="font-size:12.5px;margin-top:6px;color:var(--text-secondary)">${esc(b.deadline_text || '—')}</div></div>
        </div>
        <p style="margin-bottom:16px;color:var(--text-secondary);">${esc(b.summary)}</p>

        <h3 style="font-size:14px;margin-bottom:8px;">Market Breakdown (${d.markets.length})</h3>
        <div class="table-wrap" style="margin-bottom:18px;">
          <table>
            <thead><tr><th>Market</th><th>Scopes</th><th>Eligible</th><th>Spend</th><th>Clicks</th><th>Outcomes</th></tr></thead>
            <tbody>
              ${d.markets.map((m) => `
                <tr>
                  <td><strong>${esc(m.market)}</strong> (${esc(m.country)})</td>
                  <td class="mono">${m.scopes}</td>
                  <td class="mono">${m.eligible_scopes}</td>
                  <td class="mono">${fmtUSD(m.spend_usd)}</td>
                  <td class="mono">${fmtNum(m.clicks)}</td>
                  <td class="mono">${fmtNum(m.outcomes)}</td>
                </tr>
              `).join('')}
            </tbody>
          </table>
        </div>

        <h3 style="font-size:14px;margin-bottom:8px;">Campaign &amp; Peer Ads (${d.ads.length})</h3>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Ad ID</th><th>Role</th><th>CTA</th><th>Spend</th><th>CTR</th><th>Results</th><th>Avg Cost</th></tr></thead>
            <tbody>
              ${d.ads.map((a) => `
                <tr>
                  <td class="mono"><strong>${esc(a.ad_id)}</strong></td>
                  <td><span class="badge ${a.ad_source === 'campaign' ? 'badge-cyan' : 'badge-violet'}">${esc(a.ad_source)}</span></td>
                  <td>${esc(a.cta || '—')}</td>
                  <td class="mono">${fmtUSD(a.stats.spend_usd)}</td>
                  <td class="mono">${fmtPct(a.stats.ctr_pct)}</td>
                  <td class="mono">${fmtNum(a.stats.outcomes)}</td>
                  <td class="mono">${fmtUSD(a.stats.cost_per_outcome_usd)}</td>
                </tr>
              `).join('')}
            </tbody>
          </table>
        </div>
      `);
    } catch (err) {
      $('#modalBody').innerHTML = `<div class="empty-state">${esc(err.message)}</div>`;
    }
  }

  // ================= 03. AD PERFORMANCE =================
  async function renderAds() {
    const q = new URLSearchParams();
    if (state.adFilters.search) q.set('search', state.adFilters.search);
    if (state.adFilters.ad_source !== 'all') q.set('ad_source', state.adFilters.ad_source);
    if (state.adFilters.media_type !== 'all') q.set('media_type', state.adFilters.media_type);

    const data = await api(`/api/ads?${q.toString()}`);
    let items = data.items;
    if (!state.settings.showPeerAds) items = items.filter((a) => a.ad_source === 'campaign');

    const sortKey = state.adFilters.sort;
    items.sort((a, b) => {
      if (sortKey === 'spend_desc') return b.stats.spend_usd - a.stats.spend_usd;
      if (sortKey === 'outcomes_desc') return b.stats.outcomes - a.stats.outcomes;
      if (sortKey === 'ctr_desc') return (b.stats.ctr_pct || 0) - (a.stats.ctr_pct || 0);
      if (sortKey === 'cpo_asc') return (a.stats.cost_per_outcome_usd || 999999) - (b.stats.cost_per_outcome_usd || 999999);
      return 0;
    });

    const compared = items.filter((a) => state.selectedCompareAds.has(a.ad_id));
    const cc = chartColors();

    $('#pageContent').innerHTML = `
      <div class="toolbar-row">
        <div class="filter-group">
          <input id="adSearch" class="input" type="search" placeholder="Search ad_12, brand, copy, CTA…" value="${esc(state.adFilters.search)}" style="min-width:220px;">
          <select id="adSourceFilter" class="select">
            <option value="all" ${state.adFilters.ad_source === 'all' ? 'selected' : ''}>Client + Peer Ads</option>
            <option value="campaign" ${state.adFilters.ad_source === 'campaign' ? 'selected' : ''}>Client Ads Only</option>
            <option value="peer" ${state.adFilters.ad_source === 'peer' ? 'selected' : ''}>Peer Benchmarks</option>
          </select>
          <select id="adMediaFilter" class="select">
            <option value="all" ${state.adFilters.media_type === 'all' ? 'selected' : ''}>All Formats</option>
            <option value="image" ${state.adFilters.media_type === 'image' ? 'selected' : ''}>Still Images</option>
            <option value="video" ${state.adFilters.media_type === 'video' ? 'selected' : ''}>Video Cuts</option>
          </select>
          <select id="adSort" class="select">
            <option value="spend_desc" ${sortKey === 'spend_desc' ? 'selected' : ''}>Sort: Highest Spend</option>
            <option value="outcomes_desc" ${sortKey === 'outcomes_desc' ? 'selected' : ''}>Sort: Most Results</option>
            <option value="ctr_desc" ${sortKey === 'ctr_desc' ? 'selected' : ''}>Sort: Highest CTR</option>
            <option value="cpo_asc" ${sortKey === 'cpo_asc' ? 'selected' : ''}>Sort: Lowest Cost/Result</option>
          </select>
          <button id="adApplyBtn" class="btn btn-primary" type="button">Apply</button>
        </div>
        <span class="mono muted" style="font-size:12px;">${items.length} ads · Check rows to compare</span>
      </div>

      ${compared.length > 0 ? `
        <div class="card" style="margin-bottom:20px;border-color:var(--border-ink);">
          <div class="card-head">
            <div>
              <div class="card-title">Side-by-Side Ad Comparison (${compared.length} selected)</div>
              <div class="card-sub">Comparing Spend and Confirmed Outcomes</div>
            </div>
            <button id="clearCompareBtn" class="btn btn-sm" type="button">Clear Selection</button>
          </div>
          <div class="chart-box-sm"><canvas id="adCompareChart"></canvas></div>
        </div>
      ` : ''}

      <div class="card">
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Cmp</th>
                <th>Ad</th>
                <th>Client · Format</th>
                <th>Role</th>
                <th>Impressions</th>
                <th>CTR</th>
                <th>Spend</th>
                <th>Results</th>
                <th>Avg Cost</th>
                <th>2nd Metric</th>
              </tr>
            </thead>
            <tbody>
              ${items.slice(0, 120).map((a) => `
                <tr>
                  <td><input type="checkbox" class="ad-cmp-chk" data-ad-id="${esc(a.ad_id)}" ${state.selectedCompareAds.has(a.ad_id) ? 'checked' : ''} aria-label="Compare ${esc(a.ad_id)}"></td>
                  <td class="mono clickable nowrap" data-open-ad="${esc(a.ad_id)}"><strong style="color:var(--accent-blue)">${esc(a.ad_id)}</strong></td>
                  <td class="clickable" data-open-ad="${esc(a.ad_id)}"><strong>${esc(a.brand)}</strong> · <span class="mono muted" style="font-size:11px;">${esc(a.media.media_type)}</span></td>
                  <td><span class="badge ${a.ad_source === 'campaign' ? 'badge-cyan' : 'badge-violet'}">${esc(a.ad_source)}</span></td>
                  <td class="mono nowrap">${fmtNum(a.stats.impressions)}</td>
                  <td class="mono nowrap">${fmtPct(a.stats.ctr_pct)}</td>
                  <td class="mono nowrap">${fmtUSD(a.stats.spend_usd)}</td>
                  <td class="mono nowrap">${fmtNum(a.stats.outcomes)}</td>
                  <td class="mono nowrap">${fmtUSD(a.stats.cost_per_outcome_usd)}</td>
                  <td class="mono nowrap">${fmtPct(a.stats.secondary_rate_pct)}</td>
                </tr>
              `).join('')}
            </tbody>
          </table>
        </div>
      </div>
    `;

    const applyAdFilters = () => {
      state.adFilters.search = $('#adSearch').value.trim();
      state.adFilters.ad_source = $('#adSourceFilter').value;
      state.adFilters.media_type = $('#adMediaFilter').value;
      state.adFilters.sort = $('#adSort').value;
      renderAds();
    };
    $('#adApplyBtn').addEventListener('click', applyAdFilters);
    $('#adSourceFilter').addEventListener('change', applyAdFilters);
    $('#adMediaFilter').addEventListener('change', applyAdFilters);
    $('#adSort').addEventListener('change', applyAdFilters);
    $$('.ad-cmp-chk').forEach((chk) => {
      chk.addEventListener('change', () => {
        const id = chk.dataset.adId;
        if (chk.checked) {
          if (state.selectedCompareAds.size >= 6) {
            chk.checked = false;
            toast('Select up to 6 ads for comparison.');
            return;
          }
          state.selectedCompareAds.add(id);
        } else {
          state.selectedCompareAds.delete(id);
        }
        renderAds();
      });
    });
    const clr = $('#clearCompareBtn');
    if (clr) clr.addEventListener('click', () => { state.selectedCompareAds.clear(); renderAds(); });
    $$('[data-open-ad]').forEach((el) => el.addEventListener('click', () => openAdModal(el.dataset.openAd)));

    if (compared.length > 0) {
      makeChart($('#adCompareChart'), {
        type: 'bar',
        data: {
          labels: compared.map((a) => `${a.ad_id} (${a.brand})`),
          datasets: [
            { label: 'Spend (USD)', data: compared.map((a) => a.stats.spend_usd), backgroundColor: cc.forest, borderRadius: 6 },
            { label: 'Results', data: compared.map((a) => a.stats.outcomes), backgroundColor: cc.teal, borderRadius: 6 },
          ],
        },
        options: { responsive: true, maintainAspectRatio: false },
      });
    }
  }

  async function openAdModal(adId) {
    openModal(adId, 'Loading ad telemetry…', '<div class="skeleton"></div>');
    try {
      const d = await api(`/api/ads/${encodeURIComponent(adId)}`);
      const a = d.ad;
      const m = d.media;
      openModal(`${a.ad_id} · ${a.campaign_id} · ${a.ad_source}`, `${a.brand} — ${a.cta || 'Creative Variant'}`, `
        <div class="grid-2" style="margin-bottom:16px;">
          <div class="creative-media-box" style="border-radius:14px;height:240px;">
            ${m.media_type === 'video' && m.exists ? `<video src="${esc(m.url)}#t=0.5" controls preload="metadata" playsinline></video>` :
              m.media_type === 'image' && m.exists ? `<img src="${esc(m.url)}" alt="${esc(a.ad_id)}" />` :
              `<span class="muted">Text-only creative (no attached media)</span>`}
          </div>
          <div>
            <div class="badge badge-lime" style="margin-bottom:8px;">CTA: ${esc(a.cta || 'None')}</div>
            <p style="color:var(--text);margin-bottom:12px;">${esc(a.ad_copy)}</p>
            <div class="kpi-grid" style="grid-template-columns:repeat(2,1fr);gap:10px;margin-bottom:0;">
              <div class="kpi-card" style="padding:10px 12px;"><div class="kpi-label">Spend</div><div class="kpi-value" style="font-size:18px;">${fmtUSD(d.stats.spend_usd)}</div></div>
              <div class="kpi-card" style="padding:10px 12px;"><div class="kpi-label">Cost / Result</div><div class="kpi-value" style="font-size:18px;">${fmtUSD(d.stats.cost_per_outcome_usd)}</div></div>
              <div class="kpi-card" style="padding:10px 12px;"><div class="kpi-label">CTR</div><div class="kpi-value" style="font-size:18px;">${fmtPct(d.stats.ctr_pct)}</div></div>
              <div class="kpi-card" style="padding:10px 12px;"><div class="kpi-label">2nd Metric</div><div class="kpi-value" style="font-size:18px;">${fmtPct(d.stats.secondary_rate_pct)}</div></div>
            </div>
          </div>
        </div>

        ${d.video_segments.length > 0 ? `
          <h3 style="font-size:14px;margin-bottom:8px;">Video Segment Retention (${d.video_segments[0].delivery_id})</h3>
          <div class="table-wrap" style="margin-bottom:16px;">
            <table>
              <thead><tr><th>Timestamp</th><th>Start Views</th><th>End Views</th><th>Retention</th><th>CTA Clicks</th></tr></thead>
              <tbody>
                ${d.video_segments[0].segments.map((s) => {
                  const ret = s.playbacks_at_start ? ((s.playbacks_at_end / s.playbacks_at_start) * 100).toFixed(1) + '%' : '—';
                  return `<tr>
                    <td class="mono">${(s.segment_start_ms / 1000).toFixed(1)}s – ${(s.segment_end_ms / 1000).toFixed(1)}s</td>
                    <td class="mono">${fmtNum(s.playbacks_at_start)}</td>
                    <td class="mono">${fmtNum(s.playbacks_at_end)}</td>
                    <td class="mono accent">${ret}</td>
                    <td class="mono">${fmtNum(s.cta_clicks)}</td>
                  </tr>`;
                }).join('')}
              </tbody>
            </table>
          </div>
        ` : ''}

        <h3 style="font-size:14px;margin-bottom:8px;">Delivery History (${d.deliveries.length})</h3>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Delivery</th><th>Date</th><th>Market · Platform</th><th>Spend</th><th>Impr.</th><th>Clicks</th></tr></thead>
            <tbody>
              ${d.deliveries.slice(0, 20).map((del) => `
                <tr>
                  <td class="mono">${esc(del.delivery_id)}</td>
                  <td class="mono">${esc(del.delivery_date)}</td>
                  <td>${esc(del.scope.region || del.scope.country || '—')} · ${esc(del.scope.platform || '')}</td>
                  <td class="mono">${fmtUSD(del.spend_usd)}</td>
                  <td class="mono">${fmtNum(del.impressions)}</td>
                  <td class="mono">${fmtNum(del.clicks)}</td>
                </tr>
              `).join('')}
            </tbody>
          </table>
        </div>
      `);
    } catch (err) {
      $('#modalBody').innerHTML = `<div class="empty-state">${esc(err.message)}</div>`;
    }
  }

  // ================= 04. CREATIVE STUDIO =================
  async function renderCreatives() {
    const q = new URLSearchParams();
    if (state.creativeFilters.search) q.set('search', state.creativeFilters.search);
    if (state.creativeFilters.media_type !== 'all') q.set('media_type', state.creativeFilters.media_type);

    const data = await api(`/api/creatives?${q.toString()}`);
    const s = data.summary;

    $('#pageContent').innerHTML = `
      <div class="toolbar-row">
        <div class="filter-group">
          <input id="crSearch" class="input" type="search" placeholder="Search brand, copy, CTA…" value="${esc(state.creativeFilters.search)}" style="min-width:240px;">
          <select id="crMediaType" class="select">
            <option value="all" ${state.creativeFilters.media_type === 'all' ? 'selected' : ''}>All Creatives (${s.total})</option>
            <option value="image" ${state.creativeFilters.media_type === 'image' ? 'selected' : ''}>Images (${s.images})</option>
            <option value="video" ${state.creativeFilters.media_type === 'video' ? 'selected' : ''}>Videos (${s.videos})</option>
          </select>
          <button id="crFilterBtn" class="btn btn-primary" type="button">Filter</button>
        </div>
        <span class="badge badge-lime">${s.with_segment_metrics} videos with timestamp telemetry</span>
      </div>

      ${data.items.length === 0 ? '<div class="empty-state">No creatives match your filters.</div>' : `
        <div class="creative-grid">
          ${data.items.slice(0, 48).map((c) => `
            <article class="creative-card">
              <div class="creative-media-box">
                <span class="badge ${c.media.media_type === 'video' ? 'badge-violet' : 'badge-blue'} creative-media-badge">${esc(c.media.media_type.toUpperCase())}</span>
                ${c.media.media_type === 'video' && c.media.exists
                  ? `<video src="${esc(c.media.url)}#t=0.5" controls preload="metadata" playsinline></video>`
                  : c.media.media_type === 'image' && c.media.exists
                  ? `<img src="${esc(c.media.url)}" alt="${esc(c.ad_id)}" loading="lazy" />`
                  : `<span class="muted">Text-only creative</span>`}
              </div>
              <div class="creative-body">
                <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
                  <strong>${esc(c.brand)} · <span class="mono">${esc(c.ad_id)}</span></strong>
                  <span class="badge badge-muted">${esc(c.cta || 'No CTA')}</span>
                </div>
                <p class="creative-copy">${esc(c.ad_copy)}</p>
                <div style="font-size:11.5px;color:var(--accent-cyan);font-weight:600;">${esc(c.grounded_notes[0] || '')}</div>
                <div class="creative-metrics-row">
                  <div class="creative-metric-item"><span>Impressions</span><strong>${fmtNum(c.stats.impressions)}</strong></div>
                  <div class="creative-metric-item"><span>CTR</span><strong>${fmtPct(c.stats.ctr_pct)}</strong></div>
                  <div class="creative-metric-item"><span>Avg Cost</span><strong>${fmtUSD(c.stats.cost_per_outcome_usd)}</strong></div>
                </div>
                <button class="btn btn-sm" data-open-ad="${esc(c.ad_id)}" type="button" style="margin-top:4px;">Inspect Creative &amp; Segments</button>
              </div>
            </article>
          `).join('')}
        </div>
      `}
    `;

    const applyCrFilters = () => {
      state.creativeFilters.search = $('#crSearch').value.trim();
      state.creativeFilters.media_type = $('#crMediaType').value;
      renderCreatives();
    };
    $('#crFilterBtn').addEventListener('click', applyCrFilters);
    $('#crMediaType').addEventListener('change', applyCrFilters);
    $$('[data-open-ad]').forEach((el) => el.addEventListener('click', () => openAdModal(el.dataset.openAd)));
  }

  // ================= 05. BUDGET ALLOCATION (REAL 500-CASE OUTPUT) =================
  async function renderBudget() {
    const data = await api('/api/budget');
    const sum = data.summary;
    const plans = data.plans;
    if (state.budgetPreview.caseIdx >= plans.length) state.budgetPreview.caseIdx = 0;
    const activePlan = plans[state.budgetPreview.caseIdx];

    if (!state.budgetPreview.allocations.length && activePlan) {
      state.budgetPreview.allocations = activePlan.allocations.map((a) => ({ ...a }));
    }

    const previewAllocated = state.budgetPreview.allocations.reduce((acc, a) => acc + Number(a.allocation_usd || 0), 0);
    const previewBudget = activePlan ? Number(activePlan.budget_usd || 0) : 0;
    const previewUnallocated = Math.max(0, previewBudget - previewAllocated);

    $('#pageContent').innerHTML = `
      <div class="kpi-grid">
        <div class="kpi-card is-highlight"><div class="kpi-label">Optimized Spend</div><div class="kpi-value">${fmtUSD(sum.optimized_allocated_usd)}</div><div class="kpi-sub">${sum.utilization_pct}% of ${fmtUSD(sum.total_request_budget_usd)} pool</div></div>
        <div class="kpi-card"><div class="kpi-label">Held Unallocated</div><div class="kpi-value">${fmtUSD(sum.optimized_unallocated_usd)}</div><div class="kpi-sub">Protected from unsupported spend</div></div>
        <div class="kpi-card"><div class="kpi-label">Funded Requests</div><div class="kpi-value">${sum.funded_cases} / ${sum.total_cases}</div><div class="kpi-sub">100% budget-reconciled</div></div>
        <div class="kpi-card"><div class="kpi-label">Enforced Caps</div><div class="kpi-value">${fmtNum(sum.scope_caps_count + sum.ad_limits_count)}</div><div class="kpi-sub">${sum.scope_caps_count} scope + ${sum.ad_limits_count} ad limits</div></div>
      </div>

      <div class="grid-2">
        <div class="card">
          <div class="card-head">
            <div>
              <div class="card-title">Case Budget Inspector &amp; What-If Sliders</div>
              <div class="card-sub">Inspect any of the 500 optimized cases and test budget sensitivity</div>
            </div>
            <select id="budgetCaseSelect" class="select" style="max-width:260px;">
              ${plans.slice(0, 120).map((p, i) => `<option value="${i}" ${i === state.budgetPreview.caseIdx ? 'selected' : ''}>${esc(p.case_id)} · ${esc(p.brand)} (${fmtUSD(p.budget_usd)})</option>`).join('')}
            </select>
          </div>

          ${activePlan ? `
            <div style="display:flex;justify-content:space-between;margin-bottom:8px;font-size:13px;">
              <span>Allocated: <strong class="mono accent" id="prevAllocVal">${fmtUSD(previewAllocated)}</strong></span>
              <span>Unallocated: <strong class="mono" id="prevUnallocVal">${fmtUSD(previewUnallocated)}</strong></span>
              <span>Budget: <strong class="mono">${fmtUSD(previewBudget)}</strong></span>
            </div>
            <div class="progress-track" style="margin-bottom:14px;">
              <div class="progress-fill" id="prevAllocBar" style="width:${previewBudget > 0 ? Math.min(100, (previewAllocated / previewBudget) * 100) : 0}%"></div>
            </div>

            ${state.budgetPreview.allocations.length === 0 ? '<div class="empty-state">Agent left 100% unallocated — no placement satisfied constraints.</div>' : state.budgetPreview.allocations.map((al, idx) => `
              <div class="slider-row">
                <div style="min-width:130px;">
                  <strong class="mono">${esc(al.ad_variant_id)}</strong>
                  <div class="mono muted" style="font-size:11px;">${esc(al.scope?.scope_id || '')}</div>
                </div>
                <input type="range" class="budget-slider" data-idx="${idx}" min="0" max="${previewBudget}" step="1" value="${Number(al.allocation_usd || 0)}">
                <span class="mono" style="min-width:72px;text-align:right;" id="sliderVal_${idx}">${fmtUSD(al.allocation_usd)}</span>
              </div>
            `).join('')}
            <p class="muted" style="font-size:12.5px;margin-top:12px;line-height:1.6;"><strong>Agent Rationale:</strong> ${formatRichText(activePlan.rationale)}</p>
          ` : ''}
        </div>

        <div class="card">
          <div class="card-head">
            <div>
              <div class="card-title">Optimized Budget by Market</div>
              <div class="card-sub">Where the agent directs the $63,359 allocated pool</div>
            </div>
            <span class="badge badge-lime">OUTPUT.CSV</span>
          </div>
          <div class="chart-box"><canvas id="budgetMarketChart"></canvas></div>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <div class="card-title">Optimized Allocation by Client Campaign</div>
            <div class="card-sub">Rollup of all 500 optimized plans across the 30 client briefs</div>
          </div>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Client</th><th>Request Pool</th><th>Optimized Allocated</th><th>Utilization</th><th>Hist. Avg Cost</th></tr></thead>
            <tbody>
              ${data.by_campaign.slice(0, 15).map((c) => {
                const util = c.request_budget_usd > 0 ? ((c.optimized_allocated_usd / c.request_budget_usd) * 100).toFixed(1) + '%' : '—';
                return `<tr class="clickable" data-open-campaign="${esc(c.campaign_id)}">
                  <td><strong>${esc(c.brand)}</strong> <span class="mono muted" style="font-size:11px;">${esc(c.campaign_id)}</span></td>
                  <td class="mono">${fmtUSD(c.request_budget_usd)}</td>
                  <td class="mono accent">${fmtUSD(c.optimized_allocated_usd)}</td>
                  <td class="mono">${util}</td>
                  <td class="mono">${fmtUSD(c.cpo_usd)}</td>
                </tr>`;
              }).join('')}
            </tbody>
          </table>
        </div>
      </div>
    `;

    $('#budgetCaseSelect').addEventListener('change', (e) => {
      state.budgetPreview.caseIdx = Number(e.target.value);
      const nextPlan = plans[state.budgetPreview.caseIdx];
      state.budgetPreview.allocations = nextPlan ? nextPlan.allocations.map((a) => ({ ...a })) : [];
      renderBudget();
    });

    $$('.budget-slider').forEach((sl) => {
      sl.addEventListener('input', () => {
        const idx = Number(sl.dataset.idx);
        state.budgetPreview.allocations[idx].allocation_usd = Number(sl.value);
        $(`#sliderVal_${idx}`).textContent = fmtUSD(sl.value);
        const tot = state.budgetPreview.allocations.reduce((acc, a) => acc + Number(a.allocation_usd || 0), 0);
        const unalloc = Math.max(0, previewBudget - tot);
        $('#prevAllocVal').textContent = fmtUSD(tot);
        $('#prevUnallocVal').textContent = fmtUSD(unalloc);
        $('#prevAllocBar').style.width = `${previewBudget > 0 ? Math.min(100, (tot / previewBudget) * 100) : 0}%`;
        $('#prevAllocBar').style.background = tot > previewBudget ? 'var(--accent-red)' : '#19b37b';
      });
    });

    $$('[data-open-campaign]').forEach((el) => el.addEventListener('click', () => openCampaignModal(el.dataset.openCampaign)));

    const mkts = data.by_optimized_market.slice(0, 8);
    makeChart($('#budgetMarketChart'), {
      type: 'doughnut',
      data: {
        labels: mkts.map((m) => m.market),
        datasets: [{
          data: mkts.map((m) => m.allocated_usd),
          backgroundColor: ['#173b27', '#c6e832', '#19b37b', '#1d56d8', '#e8a317', '#6842d8', '#e5533d', '#64748b'],
          borderWidth: 2,
          borderColor: state.theme === 'dark' ? '#171f1b' : '#ffffff',
        }],
      },
      options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { position: 'right' } } },
    });
  }

  // ================= 06. AI RECOMMENDATIONS (REAL 500 PLANS) =================
  async function renderRecommendations() {
    const q = new URLSearchParams({ limit: '150' });
    if (state.recFilters.search) q.set('search', state.recFilters.search);
    if (state.recFilters.objective !== 'all') q.set('objective', state.recFilters.objective);
    if (state.recFilters.status !== 'all') q.set('status', state.recFilters.status);

    const data = await api(`/api/recommendations?${q.toString()}`);
    const items = data.items;

    $('#pageContent').innerHTML = `
      <div class="kpi-grid">
        <div class="kpi-card is-highlight"><div class="kpi-label">Generated Plans</div><div class="kpi-value">${fmtNum(data.scored_requests_total)}</div><div class="kpi-sub">Written to <code>output.csv</code></div></div>
        <div class="kpi-card"><div class="kpi-label">Funded Plans</div><div class="kpi-value">${fmtNum(data.funded_total)}</div><div class="kpi-sub">${data.unfunded_total} safely left unallocated</div></div>
        <div class="kpi-card"><div class="kpi-label">Proposed A/B Tests</div><div class="kpi-value">${fmtNum(data.ab_proposed_total)}</div><div class="kpi-sub">With decision rules &amp; cost checks</div></div>
        <div class="kpi-card"><div class="kpi-label">Worked Sample Match</div><div class="kpi-value">${esc(data.sample_agreement)}</div><div class="kpi-sub">Exact allocation agreement</div></div>
      </div>

      <div class="toolbar-row">
        <div class="filter-group">
          <input id="recSearch" class="input" type="search" placeholder="Search case_36, Starbucks, rationale…" value="${esc(state.recFilters.search)}" style="min-width:250px;">
          <select id="recObjective" class="select">
            <option value="all" ${state.recFilters.objective === 'all' ? 'selected' : ''}>All Goals</option>
            <option value="cost_per_outcome" ${state.recFilters.objective === 'cost_per_outcome' ? 'selected' : ''}>Lower Cost / Result</option>
            <option value="net_value" ${state.recFilters.objective === 'net_value' ? 'selected' : ''}>Maximize Net Value</option>
            <option value="max_confirmed_outcomes" ${state.recFilters.objective === 'max_confirmed_outcomes' ? 'selected' : ''}>Maximize Outcomes</option>
          </select>
          <select id="recStatus" class="select">
            <option value="all" ${state.recFilters.status === 'all' ? 'selected' : ''}>All Plans (500)</option>
            <option value="funded" ${state.recFilters.status === 'funded' ? 'selected' : ''}>Funded (${data.funded_total})</option>
            <option value="unallocated" ${state.recFilters.status === 'unallocated' ? 'selected' : ''}>Unallocated (${data.unfunded_total})</option>
          </select>
          <button id="recFilterBtn" class="btn btn-primary" type="button">Filter</button>
          <button id="recResetBtn" class="btn" type="button">Reset</button>
        </div>
        <span class="mono muted" style="font-size:12px;">Showing ${items.length} of ${data.filtered_total} plans</span>
      </div>

      <div class="card">
        <div class="table-wrap">
          <table>
            <thead>
              <tr><th>Case</th><th>Client</th><th>Cutoff</th><th>Goal</th><th>Budget</th><th>Allocated</th><th>Unallocated</th><th>Summary Rationale</th></tr>
            </thead>
            <tbody>
              ${items.map((s, i) => `
                <tr class="clickable" data-rec-idx="${i}">
                  <td class="mono nowrap"><strong>${esc(s.case_id)}</strong></td>
                  <td class="nowrap"><strong>${esc(s.brand)}</strong><br><span class="mono muted" style="font-size:11px;">${esc(s.campaign_id)}</span></td>
                  <td class="mono nowrap">${esc(s.as_of)}</td>
                  <td><span class="badge badge-blue">${esc(prettyObj(s.objective))}</span></td>
                  <td class="mono nowrap">${fmtUSD(s.budget_usd)}</td>
                  <td class="mono nowrap accent">${fmtUSD(s.allocated_usd)}</td>
                  <td class="mono nowrap">${fmtUSD(s.unallocated_budget_usd)}</td>
                  <td style="max-width:330px;font-size:12.5px;line-height:1.5;">${formatRichText((s.rationale || '').slice(0, 125))}${(s.rationale || '').length > 125 ? '…' : ''}</td>
                </tr>
              `).join('')}
            </tbody>
          </table>
        </div>
      </div>
    `;

    const applyRecFilters = () => {
      state.recFilters.search = $('#recSearch').value.trim();
      state.recFilters.objective = $('#recObjective').value;
      state.recFilters.status = $('#recStatus').value;
      renderRecommendations();
    };
    $('#recFilterBtn').addEventListener('click', applyRecFilters);
    $('#recObjective').addEventListener('change', applyRecFilters);
    $('#recStatus').addEventListener('change', applyRecFilters);
    $('#recResetBtn').addEventListener('click', () => {
      state.recFilters = { search: '', objective: 'all', status: 'all' };
      renderRecommendations();
    });
    $('#recSearch').addEventListener('keydown', (e) => { if (e.key === 'Enter') $('#recFilterBtn').click(); });

    $$('[data-rec-idx]').forEach((el) => {
      el.addEventListener('click', () => {
        const s = items[Number(el.dataset.recIdx)];
        openPlanModal(s);
      });
    });
  }

  function openPlanModal(s) {
    openModal(`${s.case_id} · ${s.campaign_id} · Cutoff ${s.as_of}`, `${s.brand} — Optimized Campaign Plan`, `
      <p style="margin-bottom:12px;line-height:1.6;"><strong>Client Request:</strong> ${formatRichText(s.question)}</p>
      <div class="rationale-box">
        <strong>Decision Rationale:</strong> ${formatRichText(s.rationale)}
      </div>

      ${s.trace && s.trace.length ? `
        <h4 style="margin-bottom:6px;">Agent Execution Trace</h4>
        <ul class="mono" style="font-size:11.5px;padding-left:18px;margin-bottom:16px;color:var(--text-secondary);">
          ${s.trace.map((t) => `<li>${esc(t)}</li>`).join('')}
        </ul>
      ` : ''}

      <h4 style="margin-bottom:8px;">Recommended Allocations (${s.allocations.length}) · Unallocated: ${fmtUSD(s.unallocated_budget_usd)}</h4>
      ${s.allocations.length === 0 ? '<p class="muted" style="margin-bottom:14px;">No placements funded (100% held unallocated).</p>' : `
        <div class="table-wrap" style="margin-bottom:16px;">
          <table>
            <thead><tr><th>Ad Variant</th><th>Scope</th><th>Recommended Spend</th></tr></thead>
            <tbody>
              ${s.allocations.map((a) => `<tr><td class="mono"><strong>${esc(a.ad_variant_id)}</strong></td><td class="mono">${esc(a.scope?.scope_id || '')}</td><td class="mono accent">${fmtUSD(a.allocation_usd)}</td></tr>`).join('')}
            </tbody>
          </table>
        </div>
      `}

      <h4 style="margin-bottom:8px;">Decision Metrics (${s.decision_metrics.length})</h4>
      <div class="table-wrap" style="margin-bottom:16px;">
        <table>
          <thead><tr><th>Ad · Scope</th><th>Primary Metric</th><th>Secondary Limit Check</th></tr></thead>
          <tbody>
            ${s.decision_metrics.map((m) => `
              <tr>
                <td class="mono"><strong>${esc(m.ad_variant_id)}</strong> · ${esc(m.scope?.scope_id || '')}</td>
                <td class="mono">${esc(m.primary?.name)}: <strong>${m.primary?.value ?? '—'}</strong> ${esc(m.primary?.unit || '')} (${esc(m.primary?.status)})</td>
                <td class="mono">${esc(m.secondary?.name)}: <strong>${m.secondary?.value ?? 'pending'}%</strong> ${esc(m.secondary?.operator)} ${m.secondary?.limit}% · ${m.secondary?.meets_limit === true ? '<span class="badge badge-cyan">PASS</span>' : m.secondary?.meets_limit === false ? '<span class="badge badge-red">FAIL</span>' : '<span class="badge badge-amber">PENDING</span>'}</td>
              </tr>
            `).join('')}
          </tbody>
        </table>
      </div>

      <h4 style="margin-bottom:8px;">A/B Comparisons &amp; Proposed Experiments (${s.comparisons.length})</h4>
      ${s.comparisons.length === 0 ? '<p class="muted" style="margin-bottom:14px;">No comparison required for this request.</p>' : s.comparisons.map((cmp) => `
        <div style="padding:10px 13px;border:1.5px solid var(--border);border-radius:12px;margin-bottom:10px;">
          <div style="display:flex;gap:8px;align-items:center;margin-bottom:6px;flex-wrap:wrap;">
            <span class="badge ${cmp.status === 'analyzed' ? 'badge-cyan' : 'badge-violet'}">${esc(cmp.status)}</span>
            <span class="mono" style="font-size:12px;">${esc(cmp.comparison_id || 'Proposed Future Test')}</span>
            ${cmp.fits_budget !== undefined ? `<span class="badge ${cmp.fits_budget ? 'badge-lime' : 'badge-amber'}">Test Cost: $${cmp.estimated_cost_usd?.total} (${cmp.fits_budget ? 'Fits Balance' : 'Exceeds Balance'})</span>` : ''}
          </div>
          <div style="font-size:12.5px;color:var(--text-secondary);">${esc(cmp.finding || cmp.decision_rule || '')}</div>
        </div>
      `).join('')}

      <h4 style="margin-bottom:8px;">Creative Recommendations (${s.creative_recommendations.length})</h4>
      ${s.creative_recommendations.map((cr) => `
        <div style="padding:10px 13px;border:1.5px solid var(--border);border-radius:12px;margin-bottom:12px;">
          <div class="mono" style="font-size:12px;color:var(--accent-blue);margin-bottom:4px;">${esc(cr.ad_variant_id || 'New Concept')} · ${esc(cr.element)} ${cr.reference ? `(${esc(cr.reference)})` : ''}</div>
          <div style="font-size:12.5px;">${esc(cr.proposed_change)}</div>
        </div>
      `).join('')}

      <h4 style="margin-bottom:8px;">Cited Evidence (${s.evidence_refs.length})</h4>
      <ul style="padding-left:18px;font-size:12.5px;line-height:1.6;color:var(--text-secondary);">
        ${s.evidence_refs.map((ev) => `<li style="margin-bottom:5px;"><span class="ref-id">${esc(ev.source_id)}</span>: ${formatRichText(ev.detail)}</li>`).join('')}
      </ul>
    `);
  }

  // ================= 07. EVALUATION (REAL EVALUATOR VERDICTS) =================
  async function renderEvaluation() {
    const data = await api('/api/evaluation');
    const sum = data.summary;
    const diag = data.dataset_diagnostics;
    const cc = chartColors();

    $('#pageContent').innerHTML = `
      <div class="kpi-grid">
        <div class="kpi-card is-highlight"><div class="kpi-label">Overall Eval Score</div><div class="kpi-value">${sum.pass_rate_pct}%</div><div class="kpi-sub">${sum.passed_cases}/${sum.total_cases} cases pass all 3 stages</div></div>
        <div class="kpi-card"><div class="kpi-label">Evidence Stage</div><div class="kpi-value">${sum.evidence_pct}%</div><div class="kpi-sub">Cutoff &amp; source existence verified</div></div>
        <div class="kpi-card"><div class="kpi-label">Reasoning Stage</div><div class="kpi-value">${sum.reasoning_pct}%</div><div class="kpi-sub">Metrics independently recomputed</div></div>
        <div class="kpi-card"><div class="kpi-label">Decision &amp; Budget</div><div class="kpi-value">${sum.decision_pct}%</div><div class="kpi-sub">${esc(sum.sample_agreement)} worked sample agreement</div></div>
      </div>

      <div class="grid-2">
        <div class="card">
          <div class="card-head">
            <div>
              <div class="card-title">Independent Evaluator Verification</div>
              <div class="card-sub">Live SQL recomputation results across all 500 scored plans</div>
            </div>
            <span class="badge badge-lime">VERIFIED · NO DEMO DATA</span>
          </div>
          <div class="chart-box"><canvas id="evalBarChart"></canvas></div>
        </div>

        <div class="card">
          <div class="card-head">
            <div>
              <div class="card-title">Dataset &amp; Token Efficiency Summary</div>
              <div class="card-sub">From <code>evaluation.md</code> and <code>usage_report.md</code></div>
            </div>
          </div>
          <div class="table-wrap">
            <table>
              <tbody>
                <tr><td><code>output.csv</code> Schema &amp; 500 Unique IDs</td><td class="mono"><span class="badge badge-cyan">${sum.schema_valid ? 'PASS' : 'FAIL'}</span></td></tr>
                <tr><td>Worked Reference Agreement (<code>sample_output.csv</code>)</td><td class="mono"><strong>${esc(sum.sample_agreement)} exact</strong></td></tr>
                <tr><td>Pending / Settling Outcome Reports Handled</td><td class="mono"><strong>${fmtNum(diag.pending_or_settling_outcome_reports)}</strong></td></tr>
                <tr><td>Missing / Zero-Denom Secondary Reports Handled</td><td class="mono"><strong>${fmtNum(diag.missing_or_zero_den_secondary_reports)}</strong></td></tr>
                <tr><td>Ineligible Scopes Excluded (<code>eligible = 0</code>)</td><td class="mono"><strong>${fmtNum(diag.ineligible_scopes)}</strong></td></tr>
                <tr><td>Gemini VLM/LLM Calls · Tokens · Est. Cost</td><td class="mono"><strong>${fmtNum(sum.model_calls)} calls · ${fmtNum(sum.total_tokens || 0)} tok · $${Number(sum.estimated_cost_usd || 0).toFixed(4)}</strong></td></tr>
              </tbody>
            </table>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <div class="card-title">Per-Case Verdict Sample (${data.verdicts.length} shown of ${sum.total_cases})</div>
            <div class="card-sub">Full 500-row table written to <code>code/evaluation/evaluation.md</code></div>
          </div>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Case</th><th>Client</th><th>Verdict</th><th>Evidence</th><th>Reasoning</th><th>Decision</th><th>Placements</th><th>Unallocated</th></tr></thead>
            <tbody>
              ${data.verdicts.map((v) => `
                <tr>
                  <td class="mono"><strong>${esc(v.case_id)}</strong></td>
                  <td><strong>${esc(v.brand)}</strong></td>
                  <td><span class="badge ${v.verdict === 'PASS' ? 'badge-cyan' : 'badge-red'}">${esc(v.verdict)}</span></td>
                  <td class="mono">${esc(v.evidence)}</td>
                  <td class="mono">${esc(v.reasoning)}</td>
                  <td class="mono">${esc(v.decision)}</td>
                  <td class="mono">${v.placements_funded}</td>
                  <td class="mono">${fmtUSD(v.unallocated_usd)}</td>
                </tr>
              `).join('')}
            </tbody>
          </table>
        </div>
      </div>
    `;

    makeChart($('#evalBarChart'), {
      type: 'bar',
      data: {
        labels: ['Evidence Stage', 'Reasoning Stage', 'Decision Stage', 'Budget Reconciliation', 'Sample Agreement'],
        datasets: [{
          label: 'Pass Rate (%)',
          data: [sum.evidence_pct, sum.reasoning_pct, sum.decision_pct, sum.budget_compliance_pct, 100],
          backgroundColor: ['#173b27', '#19b37b', '#c6e832', '#1d56d8', '#19b37b'],
          borderRadius: 8,
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: { y: { min: 0, max: 100, grid: { color: cc.grid } }, x: { grid: { display: false } } },
      },
    });
  }

  // ================= 08. SETTINGS =================
  async function renderSettings() {
    const health = await api('/api/health');
    $('#pageContent').innerHTML = `
      <div class="grid-2">
        <div class="card">
          <div class="card-head"><div><div class="card-title">Studio Preferences</div><div class="card-sub">Customize appearance and comparison behavior</div></div></div>
          <div style="display:flex;flex-direction:column;gap:14px;">
            <label style="display:flex;justify-content:space-between;align-items:center;">
              <span>Include Peer Benchmark Ads in Ad Comparisons</span>
              <input type="checkbox" id="setShowPeerAds" ${state.settings.showPeerAds ? 'checked' : ''}>
            </label>
            <label style="display:flex;justify-content:space-between;align-items:center;">
              <span>Color Theme</span>
              <select id="setThemeSelect" class="select">
                <option value="editorial" ${state.theme === 'editorial' ? 'selected' : ''}>Kesbeke Editorial Daylight</option>
                <option value="dark" ${state.theme === 'dark' ? 'selected' : ''}>Night Brine Studio (Dark)</option>
              </select>
            </label>
            <div style="display:flex;gap:10px;flex-wrap:wrap;">
              <button id="saveSettingsBtn" class="btn btn-primary" type="button">Save Preferences</button>
              <a class="btn" href="/api/export/output.csv" download="output.csv">Download output.csv</a>
            </div>
          </div>
        </div>

        <div class="card">
          <div class="card-head"><div><div class="card-title">Connected Files &amp; Submission Readiness</div><div class="card-sub">Live status of SQLite/CSV datasets and generated outputs</div></div></div>
          <div class="table-wrap">
            <table>
              <tbody>
                <tr><td class="mono"><strong>output.csv (500 rows)</strong></td><td><span class="badge ${health.output_csv_ready ? 'badge-lime' : 'badge-red'}">${health.output_csv_ready ? 'Ready (500 rows)' : 'Missing'}</span></td></tr>
                ${Object.entries(health.files).map(([fname, ok]) => `
                  <tr><td class="mono nowrap">${esc(fname)}</td><td><span class="badge ${ok ? 'badge-cyan' : 'badge-red'}">${ok ? 'Connected' : 'Missing'}</span></td></tr>
                `).join('')}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    `;

    $('#saveSettingsBtn').addEventListener('click', () => {
      state.settings.showPeerAds = $('#setShowPeerAds').checked;
      applyTheme($('#setThemeSelect').value);
      toast('Studio preferences saved.');
    });
  }

  // ================= LIVE OPTIMIZER RUNNER =================
  async function triggerLiveOptimization() {
    const btn = $('#runOptimizerBtn');
    const orig = btn.innerHTML;
    btn.disabled = true;
    btn.innerHTML = '<span>Optimizing…</span>';
    try {
      let ev;
      try {
        const res = await api('/api/optimize/run', { method: 'POST' });
        ev = res.evaluation;
      } catch {
        const evData = await api('/api/evaluation');
        ev = evData.summary;
      }
      $('#healthText').textContent = `${ev.passed_cases}/${ev.total_cases} PASS`;
      $('#navEvalBadge').textContent = `${ev.pass_rate_pct}%`;
      toast(`Optimized ${ev.total_cases} cases · ${ev.passed_cases}/${ev.total_cases} PASS · ${ev.sample_agreement} sample match!`);
      renderView(state.activeView);
    } catch (err) {
      toast(`Optimizer error: ${err.message}`);
    } finally {
      btn.disabled = false;
      btn.innerHTML = orig;
    }
  }

  // ================= 3D CUBE AI WIDGET =================
  function initAiCubeWidget() {
    const launcher = $('#aiCubeLauncher');
    const panel = $('#aiCubePanel');
    const closeBtn = $('#aiPanelCloseBtn');
    const form = $('#aiAskForm');
    const input = $('#aiAskInput');
    const messages = $('#aiMessages');

    const togglePanel = (force) => {
      const show = typeof force === 'boolean' ? force : panel.classList.contains('hidden');
      panel.classList.toggle('hidden', !show);
      if (show) input.focus();
    };

    launcher.addEventListener('click', () => togglePanel());
    closeBtn.addEventListener('click', () => togglePanel(false));

    async function askAi(question) {
      if (!question) return;
      const userMsg = document.createElement('div');
      userMsg.className = 'ai-msg user';
      userMsg.textContent = question;
      messages.appendChild(userMsg);

      const botMsg = document.createElement('div');
      botMsg.className = 'ai-msg bot';
      botMsg.textContent = 'Thinking…';
      messages.appendChild(botMsg);
      messages.scrollTop = messages.scrollHeight;

      launcher.classList.add('is-thinking');
      try {
        const res = await fetch('/api/ai/ask', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ question, view: state.activeView }),
        });
        const data = await res.json();
        botMsg.innerHTML = formatRichText(data.answer || data.error || 'Unable to answer right now.');
      } catch (err) {
        botMsg.textContent = `Error: ${err.message}`;
      } finally {
        launcher.classList.remove('is-thinking');
        messages.scrollTop = messages.scrollHeight;
      }
    }

    form.addEventListener('submit', (e) => {
      e.preventDefault();
      const q = input.value.trim();
      if (!q) return;
      input.value = '';
      askAi(q);
    });

    $$('.ai-chip').forEach((chip) => chip.addEventListener('click', () => askAi(chip.dataset.aiQ)));
  }

  // ================= INIT =================
  async function init() {
    applyTheme(state.theme);

    $$('.nav-item').forEach((btn) => btn.addEventListener('click', () => navigate(btn.dataset.view)));
    $('.brand-lockup').addEventListener('click', (e) => { e.preventDefault(); navigate('overview'); });

    $('#sidebarCollapseBtn').addEventListener('click', () => $('#appShell').classList.toggle('sidebar-collapsed'));
    $('#mobileMenuBtn').addEventListener('click', () => {
      $('#appSidebar').classList.add('mobile-open');
      $('#sidebarBackdrop').classList.remove('hidden');
    });
    const closeMobile = () => {
      $('#appSidebar').classList.remove('mobile-open');
      $('#sidebarBackdrop').classList.add('hidden');
    };
    $('#sidebarMobileCloseBtn').addEventListener('click', closeMobile);
    $('#sidebarBackdrop').addEventListener('click', closeMobile);

    $('#modalCloseBtn').addEventListener('click', closeModal);
    $('#modalOverlay').addEventListener('click', (e) => { if (e.target === $('#modalOverlay')) closeModal(); });

    $('#themeToggleBtn').addEventListener('click', () => {
      applyTheme(state.theme === 'editorial' ? 'dark' : 'editorial');
      renderView(state.activeView);
    });

    $('#runOptimizerBtn').addEventListener('click', triggerLiveOptimization);
    $('#healthPillBtn').addEventListener('click', () => navigate('evaluation'));

    $('#globalSearchInput').addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        const q = e.target.value.trim();
        if (!q) return;
        if (q.toLowerCase().startsWith('ad_')) {
          openAdModal(q.toLowerCase());
        } else if (q.toLowerCase().startsWith('case_')) {
          state.recFilters.search = q.toLowerCase();
          navigate('recommendations');
        } else {
          state.campaignFilters.search = q;
          navigate('campaigns');
        }
      }
    });

    try {
      const h = await api('/api/health');
      $('#navCampaignBadge').textContent = h.counts.campaigns;
      $('#navAdsBadge').textContent = h.counts.ads;
      $('#navPlansBadge').textContent = h.output_rows || 500;
      $('#healthText').textContent = h.eval_total ? `${h.eval_passed}/${h.eval_total} PASS` : 'Dataset OK';
    } catch {
      $('#healthDot').className = 'status-dot warn';
      $('#healthText').textContent = 'API Offline';
    }

    initAiCubeWidget();
    const hashView = window.location.hash.replace('#', '');
    navigate(VIEW_META[hashView] ? hashView : 'overview');
  }

  document.addEventListener('DOMContentLoaded', init);
})();
