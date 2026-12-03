// WhispHand hosted judge demo (plain JS, no framework). All dynamic text goes through textContent.
// Same safety core as the desktop app: server-built preview, approval by a trusted click only, drafts only, no send.
const $ = (id) => document.getElementById(id);
const txt = (el, s) => { el.textContent = s == null ? '' : String(s); };
let csrf = null, ws = null, plan = null, pending = null, selected = null, backoff = 1000;

async function api(path, method = 'GET', body) {
  let r;
  try {
    r = await fetch(path, { method, credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', ...(csrf && method !== 'GET' ? { 'X-WhispHand-CSRF': csrf } : {}) },
      body: body ? JSON.stringify(body) : undefined });
  } catch (_) { return { status: 0, data: null, headers: new Headers() }; }
  let data = null; try { data = await r.json(); } catch (_) {}
  return { status: r.status, data, headers: r.headers };
}
function log(line) {
  const d = document.createElement('div'); txt(d, `${new Date().toLocaleTimeString()}  ${line}`);
  $('log').prepend(d); while ($('log').childElementCount > 200) $('log').lastChild.remove();
}
function errText(r) {
  const ra = r.headers && r.headers.get('retry-after');
  return ({ 0: 'Network error: the demo server is not reachable.', 401: 'Your demo session expired. Reload the page.',
    403: 'Request blocked.', 404: 'Not found (it may have expired).', 409: 'A task is already running: one task at a time.',
    422: 'That input was not accepted (1 to 500 characters).', 423: 'Emergency stop is engaged.',
    429: `Rate limited. Try again${ra ? ` in ${ra} s` : ' shortly'}.`, 503: 'The demo is busy or out of daily quota. Try again later.' })[r.status]
    || `Request failed (HTTP ${r.status}).`;
}

// ---------- session ----------
async function start(code) {
  const r = await api('/api/session', 'POST', code ? { access_code: code } : {});
  if (r.status === 403 && !code) { $('codeBox').hidden = false; txt($('conn'), 'Access code required'); return; }
  if (r.status !== 200) { txt($('conn'), 'Session could not start'); $('conn').className = 'badge bad'; log(errText(r)); return; }
  csrf = r.data.csrf_token; $('codeBox').hidden = true;
  const inbox = await api('/api/demo/inbox');
  if (inbox.status === 200) renderInbox(inbox.data);
  const st = await api('/api/status');
  const c = (st.data && st.data.consent) || {};
  $('consent').hidden = !!(c.transcripts_to_llm && c.email_content_to_llm);
  connect();
}
$('codeGo').onclick = (e) => { if (e.isTrusted) start($('code').value.trim()); };
$('consentYes').onclick = async (e) => {
  if (!e.isTrusted) return;
  for (const flag of ['transcripts_to_llm', 'email_content_to_llm']) {
    const r = await api('/api/settings/consent', 'POST', { flag, value: true });
    if (r.status !== 200) { log(errText(r)); return; }
  }
  $('consent').hidden = true; log('Consent given for this session only.');
};

function connect() {
  ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws/events`);
  ws.onopen = () => { ws.send(JSON.stringify({ type: 'hello', payload: { csrf_token: csrf, role: 'demo' } })); backoff = 1000; txt($('conn'), 'Connected'); $('conn').className = 'badge ok'; };
  ws.onclose = (e) => {
    txt($('conn'), 'Reconnecting…'); $('conn').className = 'badge bad';
    if (e.code === 4401 || e.code === 4403) { txt($('conn'), 'Session ended: reload the page'); return; }
    setTimeout(connect, backoff); backoff = Math.min(15000, backoff * 2);
  };
  ws.onmessage = (e) => { let m; try { m = JSON.parse(e.data); } catch (_) { return; } if (m && m.v === 1) onMessage(m); };
}
setInterval(() => { if (ws && ws.readyState === 1) ws.send(JSON.stringify({ type: 'ping', payload: {} })); }, 25000);

function onMessage(m) {
  const p = m.payload || {};
  if (m.type === 'task_update') { plan = p.plan; renderPlan(); }
  else if (m.type === 'permission_request') { pending = { ...p, correlation_id: m.correlation_id || p.correlation_id }; openPerm(); }
  else if (m.type === 'confirmation_resolved') { if (pending && pending.confirmation_id === p.confirmation_id) closePerm(); log(`Approval: ${p.outcome}`); }
  else if (m.type === 'activity') log(String(p.message || ''));
}

// ---------- inbox / selection (click = simulated pointing) ----------
function renderInbox(d) {
  txt($('notice'), d.notice || '');
  const ul = $('inbox'); ul.replaceChildren();
  for (const em of d.emails || []) {
    const li = document.createElement('li'); const b = document.createElement('button'); b.type = 'button';
    txt(b, `${em.from_name} — ${em.subject}`);
    b.onclick = () => {
      selected = selected === em.id ? null : em.id;
      for (const x of ul.querySelectorAll('button')) x.classList.remove('sel');
      if (selected) b.classList.add('sel');
      txt($('selected'), selected ? `Pointing at: ${em.from_name} — ${em.subject}` : '');
    };
    li.appendChild(b); ul.appendChild(li);
  }
}

// ---------- tasks ----------
for (const c of document.querySelectorAll('.chip')) c.onclick = () => { $('text').value = c.textContent; $('text').focus(); };
$('form').onsubmit = async (e) => {
  e.preventDefault();
  const text = $('text').value.trim();
  if (!text) return;
  if (!$('consent').hidden) { log('Please accept the notice at the top first.'); return; }
  const r = await api('/api/task', 'POST', selected ? { text, selected_email_id: selected } : { text });
  if (r.status === 202) { log(`Command: "${text}"${selected ? ' (with the selected email)' : ''}`); $('text').value = ''; }
  else log(errText(r));
};
$('cancel').onclick = async () => { if (plan) { const r = await api(`/api/task/${plan.task_id}/cancel`, 'POST'); if (r.status !== 200) log(errText(r)); } };
function renderPlan() {
  if (!plan) return;
  txt($('goal'), plan.goal ? `${plan.goal} — ${plan.status}` : plan.status);
  const ol = $('steps'); ol.replaceChildren();
  for (const st of plan.steps || []) { const li = document.createElement('li'); li.className = st.status; txt(li, `${st.action} (${st.status})`); ol.appendChild(li); }
  txt($('error'), plan.error ? plan.error.message : '');
  $('cancel').hidden = ['completed', 'failed', 'cancelled'].includes(plan.status);
  if (plan.status === 'completed') log('Task completed. Any draft is simulated and unsent.');
}

// ---------- approval: trusted click only ----------
function openPerm() {
  const pv = pending.preview || {}; const f = pv.fields || {}; const id = pv.identified_email;
  txt($('permIdent'), id ? `${id.sender} — ${id.subject}` : 'New message');
  txt($('permTo'), f.to || '(no recipient)'); txt($('permSubject'), f.subject || ''); txt($('permBody'), f.body || '');
  const w = $('permWarn'); w.replaceChildren();
  for (const x of pv.warnings || []) { const d = document.createElement('p'); txt(d, x === 'suspicious_content' ? '⚠ This email contains suspicious instructions. They were treated as data and not followed.' : `⚠ ${x}`); w.appendChild(d); }
  $('perm').hidden = false; $('approve').disabled = false; $('reject').focus();
}
function closePerm() { pending = null; $('perm').hidden = true; }
async function decide(e, approved) {
  if (!e.isTrusted || !pending) return;
  $('approve').disabled = true;
  const r = await api('/api/task/confirm', 'POST', { confirmation_id: pending.confirmation_id, correlation_id: pending.correlation_id,
    step_index: pending.step_index, approved });
  if (r.status !== 200) log(errText(r));
  closePerm();
}
$('approve').onclick = (e) => decide(e, true);
$('reject').onclick = (e) => decide(e, false);
setInterval(() => {
  if (!pending) return;
  const left = Math.round(pending.expires_at - Date.now() / 1000);
  txt($('permTimer'), left > 0 ? `Expires in ${left} s` : 'Expired');
  if (left <= 0) $('approve').disabled = true;
}, 1000);

start();
