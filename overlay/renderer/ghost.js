// Ghost renderer: renders ONLY the backend's whisp_state (PresenceController owns the state).
// It holds the overlay session and relays confirmation data to the card window over a same-origin BroadcastChannel.
import { api, envelopeOk, modeFor, setText } from './common.js';

const el = document.getElementById('whisp');
const cap = document.getElementById('caption');
const hint = document.getElementById('hint');
const chan = new BroadcastChannel('whisphand-overlay');
const bridge = window.whisphand || { setGhostVisible() {}, setCardVisible() {}, getLaunchToken: async () => null };
let csrf = null;
let connected = false;
let state = 'idle';
let pending = null;
let backoff = 1000;
let blockedTimer = null;

function render() {
  el.className = 'whisp ' + state;
  el.dataset.state = state;
  const m = modeFor(state, connected);
  bridge.setGhostVisible(m.ghost !== 'hidden');
  bridge.setCardVisible(m.card === 'interactive' && pending !== null);
  if (state === 'blocked') {
    clearTimeout(blockedTimer);
    blockedTimer = setTimeout(() => { if (state === 'blocked') bridge.setGhostVisible(false); }, 3000);
  }
}

function onMessage(m) {
  if (!envelopeOk(m)) return;
  const p = m.payload;
  if (m.type === 'whisp_state') {
    state = p.state; setText(cap, p.caption || ''); setText(hint, p.hint || '');
    if (state !== 'confirming') pending = null;
    render();
  } else if (m.type === 'permission_request') {
    pending = { ...p, correlation_id: m.correlation_id || p.correlation_id };
    chan.postMessage({ kind: 'pending', csrf, pending });
    render();
  } else if (m.type === 'confirmation_resolved') {
    chan.postMessage({ kind: 'resolved', confirmation_id: p.confirmation_id, outcome: p.outcome });
    if (pending && pending.confirmation_id === p.confirmation_id) pending = null;
    render();
  }
}

let ws = null;
function connect() {
  ws = new WebSocket(`ws://${location.host}/ws/events`);
  ws.onopen = () => { ws.send(JSON.stringify({ type: 'hello', payload: { csrf_token: csrf, role: 'overlay' } })); connected = true; backoff = 1000; render(); };
  ws.onmessage = (e) => { try { onMessage(JSON.parse(e.data)); } catch (_) { /* ignore malformed */ } };
  ws.onclose = (e) => {
    connected = false; render();
    if (e.code === 4401 || e.code === 4403) return;  // session gone: stay hidden, no loop
    setTimeout(connect, backoff + Math.random() * 250); backoff = Math.min(10000, backoff * 2);
  };
}

chan.onmessage = (e) => {
  if (e.data && e.data.kind === 'hello-card') chan.postMessage({ kind: 'pending', csrf, pending });
};

window.addEventListener('whisphand:estop', async () => {  // Ctrl+Alt+X from the Electron main process
  await api('/api/estop', 'POST', csrf);
  if (ws && ws.readyState === 1) ws.send(JSON.stringify({ type: 'control', payload: { action: 'estop' } }));
});

(async () => {
  const token = await bridge.getLaunchToken();
  const r = await api('/api/session', 'POST', null, { launch_token: token });
  if (r.status !== 200) { connected = false; render(); return; }
  csrf = r.data.csrf_token;
  connect();
})();
