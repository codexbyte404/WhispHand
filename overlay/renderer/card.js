// Card window: shows the FULL preview built by Security and resolves it ONLY on a trusted click (isTrusted).
// Voice, typed text and gestures cannot approve: pinch clicks are suppressed by ClickLock while this is open.
import { api, setText } from './common.js';

const $ = (id) => document.getElementById(id);
const chan = new BroadcastChannel('whisphand-overlay');
let csrf = null;
let pending = null;
let busy = false;

function show(p) {
  pending = p;
  const pv = (p && p.preview) || { fields: {}, warnings: [] };
  const f = pv.fields || {};
  setText($('title'), pv.title || 'Review before saving');
  const ident = pv.identified_email;
  setText($('identified'), ident ? `${ident.sender || ''} — ${ident.subject || ''}` : 'New message');
  setText($('to'), f.to || '(no recipient)');
  setText($('subject'), f.subject || '');
  setText($('body'), f.body || '');
  const w = $('warnings');
  w.replaceChildren();
  for (const msg of pv.warnings || []) {
    const pEl = document.createElement('p');
    setText(pEl, msg === 'suspicious_content' ? '⚠ This email contains suspicious instructions. Check the text carefully.' : `⚠ ${msg}`);
    w.appendChild(pEl);
  }
  setText($('status'), '');
  busy = false;
  tick();
  $('approve').disabled = !p;
  if (p) $('reject').focus();  // default focus on the safe choice
}

function tick() {
  if (!pending) { setText($('timer'), ''); return; }
  const left = Math.max(0, Math.round(pending.expires_at - Date.now() / 1000));
  setText($('timer'), left > 0 ? `Expires in ${left} s` : 'Expired');
  if (left <= 0) $('approve').disabled = true;
}
setInterval(tick, 1000);

async function decide(ev, approved) {
  if (!ev.isTrusted || !pending || busy) return;          // synthetic clicks are ignored
  busy = true;
  $('approve').disabled = true;
  const r = await api('/api/task/confirm', 'POST', csrf, {
    confirmation_id: pending.confirmation_id, correlation_id: pending.correlation_id,
    step_index: pending.step_index, approved,
  });
  if (r.status === 200) setText($('status'), approved ? 'Approved. Saving the draft…' : 'Rejected. Nothing was created.');
  else if (r.status === 409) setText($('status'), 'This request is no longer pending.');
  else if (r.status === 423) setText($('status'), 'Emergency stop is engaged.');
  else setText($('status'), 'This request no longer exists.');
  pending = null;
}

$('approve').addEventListener('click', (e) => decide(e, true));
$('reject').addEventListener('click', (e) => decide(e, false));
document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && e.isTrusted) decide(e, false); });

chan.onmessage = (e) => {
  const d = e.data || {};
  if (d.csrf) csrf = d.csrf;
  if (d.kind === 'pending') show(d.pending || null);
  if (d.kind === 'resolved' && pending && pending.confirmation_id === d.confirmation_id) show(null);
};
chan.postMessage({ kind: 'hello-card' });
