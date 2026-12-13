// Fraud Detection dashboard. Plain JS, no build step.
// Talks to the dashboard API (/api/...). On GitHub Pages there is no server: static-data.js
// provides recorded data and rules.js runs the live rule table in the browser (see mockApi).
const $ = (s) => document.querySelector(s);
const fmt = (n) => Number(n).toLocaleString('en-US');
const money = (n) => '$' + Number(n).toLocaleString('en-US', Number.isInteger(+n) ? {} : {minimumFractionDigits: 2, maximumFractionDigits: 2});
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'})[c]);
const msText = (ms) => (ms < 0.1 ? '<0.1 ms' : `${ms} ms`);
const TONE = {allow: 'green', review: 'amber', block: 'red'};
const LABEL = {allow: 'Approved', review: 'Review', block: 'Declined'};
const ACT = {allow: 'Approve', review: 'Review', block: 'Decline'};
const CHANNEL = {card_present: 'In store', card_not_present: 'Online card', bank_transfer: 'Bank transfer'};
const BANK = '<svg viewBox="0 0 24 24"><path d="M12 2 3 7v2h18V7zM5 10h2v7H5zm4 0h2v7H9zm4 0h2v7h-2zm4 0h2v7h-2zM3 18h18v3H3z"/></svg>';
const STATIC = typeof window.STATIC_DATA !== 'undefined';

async function api(path, body) {
  if (STATIC) return mockApi(path, body);
  const res = await fetch(path, body === undefined ? {} : {
    method: 'POST', headers: {'content-type': 'application/json'}, body: JSON.stringify(body),
  });
  if (!res.ok) {
    const msg = (await res.json().catch(() => ({}))).detail || res.statusText;
    toast(typeof msg === 'string' ? msg : 'Request failed');
    throw new Error(msg);
  }
  return res.json();
}

function toast(text) {
  const t = $('#toast');
  t.textContent = text;
  t.classList.remove('hidden');
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => t.classList.add('hidden'), 3200);
}

// ---------------------------------------------------------------- navigation
function show(page) {
  document.querySelectorAll('.page').forEach((p) => p.classList.toggle('active', p.id === 'page-' + page));
  document.querySelectorAll('.nav').forEach((n) => n.classList.toggle('active', n.dataset.page === page));
  if (page === 'decision') refreshDecision();
  if (page === 'generator') refreshGenerator();
  if (page === 'cases') refreshCases();
  if (page === 'editor') refreshEditor();
}
window.addEventListener('hashchange', () => show(location.hash.slice(1) || 'decision'));

// ================================================================ DECISION API
let lastDecision = null;
let how = 'online';
let examples = [];
const results = {}; // example id -> last decision (for the queue status)
const history = []; // recent decisions, newest first

const AMOUNTS = [1, 2, 5, 6, 10, 15, 20, 25, 30, 40, 50, 60, 75, 90, 100, 120, 150, 200, 250, 300, 400, 500, 600, 750, 900,
  1000, 1200, 1500, 2000, 2400, 3000, 4000, 5000, 7500, 10000, 12000, 15000, 20000, 30000, 50000];
const AGES = [0, 1, 2, 3, 5, 7, 10, 14, 21, 30, 60, 90, 180, 365, 730, 1095, 1825, 3650];
const pick = (arr, pos) => arr[Math.round((pos / 100) * (arr.length - 1))];
const ageWords = (d) => d === 0 ? 'opened today' : d < 30 ? `${d} day${d > 1 ? 's' : ''}` : d < 365 ? `${Math.round(d / 30)} months` : `${Math.round(d / 365)} year${d >= 730 ? 's' : ''}`;

async function setupDecision() {
  const data = await api('/api/decision/examples');
  examples = data.examples;
  renderQueue();
  $('#country').innerHTML = data.countries.map((c) => `<option value="${c.code}">${esc(c.name)} (${c.code})</option>`).join('');
  $('#how').innerHTML = data.how.map((h) => `<button data-how="${h.id}" class="${h.id === how ? 'on' : ''}">${esc(h.name)}</button>`).join('');

  $('#examples').addEventListener('click', (ev) => {
    const b = ev.target.closest('[data-example]');
    if (b) checkPayment({example: b.dataset.example}, b.dataset.example);
  });
  $('#history').addEventListener('click', (ev) => {
    const b = ev.target.closest('[data-hist]');
    if (b) renderDecision(history.find((h) => h.decision_id === b.dataset.hist), true);
  });
  $('#how').addEventListener('click', (ev) => {
    const b = ev.target.closest('[data-how]');
    if (!b) return;
    how = b.dataset.how;
    $('#how').querySelectorAll('button').forEach((x) => x.classList.toggle('on', x === b));
  });
  const syncOwn = () => {
    $('#amount-out').textContent = money(pick(AMOUNTS, +$('#amount').value));
    $('#age-out').textContent = ageWords(pick(AGES, +$('#age').value));
  };
  $('#amount').addEventListener('input', syncOwn);
  $('#age').addEventListener('input', syncOwn);
  syncOwn();
  $('#check-own').addEventListener('click', () => checkPayment({
    amount: pick(AMOUNTS, +$('#amount').value), country: $('#country').value, how,
    account_age_days: pick(AGES, +$('#age').value),
  }, null));

  $('#case-actions').addEventListener('click', async (ev) => {
    const b = ev.target.closest('button');
    if (!b || !lastDecision) return;
    const story = b.dataset.outcome
      ? await api(`/api/decision/${lastDecision}/outcome`, {status: b.dataset.outcome})
      : await api(`/api/decision/${lastDecision}/label`, {label: b.dataset.label});
    renderStory(story);
  });
  setCaseEnabled(false);

  $('#try-broken').addEventListener('click', async () => {
    const r = await api('/api/decision/rules/try-broken', {});
    $('#broken-result').innerHTML = r.accepted
      ? `<div class="result-box bad">The new rule set was accepted.</div>`
      : `<div class="result-box ok"><b>Upload refused.</b> The file has an unknown reason code${r.mistake ? ` <code>${esc(r.mistake)}</code>` : ''}.
           Rule set <code>${esc(r.still_running)}</code> is still live, so every payment is still checked.</div>`;
    refreshRules();
  });

  $('#memory-switch').addEventListener('change', async (ev) => {
    const s = await api(`/api/decision/helpers/${ev.target.checked ? 'up' : 'down'}`, {});
    renderStatus(s);
    toast(ev.target.checked ? 'Feature store back online' : 'Feature store offline: try the laptop purchase');
  });
}

function setCaseEnabled(on) {
  $('#case-actions').querySelectorAll('button').forEach((b) => { b.disabled = !on; });
}

function renderQueue(selected) {
  $('#examples').innerHTML = examples.map((e) => {
    const r = results[e.id];
    const st = r ? `<span class="st ${r.tone}"><span class="amt">${money(e.amount)}</span>${r.label}</span>`
      : `<span class="st grey"><span class="amt">${money(e.amount)}</span>Pending</span>`;
    return `<button class="txn ${r ? r.tone : ''} ${selected === e.id ? 'selected' : ''}" data-example="${e.id}">
        <div class="icon">${BANK}</div>
        <div><div class="t">${esc(e.title)}</div><div class="s">${esc(e.line)} · ${esc(e.country)}</div></div>${st}
      </button>`;
  }).join('');
}

async function checkPayment(body, exampleId) {
  if (exampleId) {
    const b = document.querySelector(`[data-example="${exampleId}"] .st`);
    if (b) b.innerHTML = `<span class="amt">&nbsp;</span>Processing…`;
  }
  const r = await api('/api/decision/check', body);
  r.example = exampleId;
  if (exampleId) results[exampleId] = r;
  history.unshift(r);
  history.splice(30);
  renderQueue(exampleId);
  renderDecision(r);
  refreshStatus();
  refreshRules();
}

function renderHistory(selectedId) {
  $('#history').innerHTML = history.length ? history.map((h) => `
    <div class="hist ${h.decision_id === selectedId ? 'selected' : ''}" data-hist="${h.decision_id}">
      <span><b>#${h.txn}</b> ${money(h.payment.amount)} · ${esc(h.payment.country)}</span>
      <span class="st ${h.tone}">${h.label}</span></div>`).join('') : '<div class="empty">No decisions yet.</div>';
}

async function renderDecision(r, fromHistory) {
  lastDecision = r.decision_id;
  const p = r.payment;
  $('#pipeline-empty').classList.add('hidden');
  $('#pipeline-body').classList.remove('hidden');
  $('#txn-id').textContent = '#' + r.txn;
  $('#txn-fields').innerHTML = [
    ['Amount', money(p.amount) + ' ' + p.currency], ['Country', `${p.country_name} (${p.country})`], ['Channel', p.how],
    ['Account age', ageWords(p.account_age_days)], ['Account', p.account_id], ['Event', p.event_id],
  ].map(([k, v]) => `<div>${k}<b>${esc(v)}</b></div>`).join('');

  const fired = r.trace.filter((t) => t.fired);
  $('#rules-summary').textContent = `${r.trace.length} rules · ${fired.length} matched`;
  $('#checks').innerHTML = r.trace.map((t) => {
    const nodata = t.conditions.some((c) => c.pass === null);
    const mark = t.fired ? '<span class="mark hit">✓</span>' : nodata ? '<span class="mark na">?</span>' : '<span class="mark miss"></span>';
    const tag = t.fired ? `<span class="pill ${TONE[t.action]}">${t.mode === 'shadow' ? 'shadow · ' : ''}${ACT[t.action]}</span>`
      : t.mode === 'shadow' ? '<span class="pill blue">shadow</span>' : nodata ? '<span class="pill grey">no data</span>' : '';
    return `<div class="check-row ${t.fired ? 'fired ' + t.action : ''}">
      <div class="top"><span class="id">${t.id}</span><span class="nm">${esc(t.name)}</span>${tag}${mark}</div>
      <div class="conds">${t.conditions.map((c) => `<span class="cond ${c.pass === null ? 'nodata' : c.pass ? 'pass' : 'fail'}"
        title="${esc(c.name)}">${esc(c.name)} ${esc(c.test)} · saw ${c.value === null ? 'no data' : esc(typeof c.value === 'number' ? fmt(c.value) : c.value)}</span>`).join('')}</div>
    </div>`;
  }).join('');

  $('#decision-meta').textContent = `${msText(r.ms)} · ruleset ${r.versions.ruleset}`;
  $('#outcomes').innerHTML = ['allow', 'review', 'block'].map((d) =>
    `<div class="outcome ${TONE[d]} ${r.decision === d ? 'on' : ''}">${d === 'allow' ? 'Approved' : ACT[d]}</div>`).join('');
  $('#policy').innerHTML = `Policy: <b>${esc(r.policy)}</b>${r.shadow_hits.length ? ` · shadow hits: ${r.shadow_hits.join(', ')}` : ''}`;
  $('#reasons').innerHTML = r.reasons.map((x) => `<li>${esc(x.words)}</li>`).join('');
  $('#score-row').innerHTML = `<span>Model score</span><div class="track off"></div><span>${r.score === null ? 'not live yet' : r.score}</span>` +
    (r.safe_mode ? '<span class="badge-safe" style="grid-column: 1 / -1">Safe mode: the feature store is offline, so larger payments go to review</span>' : '');

  renderHistory(r.decision_id);
  setCaseEnabled(true);
  $('#case-hint').textContent = `Transaction #${r.txn}: record what happened next. Entries are appended, never edited.`;
  renderStory(await api(`/api/decision/${r.decision_id}/story`));
  if (!fromHistory) $('#pipeline').scrollIntoView({behavior: 'smooth', block: 'nearest'});
}

function renderStory(s) {
  $('#story').innerHTML = s.events.map((e) => `
    <div class="tl ${e.tone}"><span class="at">${esc(e.at)}</span><span class="pt"></span>
      <div><b>${esc(e.text)}</b><small>${esc(e.detail)}</small></div></div>`).join('');
}

async function refreshRules() {
  const r = await api('/api/decision/rules');
  $('#rules-sub').textContent = `version ${r.version} · ${fmt(r.checked)} evaluations`;
  $('#rules').innerHTML = r.rules.map((x) => `
    <tr class="${x.needs_features ? 'dormant' : ''}">
      <td class="id">${x.id}</td>
      <td><b>${esc(x.name)}</b><div class="desc">${esc(x.description)}${x.needs_features ? ' Needs the feature store (W3).' : ''}</div></td>
      <td>${x.conditions.map((c) => `<code>${esc(c.name)} ${esc(c.test)}</code>`).join('')}</td>
      <td><span class="pill ${TONE[x.action]}">${esc(x.action_words)}</span></td>
      <td>${x.practice ? '<span class="pill blue">Shadow</span>' : '<span class="pill grey">Live</span>'}</td>
      <td class="mono">${esc(x.owner)}</td>
      <td class="num">${fmt(x.used)}</td>
    </tr>`).join('');
}

function renderStatus(s) {
  const a = s.answers;
  const total = a.allow + a.review + a.block;
  const on = s.memory_box === 'up';
  $('#kpis').innerHTML = `
    <div class="kpi"><div class="l">Decisions</div><div class="n">${fmt(total)}</div><div class="s">${s.p50_ms != null ? `p50 ${s.p50_ms} ms` : 'since start'}</div></div>
    <div class="kpi green"><div class="l">Approved</div><div class="n">${fmt(a.allow)}</div><div class="s">${total ? Math.round(a.allow / total * 100) : 0}%</div></div>
    <div class="kpi amber"><div class="l">Review</div><div class="n">${fmt(a.review)}</div><div class="s">${total ? Math.round(a.review / total * 100) : 0}%</div></div>
    <div class="kpi red"><div class="l">Declined</div><div class="n">${fmt(a.block)}</div><div class="s">${total ? Math.round(a.block / total * 100) : 0}%</div></div>`;
  $('#head-chips').innerHTML = `
    <span class="tag"><span class="dot ${on ? '' : 'off'}"></span>Feature store <b>${on ? 'online' : 'offline'}</b></span>
    <span class="tag">Model <b>not live</b></span>`;
  $('#side-status').innerHTML = `<div><span class="dot ${on ? '' : 'off'}"></span>Feature store ${on ? 'online' : 'offline'}</div>
    <div>${fmt(total)} decisions</div>`;
  $('#memory-switch').checked = on;
  $('#memory-help').className = 'note' + (on ? '' : ' warn');
  $('#memory-help').innerHTML = on
    ? 'All checks are running. Switch the feature store off to see the fallback policy.'
    : '<b>Fallback policy active.</b> Rules that need recent activity cannot run, so payments under $500 are approved and $500 or more go to manual review. Decisions are flagged as degraded in the log.';
}

async function refreshStatus() { renderStatus(await api('/api/decision/status')); }
function refreshDecision() { refreshStatus(); refreshRules(); }

// ================================================================ CASE REVIEW
const caseState = {status: 'open', rule: '', sort: 'priority', selected: null, list: [], detail: null};
const STATUS_TONE = {open: 'blue', escalated: 'amber', fraud: 'red', legit: 'green'};
const ago = (ts) => {
  const s = Math.max(0, Math.floor(Date.now() / 1000 - ts));
  return s < 60 ? `${s}s ago` : s < 3600 ? `${Math.floor(s / 60)}m ago` : s < 86400 ? `${Math.floor(s / 3600)}h ago` : `${Math.floor(s / 86400)}d ago`;
};

function setupCases() {
  $('#case-status').addEventListener('click', (ev) => {
    const b = ev.target.closest('[data-status]');
    if (!b) return;
    caseState.status = b.dataset.status;
    refreshCases();
  });
  $('#case-rule').addEventListener('change', (ev) => { caseState.rule = ev.target.value; refreshCases(); });
  $('#case-sort').addEventListener('change', (ev) => { caseState.sort = ev.target.value; refreshCases(); });
  $('#case-list').addEventListener('click', (ev) => {
    const b = ev.target.closest('[data-case]');
    if (b) openCase(b.dataset.case);
  });
  $('#case-decide').addEventListener('click', (ev) => {
    const b = ev.target.closest('[data-act]');
    if (b) caseAction(b.dataset.act);
  });
  $('#reveal').addEventListener('click', revealTruth);
  $('#seed').addEventListener('click', seedCases);
  document.addEventListener('keydown', (ev) => {
    if (!$('#page-cases').classList.contains('active') || !caseState.detail) return;
    if (['TEXTAREA', 'INPUT', 'SELECT'].includes(document.activeElement.tagName) || ev.metaKey || ev.ctrlKey || ev.altKey) return;
    const k = ev.key.toLowerCase();
    if (k === 'f') caseAction('fraud');
    else if (k === 'l') caseAction('legit');
    else if (k === 'e') { $('#case-note').focus(); toast('Write why, then press Escalate'); }
    else if (k === 'j' || k === 'k') step(k === 'j' ? 1 : -1);
  });
}

function step(d) {
  const i = caseState.list.findIndex((c) => c.id === caseState.selected);
  const next = caseState.list[Math.min(Math.max(i + d, 0), caseState.list.length - 1)];
  if (next) openCase(next.id);
}

async function seedCases() {
  const btn = $('#seed');
  btn.disabled = true;
  btn.textContent = 'Replaying…';
  try {
    const r = await api('/api/cases/seed', {legit: 3000});
    toast(STATIC ? 'Showing the recorded queue'
      : `${r.generated ? 'Generated the default dataset. ' : ''}Replayed ${fmt(r.sent)} payments: ${fmt(r.new_cases)} new cases`);
    await refreshCases();
  } finally {
    btn.disabled = false;
    btn.textContent = 'Replay payments into the queue';
  }
}

async function refreshCases() {
  const q = new URLSearchParams({status: caseState.status, sort: caseState.sort});
  if (caseState.rule) q.set('rule', caseState.rule);
  const r = await api('/api/cases?' + q);
  caseState.list = r.cases;
  const c = r.counts;
  $('#nav-open').textContent = c.open ? c.open : '';
  $('#case-kpis').innerHTML = `
    <div class="kpi blue"><div class="l">Open</div><div class="n">${fmt(c.open)}</div><div class="s">waiting for an analyst</div></div>
    <div class="kpi amber"><div class="l">Escalated</div><div class="n">${fmt(c.escalated)}</div><div class="s">needs a second look</div></div>
    <div class="kpi red"><div class="l">Confirmed fraud</div><div class="n">${fmt(c.fraud)}</div><div class="s">labelled by analysts</div></div>
    <div class="kpi green"><div class="l">False alarms</div><div class="n">${fmt(c.legit)}</div>
      <div class="s">${r.precision === null ? 'no cases closed yet' : `${Math.round(r.precision * 100)}% of closed cases were fraud`}</div></div>`;
  const statuses = [['open', 'Open', c.open], ['escalated', 'Escalated', c.escalated], ['closed', 'Closed', c.closed], ['all', 'All', c.all]];
  $('#case-status').innerHTML = statuses.map(([id, name, n]) =>
    `<button data-status="${id}" class="${caseState.status === id ? 'on' : ''}">${name} <i>${fmt(n)}</i></button>`).join('');
  const sel = $('#case-rule');
  sel.innerHTML = '<option value="">All rules</option>' + r.rules.map((x) =>
    `<option value="${x.id}" ${x.id === caseState.rule ? 'selected' : ''}>${x.id} · ${esc(x.name)}</option>`).join('');
  $('#case-matching').textContent = `${fmt(r.matching)} matching${r.matching > r.cases.length ? ` · first ${r.cases.length}` : ''}`;
  $('#case-list').innerHTML = r.cases.length ? r.cases.map(caseRow).join('')
    : `<div class="empty-box">${c.all ? 'No cases here.' : 'No cases yet. Run payments on the Decision API page, or replay the generated dataset with the button above.'}</div>`;
  if (!c.all) {
    $('#case-empty-text').textContent = 'The queue is empty. Replay payments to fill it.';
  }
  if (caseState.selected && !r.cases.some((x) => x.id === caseState.selected) && caseState.detail) {
    // the open case left this filter (e.g. it was closed): keep showing it, nothing to highlight
  }
  return r;
}

function caseRow(x) {
  return `<button class="case-row ${x.tone} ${x.id === caseState.selected ? 'selected' : ''}" data-case="${x.id}">
    <div class="cr-main"><b>${money(x.amount)}</b><span>#${x.txn} · ${esc(x.channel)} · ${esc(x.country)}</span></div>
    <div class="cr-rules">${x.rules.map((id) => `<span class="rid">${id}</span>`).join('')}${x.degraded ? '<span class="rid warn">safe mode</span>' : ''}</div>
    <div class="cr-side"><span class="pill ${STATUS_TONE[x.status]}">${esc(x.status_words)}</span><small>${x.label} · ${ago(x.logged_at)}</small></div>
  </button>`;
}

async function openCase(id) {
  caseState.selected = id;
  document.querySelectorAll('.case-row').forEach((b) => b.classList.toggle('selected', b.dataset.case === id));
  renderCase(await api('/api/cases/' + id));
}

function renderCase(d) {
  caseState.detail = d;
  $('#case-empty').classList.add('hidden');
  $('#case-body').classList.remove('hidden');
  $('#case-title').textContent = `#${d.txn} · ${d.id}`;
  $('#case-top').innerHTML = `
    <div class="outcome-chip ${d.tone}">${d.label}</div>
    <span class="pill ${STATUS_TONE[d.status]}">${esc(d.status_words)}</span>
    ${d.degraded ? '<span class="pill amber">safe mode decision</span>' : ''}
    <span class="muted-inline">${esc(d.reason)}</span>`;
  $('#case-fields').innerHTML = d.fields.map(([k, v]) => `<div>${esc(k)}<b>${esc(v)}</b></div>`).join('');
  $('#case-ruleset').textContent = `rule set ${d.ruleset} · as decided`;
  $('#case-checks').innerHTML = d.trace.filter((t) => t.fired || t.conditions.some((c) => c.pass)).map((t) => {
    const tag = t.fired ? `<span class="pill ${TONE[t.action]}">${t.mode === 'shadow' ? 'shadow · ' : ''}${ACT[t.action]}</span>` : '<span class="pill grey">partly matched</span>';
    return `<div class="check-row ${t.fired ? 'fired ' + t.action : ''}">
      <div class="top"><span class="id">${t.id}</span><span class="nm">${esc(t.name)}</span>${tag}${t.fired ? '<span class="mark hit">✓</span>' : '<span class="mark miss"></span>'}</div>
      <div class="conds">${t.conditions.map((c) => `<span class="cond ${c.pass === null ? 'nodata' : c.pass ? 'pass' : 'fail'}">${esc(c.name)} ${esc(c.test)} · saw ${c.value === null ? 'no data' : esc(typeof c.value === 'number' ? fmt(c.value) : c.value)}</span>`).join('')}</div>
    </div>`;
  }).join('') || '<p class="muted">No rule fired: the fallback policy sent it to review.</p>';
  $('#case-reasons').innerHTML = d.reasons.map((x) => `<li>${esc(x)}</li>`).join('');
  $('#case-account').textContent = `${d.account_id} · last ${d.history.length} decisions`;
  $('#case-history').innerHTML = `<thead><tr><th>Payment time</th><th class="num">Amount</th><th>Channel</th><th>Payee / device</th><th>Decision</th><th>Case</th></tr></thead><tbody>` +
    d.history.map((h) => `<tr class="${h.this ? 'this' : ''}"><td>${esc((h.event_time || '').replace('T', ' ').slice(0, 16))}</td>
      <td class="num">${money(h.amount)}</td><td>${esc(h.channel)}</td><td>${esc(h.payee_id || h.device_id || '–')}</td>
      <td><span class="st ${h.tone}">${h.label}</span></td><td>${h.this ? '<b>this case</b>' : esc(h.case_status || '')}</td></tr>`).join('') + '</tbody>';
  $('#case-truth').innerHTML = `<button class="linkish" id="reveal">Show the generator's answer</button><small>Synthetic data only: a real analyst never has this.</small>`;
  $('#reveal').addEventListener('click', revealTruth);
  renderCaseTimeline(d);
}

function renderCaseTimeline(d) {
  $('#case-timeline').innerHTML = d.timeline.map((e) => `
    <div class="tl ${e.tone}"><span class="at">${esc(e.at)}</span><span class="pt"></span>
      <div><b>${esc(e.text)}</b><small>${esc(e.detail)}</small>${e.note ? `<p class="tl-note">${esc(e.note)}</p>` : ''}</div></div>`).join('');
}

async function revealTruth() {
  if (!caseState.detail) return;
  const t = await api(`/api/cases/${caseState.detail.id}/truth`);
  $('#case-truth').innerHTML = !t.known ? '<small>Not a generated payment (it came from the Decision API page).</small>'
    : `<span class="pill ${t.is_fraud ? 'red' : 'green'}">Generator: ${t.is_fraud ? 'fraud' : 'legitimate'}${t.pattern ? ' · ' + esc(t.pattern) : ''}</span>`;
}

async function caseAction(action) {
  const d = caseState.detail;
  if (!d) return;
  const note = $('#case-note').value.trim();
  if ((action === 'escalate' || action === 'note') && !note) {
    $('#case-note').focus();
    toast(action === 'escalate' ? 'Say why you are escalating it' : 'Write a note first');
    return;
  }
  const r = await api(`/api/cases/${d.id}/action`, {action, note});
  $('#case-note').value = '';
  const words = {fraud: 'Confirmed fraud', legit: 'Marked legitimate', escalate: 'Escalated', note: 'Note added'};
  toast(`#${d.txn}: ${words[action]}`);
  const before = caseState.list.map((x) => x.id);
  await refreshCases();
  const closing = action === 'fraud' || action === 'legit' || (action === 'escalate' && caseState.status === 'open');
  if (closing) {
    // move on to the next case in the queue, like an inbox
    const i = before.indexOf(d.id);
    const next = caseState.list.find((x) => before.indexOf(x.id) > i) || caseState.list[0];
    if (next) return openCase(next.id);
  }
  renderCase(r);
}

// ================================================================ RULE EDITOR
const editor = {data: null, tested: null};

function setupEditor() {
  $('#editor-rules').addEventListener('input', () => markDirty());
  $('#editor-rules').addEventListener('change', () => markDirty());
  $('#editor-discard').addEventListener('click', () => { renderEditor(editor.data); $('#backtest').innerHTML = ''; });
  $('#editor-test').addEventListener('click', testDraft);
  $('#editor-publish').addEventListener('click', publishDraft);
  $('#editor-restore').addEventListener('click', async () => {
    if (STATIC) return toast('Publishing needs the server: make setup && make dashboard');
    const r = await api('/api/rules/restore', {});
    afterPublish(r);
  });
}

function draftEdits() {
  return editor.data.rules.map((r) => {
    const row = document.querySelector(`#editor-rules tr[data-rule="${r.id}"]`);
    const cells = {};
    row.querySelectorAll('input[data-cell]').forEach((i) => { cells[i.dataset.cell] = i.value; });
    return {id: r.id, cells, action: row.querySelector('[data-k=action]').value, mode: row.querySelector('[data-k=mode]').value};
  });
}

function changedCount() {
  let n = 0;
  editor.data.rules.forEach((r) => {
    const row = document.querySelector(`#editor-rules tr[data-rule="${r.id}"]`);
    let dirty = false;
    row.querySelectorAll('input[data-cell]').forEach((i) => {
      const was = r.conditions.find((c) => c.input === i.dataset.cell).test;
      const ch = i.value.trim() !== was;
      i.classList.toggle('changed', ch);
      dirty = dirty || ch;
    });
    ['action', 'mode'].forEach((k) => {
      const el = row.querySelector(`[data-k=${k}]`);
      const ch = el.value !== r[k];
      el.classList.toggle('changed', ch);
      dirty = dirty || ch;
    });
    row.classList.toggle('dirty', dirty);
    n += dirty;
  });
  return n;
}

function markDirty() {
  const n = changedCount();
  editor.tested = null;
  $('#editor-publish').disabled = true;
  $('#editor-sub').textContent = n ? `${n} rule${n > 1 ? 's' : ''} changed · test before publishing` : `live version ${editor.data.version}`;
}

function renderEditor(d) {
  editor.data = d;
  editor.tested = null;
  $('#editor-publish').disabled = true;
  $('#editor-chips').innerHTML = `<span class="tag">Live rule set <b>${esc(d.version)}</b></span>
    <span class="tag">Updated by <b>${esc(d.manifest.updated_by)}</b> · ${esc(d.manifest.updated_at)}</span>`;
  $('#editor-sub').textContent = `live version ${d.version}`;
  $('#editor-rules').innerHTML = d.rules.map((r) => `
    <tr data-rule="${r.id}" class="${r.needs_features ? 'dormant' : ''}">
      <td class="id">${r.id}</td>
      <td><b>${esc(r.name)}</b><div class="desc">${esc(r.description)}${r.needs_features ? ' Needs real-time features (stand-in reports 0).' : ''}</div></td>
      <td class="cells">${r.conditions.map((c) => `<label>${esc(c.name)}<input data-cell="${c.input}" value="${esc(c.test)}" spellcheck="false" ${STATIC ? 'disabled' : ''} /></label>`).join('')}</td>
      <td><select data-k="action" ${STATIC ? 'disabled' : ''}>${['allow', 'review', 'block'].map((a) => `<option value="${a}" ${a === r.action ? 'selected' : ''}>${ACT[a]}</option>`).join('')}</select></td>
      <td><select data-k="mode" ${STATIC ? 'disabled' : ''}>${['active', 'shadow'].map((m) => `<option value="${m}" ${m === r.mode ? 'selected' : ''}>${m === 'active' ? 'Live' : 'Shadow'}</option>`).join('')}</select></td>
    </tr>`).join('');
  $('#versions').innerHTML = d.history.length ? d.history.map((h) => `
    <div class="version"><span class="v">${esc(h.version)}</span><div><b>${esc(h.note)}</b>
      <small>${esc(h.at.replace('T', ' ').replace('Z', ' UTC'))} · ${esc(h.by)} · replaced ${esc(h.previous)}</small>
      <div class="changes">${h.changes.map((c) => c.what === 'restore' ? `<code>all rules → ${esc(c.to)}</code>` : `<code>${esc(c.rule)} ${esc(c.what)}: ${esc(c.from)} → ${esc(c.to)}</code>`).join('')}</div></div></div>`).join('')
    : `<p class="muted">Only the original rule set (${esc(d.version)}) so far.</p>`;
}

function delta(a, b) {
  const d = b - a;
  return d === 0 ? '<span class="d0">no change</span>' : `<span class="${d > 0 ? 'dup' : 'ddown'}">${d > 0 ? '+' : ''}${fmt(d)}</span>`;
}

async function testDraft() {
  if (STATIC) return toast('Testing needs the server: make setup && make dashboard');
  if (!changedCount()) return toast('Change a rule first');
  const btn = $('#editor-test');
  btn.disabled = true;
  try {
    const r = await api('/api/rules/backtest', {rules: draftEdits()});
    editor.tested = JSON.stringify(draftEdits());
    $('#editor-publish').disabled = false;
    const c = r.current, d = r.draft, ch = r.changed;
    const verdict = ch.newly_flagged || ch.no_longer_flagged
      ? `This change would flag <b>${fmt(ch.newly_flagged)}</b> more payment${ch.newly_flagged === 1 ? '' : 's'} (${fmt(ch.newly_flagged_fraud)} fraud, ${fmt(ch.newly_flagged - ch.newly_flagged_fraud)} legitimate)` +
        (ch.no_longer_flagged ? ` and stop flagging <b>${fmt(ch.no_longer_flagged)}</b> (${fmt(ch.no_longer_flagged_fraud)} of them fraud)` : '') + '.'
      : 'This change does not change any decision on the dataset.';
    $('#backtest').innerHTML = `
      <div class="bt">
        <div class="bt-head">Tested on <b>${fmt(r.payments)}</b> generated payments (${fmt(r.fraud)} fraud) in ${r.ms} ms</div>
        <p class="bt-verdict">${verdict}</p>
        <table class="bt-table"><thead><tr><th></th><th class="num">Live (${esc(editor.data.version)})</th><th class="num">With change</th><th class="num">Difference</th></tr></thead><tbody>
          <tr><td>Flagged (review or decline)</td><td class="num">${fmt(c.flagged)}</td><td class="num">${fmt(d.flagged)}</td><td class="num">${delta(c.flagged, d.flagged)}</td></tr>
          <tr><td>Fraud caught</td><td class="num">${fmt(c.fraud_caught)} <small>${Math.round(c.fraud_caught / r.fraud * 100)}%</small></td><td class="num">${fmt(d.fraud_caught)} <small>${Math.round(d.fraud_caught / r.fraud * 100)}%</small></td><td class="num">${delta(c.fraud_caught, d.fraud_caught)}</td></tr>
          <tr><td>False alarms</td><td class="num">${fmt(c.false_alarms)}</td><td class="num">${fmt(d.false_alarms)}</td><td class="num">${delta(c.false_alarms, d.false_alarms)}</td></tr>
          <tr><td>Declined</td><td class="num">${fmt(c.block)}</td><td class="num">${fmt(d.block)}</td><td class="num">${delta(c.block, d.block)}</td></tr>
        </tbody></table>
        <div class="field-label">Per rule: hits (fraud)</div>
        <div class="bt-rules">${r.per_rule.filter((x) => x.current.hits || x.draft.hits).map((x) => `
          <div class="${x.current.hits !== x.draft.hits ? 'moved' : ''}"><span class="id">${x.id}</span> ${esc(x.name)}
            <b>${fmt(x.current.hits)} (${fmt(x.current.fraud)}) → ${fmt(x.draft.hits)} (${fmt(x.draft.fraud)})</b>${x.mode === 'shadow' ? ' <span class="pill blue">shadow</span>' : ''}</div>`).join('') || '<p class="muted">No rule fires on this dataset.</p>'}</div>
        ${r.examples.length ? `<div class="field-label">Payments whose decision changes (first ${r.examples.length})</div>
        <table class="tx-table"><thead><tr><th>Event</th><th class="num">Amount</th><th>Channel</th><th>Country</th><th>Decision</th><th>Truth</th></tr></thead><tbody>
          ${r.examples.map((e) => `<tr class="${e.fraud ? 'bad' : ''}"><td>${esc(e.event_id)}</td><td class="num">${money(e.amount)}</td><td>${esc(CHANNEL[e.channel] || e.channel)}</td><td>${esc(e.country)}</td>
            <td>${LABEL[e.from]} → <b>${LABEL[e.to]}</b></td><td>${e.fraud ? 'fraud' : 'legit'}</td></tr>`).join('')}</tbody></table>` : ''}
        <p class="muted small-note">${esc(r.features_note)}</p>
      </div>`;
  } finally {
    btn.disabled = false;
  }
}

async function publishDraft() {
  if (!editor.tested || editor.tested !== JSON.stringify(draftEdits())) {
    $('#editor-publish').disabled = true;
    return toast('The rules changed since the test: test again');
  }
  const r = await api('/api/rules/publish', {rules: draftEdits(), note: $('#editor-note').value.trim()});
  afterPublish(r);
}

function afterPublish(r) {
  if (!r.published) {
    $('#backtest').innerHTML = `<div class="result-box bad"><b>Refused.</b> ${esc(r.problem)} Rule set <code>${esc(r.still_running)}</code> is still live.</div>`;
    return;
  }
  $('#editor-note').value = '';
  $('#backtest').innerHTML = `<div class="result-box ok"><b>${esc(r.version)} is live.</b> New payments use it from now on; earlier cases keep the version they were decided with.</div>`;
  renderEditor(r.editor);
  toast(`Published ${r.version}`);
}

async function refreshQuality() {
  const q = await api('/api/cases/quality');
  const rows = q.rules;
  $('#quality').innerHTML = `<thead><tr><th>ID</th><th>Rule</th><th class="num">Cases</th><th class="num">Open</th><th class="num">Fraud</th><th class="num">False alarms</th><th>Precision</th></tr></thead><tbody>` +
    (rows.length ? rows.map((x) => `<tr><td class="id">${esc(x.id)}</td><td><b>${esc(x.name)}</b></td><td class="num">${fmt(x.cases)}</td>
      <td class="num">${fmt(x.open + x.escalated)}</td><td class="num">${fmt(x.fraud)}</td><td class="num">${fmt(x.legit)}</td>
      <td class="prec">${x.precision === null ? '<span class="muted-inline">no closed cases</span>' : `<div class="bar ${x.precision < 0.5 ? 'red' : ''}"><div style="width:${x.precision * 100}%"></div></div><span>${Math.round(x.precision * 100)}%</span>`}</td></tr>`).join('')
      : '<tr><td colspan="7" class="muted">No cases yet.</td></tr>') + '</tbody>';
  $('#quality-note').textContent = 'Precision = confirmed fraud ÷ closed cases. A rule with many false alarms costs analyst time and blocks good customers.';
}

async function refreshEditor() {
  renderEditor(await api('/api/rules/editor'));
  refreshQuality();
}

// ================================================================ GENERATOR
async function setupGenerator() {
  const t = await api('/api/generator/tricks');
  $('#tricks').innerHTML = t.tricks.map((x) => `
    <label class="trick on"><input type="checkbox" value="${x.id}" checked />
      <div><b>${esc(x.name)}</b><span>${esc(x.words)}</span></div></label>`).join('');
  $('#tricks').addEventListener('change', (ev) => ev.target.closest('.trick').classList.toggle('on', ev.target.checked));

  const sync = () => {
    $('#shoppers-out').textContent = fmt($('#shoppers').value);
    $('#days-out').textContent = $('#days').value;
    $('#send-out').textContent = fmt($('#send-count').value);
  };
  ['#shoppers', '#days', '#send-count'].forEach((s) => $(s).addEventListener('input', sync));
  sync();
  $('#roll').addEventListener('click', () => { $('#lucky').value = Math.floor(Math.random() * 1000); });

  $('#make').addEventListener('click', async () => {
    const btn = $('#make');
    btn.disabled = true;
    btn.textContent = 'Generating…';
    try {
      const tricks = [...document.querySelectorAll('#tricks input:checked')].map((i) => i.value);
      const r = await api('/api/generator/run', {
        shoppers: +$('#shoppers').value, days: +$('#days').value, lucky_number: +$('#lucky').value || 0, tricks,
      });
      renderWorld(r);
      toast(STATIC ? 'Showing the recorded dataset' : `Generated ${fmt(r.payments)} payments in ${r.seconds}s`);
      $('#gen-result-card').scrollIntoView({behavior: 'smooth', block: 'start'});
    } finally {
      btn.disabled = false;
      btn.textContent = 'Generate dataset';
    }
  });

  $('#suspects').addEventListener('click', (ev) => {
    const b = ev.target.closest('[data-payee]');
    if (!b) return;
    document.querySelectorAll('.suspect').forEach((x) => x.classList.toggle('selected', x === b));
    showSuspect(b.dataset.payee);
  });

  $('#send').addEventListener('click', async () => {
    const btn = $('#send');
    btn.disabled = true;
    btn.textContent = 'Replaying…';
    try {
      const r = await api('/api/generator/send', {count: +$('#send-count').value, only_bad: $('#only-bad').checked});
      const a = r.answers;
      const share = r.bad ? Math.round((r.caught / r.bad) * 100) : 0;
      $('#send-result').innerHTML = `
        <div class="replay">
          <div class="cell"><div class="l">Replayed</div><div class="n">${fmt(r.sent)}</div></div>
          <div class="cell green"><div class="l">Approved</div><div class="n">${fmt(a.allow)}</div></div>
          <div class="cell amber"><div class="l">Review</div><div class="n">${fmt(a.review)}</div></div>
          <div class="cell red"><div class="l">Declined</div><div class="n">${fmt(a.block)}</div></div>
        </div>
        <div class="catch">
          <div class="field-label" style="margin:0">Fraud caught (review or decline): <b>${fmt(r.caught)} of ${fmt(r.bad)}</b> · ${share}%</div>
          <div class="bar red"><div style="width:${share}%"></div></div>
          <p class="muted">Most patterns need recent-activity features (velocity, devices, fan-in), which arrive with the feature store in W3.
            ${r.bad < 20 && !$('#only-bad').checked ? 'Fraud is rare in a random sample: tick “Fraud only” to replay just the fraudulent payments.' : ''}
            ${r.seconds != null ? `Replayed in ${r.seconds}s.` : ''}</p>
        </div>`;
      refreshStatus();
    } finally {
      btn.disabled = false;
      btn.textContent = 'Replay';
    }
  });
}

function renderWorld(r) {
  if (!r.ready) return;
  const badDots = Math.max(r.bad ? 1 : 0, Math.round(r.bad_per_1000));
  const order = Array.from({length: 1000}, (_, i) => i).sort((a, b) => ((a * 7919) % 1000) - ((b * 7919) % 1000));
  const badSet = new Set(order.slice(0, badDots));
  const maxTrick = Math.max(1, ...r.tricks.map((t) => t.count));
  const maxDay = Math.max(1, ...r.per_day.map((d) => d.all));
  const chanTotal = Math.max(1, r.how.shop + r.how.online + r.how.transfer);
  $('#gen-kpis').innerHTML = `
    <div class="kpi"><div class="l">Payments</div><div class="n">${fmt(r.payments)}</div><div class="s">${r.seconds != null ? `generated in ${r.seconds}s` : 'recorded run'}</div></div>
    <div class="kpi"><div class="l">Customers</div><div class="n">${fmt(r.shoppers)}</div><div class="s">${r.lucky_number != null ? `seed ${r.lucky_number}` : ''}</div></div>
    <div class="kpi"><div class="l">Days</div><div class="n">${fmt(r.days)}</div><div class="s">${esc(r.first_day)} to ${esc(r.last_day)}</div></div>
    <div class="kpi red"><div class="l">Fraudulent</div><div class="n">${fmt(r.bad)}</div><div class="s">${r.bad_per_1000} per 1,000</div></div>`;
  $('#prev-sub').textContent = `${badDots} in 1,000`;
  $('#dots').innerHTML = Array.from({length: 1000}, (_, i) => `<div class="dot ${badSet.has(i) ? 'bad' : ''}"></div>`).join('');
  $('#dots-note').textContent = 'Each square is one payment. Fraud is rare, which is why accuracy alone is a misleading metric.';
  $('#trick-bars').innerHTML = r.tricks.map((t) => `
    <div class="bar-row"><span>${esc(t.name)}</span><div class="bar red"><div style="width:${(t.count / maxTrick) * 100}%"></div></div><span>${fmt(t.count)}</span></div>`).join('');
  $('#channel-bars').innerHTML = [['In store', r.how.shop], ['Online card', r.how.online], ['Bank transfer', r.how.transfer]].map(([n, c]) => `
    <div class="bar-row"><span>${n}</span><div class="bar"><div style="width:${(c / chanTotal) * 100}%"></div></div><span>${fmt(c)}</span></div>`).join('');
  $('#days-chart').innerHTML = r.per_day.map((d) => `<div class="d ${d.bad ? 'has-bad' : ''}" style="height:${(d.all / maxDay) * 100}%" title="${esc(d.day)}: ${fmt(d.all)} payments, ${d.bad} fraudulent"></div>`).join('');
  $('#days-axis').innerHTML = `<span>${esc(r.first_day)}</span><span>${esc(r.last_day)}</span>`;
  ['#gen-result-card', '#suspects-card', '#send-card'].forEach((s) => $(s).classList.remove('hidden'));
  $('#suspect-detail').innerHTML = '';
  refreshSuspects();
}

async function refreshSuspects() {
  const s = await api('/api/generator/suspects');
  $('#suspects').innerHTML = s.suspects.length ? s.suspects.map((x) => `
    <button class="suspect ${x.sudden ? 'sudden' : ''}" data-payee="${esc(x.payee)}">
      <b>${esc(x.payee)}</b>
      <div class="pair"><span>6-hour peak</span><div class="bar ${x.sudden ? 'red' : ''}"><div style="width:${(x.quick / x.ever) * 100}%"></div></div><span>${x.quick}</span></div>
      <div class="pair"><span>All time</span><div class="bar"><div style="width:100%"></div></div><span>${x.ever}</span></div>
      <span><span class="pill ${x.sudden ? 'red' : 'green'}">${esc(x.verdict)}</span></span>
    </button>`).join('') : '<p class="muted">No bank transfers in this dataset. Try more customers or days.</p>';
}

async function showSuspect(payee) {
  const d = await api('/api/generator/suspects/' + encodeURIComponent(payee));
  $('#suspect-detail').innerHTML = `
    <div class="detail">
      <div class="headline">${d.people} distinct payers to ${esc(d.payee)} within ${esc(d.span_words)}</div>
      <p class="muted">${d.each_paid_once ? 'Each payer paid exactly once: strangers, not regular customers.' : 'Many payers paid more than once, like rent.'}</p>
      <div class="tx-wrap"><table class="tx-table"><thead><tr><th>Time</th><th>Payer</th><th class="num">Amount</th><th>Label</th></tr></thead><tbody>
      ${d.payments.map((p) => `<tr class="${p.bad ? 'bad' : ''}"><td>${esc(p.when)}</td><td>${esc(p.who)}</td><td class="num">${money(p.amount)}</td><td>${p.bad ? 'fraud' : 'legit'}</td></tr>`).join('')}
      </tbody></table></div>
    </div>`;
  $('#suspect-detail').scrollIntoView({behavior: 'smooth', block: 'nearest'});
}

async function refreshGenerator() {
  const r = await api('/api/generator/latest');
  if (r.ready && !$('#gen-kpis').innerHTML) {
    $('#shoppers').value = r.shoppers;
    $('#shoppers').dispatchEvent(new Event('input'));
    renderWorld(r);
  }
}

// ================================================================ static preview (GitHub Pages)
const mock = STATIC ? {
  up: true, hits: {}, evaluations: 0, counts: {allow: 0, review: 0, block: 0}, lat: [], logs: {}, generated: false,
} : null;

function mockStatus() {
  const lat = [...mock.lat].sort((a, b) => a - b);
  return {memory_box: mock.up ? 'up' : 'down', answers: {...mock.counts}, p50_ms: lat.length ? lat[Math.floor(lat.length / 2)] : null};
}

function mockCheck(body) {
  const D = window.STATIC_DATA;
  const t0 = performance.now();
  const ex = body.example ? D.examples.examples.find((e) => e.id === body.example) : null;
  const p = ex ? {amount: ex.amount, country: ex.country, how: ex.how, account_age_days: ex.account_age_days} : body;
  const channel = {shop: 'card_present', online: 'card_not_present', transfer: 'bank_transfer'}[p.how];
  const now = new Date();
  const iso = (d) => d.toISOString().replace(/\.\d+Z$/, 'Z');
  const eventId = 'evt_dash_' + Math.random().toString(16).slice(2, 14);
  const tx = {event_id: eventId, event_time: iso(now), account_id: p.account_age_days < 30 ? 'acc_dash_new' : 'acc_004211',
    account_created_at: iso(new Date(now - p.account_age_days * 864e5)), channel, amount: Math.round(p.amount * 100) / 100,
    currency: 'USD', country: p.country};
  if (channel === 'bank_transfer') tx.payee_id = 'payee_771203'; else tx.card_id = 'card_5f1c09a2b7e3d4c1';
  if (channel !== 'card_present') tx.device_id = 'device_8a2e1f4c9b0d7e36';
  const features = Object.fromEntries(D.realtime_features.map((k) => [k, mock.up ? 0 : null]));
  const ctx = {transaction: tx, derived: {account_age_days: p.account_age_days, hour_utc: now.getUTCHours(),
    is_card_not_present: channel === 'card_not_present'}, features};
  const trace = FraudRules.trace(D.rules.rules, ctx);
  const res = FraudRules.decide(trace, tx.amount, !mock.up, D.settings, D.reason_words);
  if (!res.reasons.length && res.decision === 'allow') res.reasons = [{code: 'NO_RULE_FIRED', words: 'No rule fired.', source: 'rule'}];
  trace.filter((t) => t.fired).forEach((t) => { mock.hits[t.id] = (mock.hits[t.id] || 0) + 1; });
  mock.evaluations += 1;
  const ms = Math.round((performance.now() - t0) * 1000) / 1000;
  mock.counts[res.decision] += 1;
  mock.lat.push(ms);
  const id = 'd_' + Date.now().toString(16) + Math.random().toString(16).slice(2, 8);
  const v = D.verdicts[res.decision];
  const at = now.toISOString().slice(11, 19);
  mock.logs[id] = [{at, kind: 'decision', text: `Decision: ${v.label}`, tone: v.tone, detail: `ruleset ${D.rules.version} · ${msText(ms)} (in browser)`}];
  const country = D.examples.countries.find((c) => c.code === p.country);
  return {decision_id: id, txn: 1000 + Math.floor(Math.random() * 9000), decision: res.decision, ...v, reasons: res.reasons,
    ms, safe_mode: !mock.up, score: null, components: {}, versions: {ruleset: D.rules.version}, policy: res.policy,
    shadow_hits: trace.filter((t) => t.fired && t.mode === 'shadow').map((t) => t.id), trace,
    payment: {amount: tx.amount, currency: 'USD', country: p.country, country_name: country ? country.name : p.country,
      how: D.examples.how.find((h) => h.id === p.how).name, channel, account_age_days: p.account_age_days, event_id: eventId, account_id: tx.account_id}};
}

// Case review in the static preview: a recorded queue; analyst actions live in this tab only.
function caseMock() {
  if (!mock.cases) {
    const C = window.STATIC_DATA.cases;
    mock.cases = {list: C.cases.map((x) => ({...x})), extra: {}};
  }
  return mock.cases;
}

function mockCases(path, body) {
  const C = window.STATIC_DATA.cases;
  const M = caseMock();
  const STATUS = {open: 'Open', escalated: 'Escalated', fraud: 'Confirmed fraud', legit: 'Legitimate'};
  const detailOf = (id) => {
    const d = {...C.details[id]};
    const row = M.list.find((x) => x.id === id);
    d.status = row.status;
    d.status_words = row.status_words;
    d.closed = ['fraud', 'legit'].includes(row.status);
    d.timeline = [...d.timeline, ...(M.extra[id] || [])];
    return d;
  };
  let m;
  if (path === '/api/rules/editor') return C.editor;
  if (path.startsWith('/api/rules/')) {
    toast('Testing and publishing rules need the server: make setup && make dashboard');
    throw new Error('static preview');
  }
  if (path === '/api/cases/seed') return {sent: 0, new_cases: 0};
  if (path === '/api/cases/quality') {
    const per = {};
    M.list.forEach((x) => (x.rules.length ? x.rules : ['(policy)']).forEach((r) => {
      const p = per[r] || (per[r] = {id: r, name: (C.rules.find((y) => y.id === r) || {name: r}).name, cases: 0, open: 0, escalated: 0, fraud: 0, legit: 0});
      p.cases += 1;
      p[x.status] += 1;
    }));
    return {rules: Object.values(per).sort((a, b) => a.id.localeCompare(b.id)).map((p) => {
      const reviewed = p.fraud + p.legit;
      return {...p, reviewed, precision: reviewed ? Math.round((p.fraud / reviewed) * 1000) / 1000 : null};
    })};
  }
  if ((m = path.match(/^\/api\/cases\/([^/?]+)\/truth$/))) return C.truth[m[1]];
  if ((m = path.match(/^\/api\/cases\/([^/?]+)\/action$/))) {
    const row = M.list.find((x) => x.id === m[1]);
    const at = new Date().toISOString().slice(0, 19).replace('T', ' ');
    const note = (body.note || '').trim() || null;
    if ((body.action === 'escalate' || body.action === 'note') && !note) throw new Error('note required');
    const words = {fraud: ['Confirmed fraud', 'red'], legit: ['Marked legitimate', 'green'], escalate: ['Escalated', 'amber'], note: ['Note added', 'blue']};
    (M.extra[m[1]] || (M.extra[m[1]] = [])).push({at, kind: body.action, text: words[body.action][0], tone: words[body.action][1], detail: 'analyst (this tab only)', note});
    if (body.action !== 'note') {
      row.status = body.action === 'escalate' ? 'escalated' : body.action;
      row.status_words = STATUS[row.status];
    }
    return detailOf(m[1]);
  }
  if ((m = path.match(/^\/api\/cases\/([^/?]+)$/))) return detailOf(m[1]);
  const q = new URLSearchParams(path.split('?')[1] || '');
  const status = q.get('status') || 'open', rule = q.get('rule'), sort = q.get('sort') || 'priority';
  const counts = {open: 0, escalated: 0, fraud: 0, legit: 0};
  M.list.forEach((x) => { counts[x.status] += 1; });
  let rows = M.list.filter((x) => (status === 'all' || (status === 'closed' ? ['fraud', 'legit'].includes(x.status) : x.status === status))
    && (!rule || x.rules.includes(rule)));
  const key = {priority: (x) => (x.decision === 'block' ? 1e12 : 0) + x.amount, newest: (x) => x.logged_at, oldest: (x) => -x.logged_at, amount: (x) => x.amount}[sort];
  rows = rows.sort((a, b) => key(b) - key(a));
  const reviewed = counts.fraud + counts.legit;
  return {counts: {...counts, closed: reviewed, all: M.list.length}, precision: reviewed ? counts.fraud / reviewed : null,
    matching: rows.length, cases: rows.slice(0, 200), rules: C.rules};
}

async function mockApi(path, body) {
  const D = window.STATIC_DATA;
  const now = () => new Date().toISOString().slice(11, 19);
  let m;
  if (path === '/api/decision/examples') return D.examples;
  if (path === '/api/decision/check') return mockCheck(body);
  if (path === '/api/decision/status') return mockStatus();
  if (path === '/api/decision/rules') {
    return {...D.rules, checked: mock.evaluations, rules: D.rules.rules.map((r) => ({...r, used: mock.hits[r.id] || 0}))};
  }
  if (path === '/api/decision/rules/try-broken') return D.broken;
  if ((m = path.match(/^\/api\/decision\/helpers\/(up|down)$/))) { mock.up = m[1] === 'up'; return mockStatus(); }
  if ((m = path.match(/^\/api\/decision\/([^/]+)\/(story|outcome|label)$/))) {
    const log = mock.logs[m[1]] || [];
    if (m[2] === 'outcome') {
      const words = {succeeded: 'Payment settled', failed: 'Payment failed', refunded: 'Payment refunded', charged_back: 'Chargeback received'};
      log.push({at: now(), kind: 'outcome', text: words[body.status], tone: body.status === 'charged_back' ? 'red' : 'blue', detail: 'payment outcome'});
    }
    if (m[2] === 'label') {
      const fraud = body.label === 'fraud';
      log.push({at: now(), kind: 'label', text: fraud ? 'Labelled fraud' : 'Labelled legitimate', tone: fraud ? 'red' : 'green', detail: 'analyst review'});
    }
    return {decision_id: m[1], events: log};
  }
  if (path.startsWith('/api/cases') || path.startsWith('/api/rules/')) return mockCases(path, body);
  const G = D.generator;
  if (path === '/api/generator/tricks') return {tricks: G.tricks};
  if (path === '/api/generator/run') { mock.generated = true; return G.latest; }
  if (path === '/api/generator/latest') return mock.generated ? G.latest : {ready: false};
  if (path === '/api/generator/suspects') return G.suspects;
  if ((m = path.match(/^\/api\/generator\/suspects\/(.+)$/))) return G.suspect_details[decodeURIComponent(m[1])];
  if (path === '/api/generator/send') {
    const keys = Object.keys(G.sends).filter((k) => k.endsWith('|' + body.only_bad)).map((k) => +k.split('|')[0]);
    const best = keys.reduce((a, b) => (Math.abs(b - body.count) < Math.abs(a - body.count) ? b : a));
    const r = G.sends[`${best}|${body.only_bad}`];
    ['allow', 'review', 'block'].forEach((k) => { mock.counts[k] += r.answers[k]; });
    return r;
  }
  throw new Error('not available in the static preview: ' + path);
}

// ---------------------------------------------------------------- start
(async () => {
  if (STATIC) {
    const D = window.STATIC_DATA;
    $('#static-banner').classList.remove('hidden');
    $('#static-banner').innerHTML = `Static preview. Decisions run in your browser against the same rule table (${esc(D.rules.version)});
      generator results and the case queue are recorded runs, and case actions are kept in this tab only. For the live API run <code>make setup &amp;&amp; make dashboard</code>.`;
    $('#side-foot').textContent = `preview built ${D.built_at}`;
  }
  setupCases();
  setupEditor();
  await Promise.all([setupDecision(), setupGenerator()]);
  show(location.hash.slice(1) || 'decision');
  if (location.hash !== '#cases') refreshCases();  // sidebar count of open cases
})();
