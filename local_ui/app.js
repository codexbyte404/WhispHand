// WhispHand local control panel (plain JS). Owns the microphone: on-device Web Speech first, cloud only with consent.
// Non-wake speech never leaves the page. All dynamic text uses textContent.
import { controlOf, splitWake } from './speech.js';

const $ = (id) => document.getElementById(id);
const txt = (el, s) => { el.textContent = s == null ? '' : String(s); };
let csrf = null, ws = null, status = null, plan = null, pending = null, lastEngine = undefined;
let awake = false, awakeTimer = null;

async function api(path, method = 'GET', body) {
  const r = await fetch(path, { method, credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', ...(csrf && method !== 'GET' ? { 'X-WhispHand-CSRF': csrf } : {}) },
    body: body ? JSON.stringify(body) : undefined });
  let data = null; try { data = await r.json(); } catch (_) {}
  return { status: r.status, data };
}
function send(type, payload) { if (ws && ws.readyState === 1) ws.send(JSON.stringify({ type, payload })); }
function log(line) {
  const d = document.createElement('div');
  txt(d, `${new Date().toLocaleTimeString()}  ${line}`);
  $('log').prepend(d);
  while ($('log').childElementCount > 200) $('log').lastChild.remove();
}

let backoff = 1000;
function connect() {
  ws = new WebSocket(`ws://${location.host}/ws/events`);
  ws.onopen = () => { send('hello', { csrf_token: csrf, role: 'dashboard' }); backoff = 1000; txt($('conn'), 'Connected'); $('conn').className = 'badge ok'; if (speechMode !== 'backend') voiceStatus(recActive ? 'wake_listening' : 'off'); };
  ws.onclose = (e) => {
    txt($('conn'), 'Disconnected'); $('conn').className = 'badge bad';
    if (e.code === 4401 || e.code === 4403) { txt($('conn'), 'Session ended: reopen WhispHand'); return; }
    setTimeout(connect, backoff + Math.random() * 250); backoff = Math.min(10000, backoff * 2);
  };
  ws.onmessage = (e) => { let m; try { m = JSON.parse(e.data); } catch (_) { return; } if (m && m.v === 1) onMessage(m); };
}

function onMessage(m) {
  const p = m.payload || {};
  switch (m.type) {
    case 'system_status': status = p; renderStatus(); break;
    case 'task_update': plan = p.plan; renderPlan(); break;
    case 'permission_request': pending = { ...p, correlation_id: m.correlation_id || p.correlation_id }; openPerm(); break;
    case 'confirmation_resolved': if (pending && pending.confirmation_id === p.confirmation_id) closePerm(); log(`Approval ${p.outcome}`); break;
    case 'activity': log(p.message === 'busy' ? 'Busy: one task at a time' : String(p.message || '')); break;
    case 'whisp_state': renderWhisp(p); if (p.state === 'idle') setAwake(false); break;
    case 'gesture_event': log(`Gesture: ${p.type === 'activate' ? 'pointing' : 'pinch click'}`); break;
    // x is null only when no hand is detected; "pause" with a position means a hand that is not pointing (e.g. a fist).
    // x is null only when no hand is detected; "pause" with a position means a hand that is not pointing (palm, fist)
    case 'cursor_state': {
      const what = { move: 'Moving the cursor', pinch: 'Pinch (click)', scroll: 'Scrolling' }[p.state]
        || ({ palm: 'Open palm: cursor paused', fist: 'Fist: cursor paused' }[p.hand] || 'Hand detected (not pointing)');
      txt($('gestureState'), p.x == null ? `No hand in view · ${p.fps} fps`
        : `${what}${p.armed ? '' : ' · not armed (cursor does not move)'}${p.locked ? ' · clicks locked' : ''} · ${p.fps} fps${p.infer_ms ? ` · ${p.infer_ms} ms` : ''}`);
      break;
    }
    case 'voice_event': txt($('partial'), p.transcript); if (p.is_final) log(`Heard: "${p.transcript}"`); break;
  }
}
// ---------- Whisp state: hero animation, mic label, short sounds ----------
let whispState = 'idle', audioCtx = null;
const MIC_LABEL = { idle: 'Hey Whisp', listening: 'Listening…', thinking: 'Thinking…', executing: 'Working…',
  confirming: 'Waiting for approval', success: 'Done', error: 'Try again', blocked: 'Stopped' };
function tone(freqs, dur = 0.12, gain = 0.05) {
  try {
    audioCtx = audioCtx || new AudioContext();
    let t = audioCtx.currentTime;
    for (const f of freqs) {
      const o = audioCtx.createOscillator(), g = audioCtx.createGain();
      o.type = 'sine'; o.frequency.value = f; g.gain.setValueAtTime(0, t);
      g.gain.linearRampToValueAtTime(gain, t + 0.015); g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
      o.connect(g).connect(audioCtx.destination); o.start(t); o.stop(t + dur + 0.02); t += dur * 0.8;
    }
  } catch (_) { /* audio feedback is optional */ }
}
function renderWhisp(p) {
  const prev = whispState; whispState = p.state || 'idle';
  const hero = $('hero'); hero.dataset.state = whispState;
  txt($('micLabel'), MIC_LABEL[whispState] || 'Hey Whisp');
  txt($('voiceState'), p.caption || voiceLabel(whispState));
  if (whispState === 'listening' && prev !== 'listening') {
    hero.classList.remove('woke'); void hero.offsetWidth; hero.classList.add('woke');   // restart the pop animation
    tone([660, 880]);
  } else if (whispState === 'success' && prev !== 'success') tone([784, 1046], 0.14);
  else if (whispState === 'error' && prev !== 'error') tone([330, 247], 0.16);
  else if (whispState === 'confirming' && prev !== 'confirming') tone([587], 0.18);
  if (whispState === 'idle') txt($('partial'), '');
}

// The idle label keeps the specific reason set by checkSpeech()/offerCloud() instead of a generic "unavailable".
const voiceLabel = (s) => ({ idle: speechMode === 'backend' ? 'Say "Hey Whisp", or click the button'
    : speechMode === 'local' ? 'Waiting for "Hey Whisp"'
    : speechMode === 'cloud' ? 'Hold "Hold to talk (cloud)" and speak (wake word needs on-device speech)'
    : (voiceHint || 'Voice unavailable (type commands below)'),
  listening: 'Listening…', thinking: 'Thinking…', executing: 'Working…', confirming: 'Waiting for your approval',
  success: 'Done', error: 'Something went wrong', blocked: 'Stopped' }[s] || s);

function renderStatus() {
  if (!status) return;
  const s = status.settings || {};
  for (const k of ['camera_enabled', 'mic_enabled', 'wake_word_enabled', 'gesture_control_armed']) if ($(k)) $(k).checked = !!s[k];
  for (const el of document.querySelectorAll('[data-consent]')) el.checked = !!(status.consent || {})[el.dataset.consent];
  $('armedBadge').hidden = !s.gesture_control_armed;
  const dis = status.gesture_disarm || {};
  txt($('armState'), !s.gesture_control_armed && dis.reason
    ? `Gesture control was turned off at ${new Date(dis.at * 1000).toLocaleTimeString()}: ${dis.reason}.` : '');
  const es = status.estop || {};
  $('estopBanner').hidden = !es.engaged;
  $('gesture_control_armed').disabled = !!es.engaged;
  if (status.tool_mode) {
    const live = status.tool_mode === 'live';
    $('modeBadge').hidden = false; $('modeBadge').className = live ? 'badge warn' : 'badge';
    txt($('modeBadge'), live ? 'Live desktop actions' : 'Simulated tools (nothing real is changed)');
  }
  for (const el of document.querySelectorAll('[data-tune]')) {
    const k = el.dataset.tune;
    if (s[k] !== undefined && document.activeElement !== el) { el.value = s[k]; txt($('o_' + k), s[k]); }
  }
  if (status.speech_engine !== lastEngine) { lastEngine = status.speech_engine; if (csrf) checkSpeech(); }
  const vm = (status.modules || {}).voice || {};
  if (speechMode === 'backend' && vm.state === 'error') txt($('voiceState'), vm.detail === 'mic_silent'
    ? 'The microphone delivers no sound: check that it is not muted or blocked in Windows Settings > Privacy > Microphone.'
    : `Microphone listener stopped (${vm.detail || 'error'})`);
  if (speechMode === 'backend' && !s.mic_enabled) txt($('voiceState'), 'Microphone is off');
  const llm = (status.modules || {}).llm || {};
  if (llm.state === 'error' && !plan) txt($('taskError'), llm.detail === 'gemini_not_configured'
    ? 'Gemini is not configured: add GEMINI_API_KEY and GEMINI_MODEL to .env in the WhispHand folder, then restart.'
    : `AI service: ${llm.detail || llm.state}`);
  const g = (status.modules || {}).gesture || {};
  if (g.state && g.state !== 'ready') txt($('gestureState'), `Camera: ${g.state}${g.detail ? ' (' + g.detail + ')' : ''}`);
  const b = status.browser || {};
  const msg = { not_initialized: 'Gmail is not set up yet: click "Set up WhispHand Gmail window" and sign in once.',
    needs_login: 'Sign in to Gmail in the WhispHand Chrome window, then close that window.',
    crashed: 'The WhispHand browser stopped. It restarts on the next Gmail task.' }[b.state];
  $('browserBanner').hidden = !msg; txt($('browserBanner'), msg || '');
  const lock = status.click_lock || {};
  txt($('lockState'), lock.locked ? `Gesture clicks are locked (${(lock.reasons || []).join(', ')}).` : '');
}

function renderPlan() {
  if (!plan) return;
  // A step done by a simulated tool did NOT happen on this computer: say so instead of a plain "done".
  const sim = (st) => !!(st.result && st.result.data && st.result.data.simulated);
  const anySim = (plan.steps || []).some(sim);
  const label = plan.status === 'completed' && anySim ? 'completed (simulated: nothing real was changed)' : plan.status;
  txt($('taskGoal'), plan.goal ? `${plan.goal} — ${label}` : label);
  const ol = $('steps'); ol.replaceChildren();
  for (const st of plan.steps || []) {
    const li = document.createElement('li'); li.className = st.status;
    const err = st.result && st.result.error ? `: ${st.result.error.message}` : '';
    txt(li, `${st.action} (${st.status}${sim(st) ? ', simulated, not actually done' : ''}${err})`);
    ol.appendChild(li);
  }
  txt($('taskError'), plan.error ? plan.error.message : '');
  $('cancelTask').hidden = ['completed', 'failed', 'cancelled'].includes(plan.status);
}

// ---------- approval (trusted click only; voice can never approve) ----------
function openPerm() {
  const pv = pending.preview || {}; const f = pv.fields || {};
  const id = pv.identified_email;
  txt($('permIdent'), id ? `${id.sender} — ${id.subject}` : 'New message');
  txt($('permTo'), f.to || '(no recipient)'); txt($('permSubject'), f.subject || ''); txt($('permBody'), f.body || '');
  const w = $('permWarnings'); w.replaceChildren();
  for (const x of pv.warnings || []) {
    const d = document.createElement('p');
    txt(d, x === 'suspicious_content' ? '⚠ The email contains suspicious instructions. Check the text.' : `⚠ ${x}`);
    w.appendChild(d);
  }
  $('permModal').hidden = false; $('permApprove').disabled = false; $('permReject').focus();
}
function closePerm() { pending = null; $('permModal').hidden = true; }
async function decide(e, approved) {
  if (!e.isTrusted || !pending) return;
  $('permApprove').disabled = true;
  const r = await api('/api/task/confirm', 'POST', { confirmation_id: pending.confirmation_id,
    correlation_id: pending.correlation_id, step_index: pending.step_index, approved });
  if (r.status !== 200) log(`Approval request not accepted (${r.status})`);
  closePerm();
}
setInterval(() => {
  if (!pending) return;
  const left = Math.round(pending.expires_at - Date.now() / 1000);
  txt($('permTimer'), left > 0 ? `Expires in ${left} s` : 'Expired');
  if (left <= 0) $('permApprove').disabled = true;
}, 1000);

// ---------- consent dialog (holds the ClickLock while open) ----------
const CONSENT_TEXT = {
  transcripts_to_llm: "Your typed and spoken commands, and a short description of what you point at, are sent to Google's Gemini API to plan the task. On a free-tier key Google may use this to improve its products and reviewers may read it.",
  email_content_to_llm: 'To write a reply, the text of the email you selected (up to its last 3 messages) is sent to Gemini. Use a test mailbox: on a free-tier key Google may use it to improve its products.',
  cloud_speech: "If on-device recognition is unavailable, microphone audio is sent to Chrome's speech service (Google) only while you hold the talk button. Wake-word listening never uses the cloud.",
};
function askConsent(flag) {
  return new Promise((resolve) => {
    if (!ws || ws.readyState !== 1) { log('Reconnecting, try again'); resolve(false); return; }
    send('control', { action: 'ui_lock', reason: 'consent_dialog' });
    txt($('consentText'), CONSENT_TEXT[flag] || flag);
    $('consentDialog').hidden = false; $('consentNo').focus();
    const done = (ok) => {
      $('consentDialog').hidden = true; send('control', { action: 'ui_unlock', reason: 'consent_dialog' });
      $('consentYes').onclick = $('consentNo').onclick = null; resolve(ok);
    };
    $('consentYes').onclick = (e) => done(e.isTrusted);
    $('consentNo').onclick = () => done(false);
  });
}

// ---------- speech ----------
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
let speechMode = 'unavailable', rec = null, recActive = false, startedAt = null, wokeThisUtterance = false, restartDelay = 500;
let voiceHint = '';
function setVoiceHint(s) { voiceHint = s; txt($('voiceState'), s); }

function setAwake(v) { awake = v; clearTimeout(awakeTimer); if (v) awakeTimer = setTimeout(() => { awake = false; }, 8000); }
function voiceStatus(state, reason) {
  send('voice_status', { state, speech_mode: speechMode === 'local' || speechMode === 'cloud' ? speechMode : 'unavailable', reason });
}
function source() { return speechMode === 'cloud' ? 'speech_cloud' : 'speech_local'; }
function uid() { return Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, '0')).join(''); }

function sendFinal(text, conf) {
  const now = Date.now() / 1000;
  send('voice_event', { utterance_id: uid(), transcript: text.slice(0, 500), confidence: Math.max(0, Math.min(1, conf || 0.9)),
    is_final: true, started_at: Math.min(startedAt || now, now), timestamp: now, source: source() });
}

function handleFinal(text, conf) {
  const ctl = controlOf(text) || controlOf(splitWake(text).rest);
  if (ctl) { send('control', { action: ctl }); log(`Voice control: ${ctl}`); if (ctl === 'estop') api('/api/estop', 'POST'); return; }
  const { wake, rest } = splitWake(text);
  if (wake) {
    if (!wokeThisUtterance) send('control', { action: 'wake' });
    setAwake(true);
    if (rest.split(' ').length >= 2) sendFinal(rest, conf);
    return;
  }
  if (awake || speechMode === 'cloud') { setAwake(true); sendFinal(text, conf); }
  // otherwise: not addressed to Whisp, discarded here and never sent anywhere
}

function makeRec(local) {
  const r = new SR();
  r.lang = 'en-US'; r.interimResults = true; r.continuous = local; r.maxAlternatives = 1;
  if ('processLocally' in r) r.processLocally = local;   // on-device only; must fail, not fall back, when unavailable
  r.onresult = (e) => {
    for (let i = e.resultIndex; i < e.results.length; i++) {
      const res = e.results[i]; const t = res[0].transcript;
      if (!res.isFinal) {
        if (startedAt === null) startedAt = Date.now() / 1000;
        if (!wokeThisUtterance && splitWake(t).wake && $('wake_word_enabled').checked) { wokeThisUtterance = true; send('control', { action: 'wake' }); setAwake(true); }
        if (awake) send('voice_event', { utterance_id: 'partial', transcript: t.slice(0, 500), confidence: 0.5, is_final: false,
          started_at: startedAt, timestamp: Date.now() / 1000, source: source() });
      } else {
        handleFinal(t, res[0].confidence);
        startedAt = null; wokeThisUtterance = false;
      }
    }
  };
  r.onerror = (e) => {
    if (e.error === 'not-allowed' || e.error === 'service-not-allowed') { log('Microphone permission denied'); voiceStatus('unavailable', 'permission_denied'); recActive = false; }
    else if (e.error === 'language-not-supported') { log('On-device speech is not available for English here'); recActive = false; offerCloud('On-device speech is not available for English here.'); voiceStatus(speechMode === 'cloud' ? 'off' : 'unavailable', 'local_unavailable'); }
    else if (e.error !== 'no-speech' && e.error !== 'aborted') log(`Speech recognition error: ${e.error}`);
  };
  r.onend = () => {
    if (recActive && local && $('mic_enabled').checked) { setTimeout(() => { try { r.start(); } catch (_) {} }, restartDelay); restartDelay = Math.min(5000, restartDelay * 1.5); }
  };
  r.onstart = () => { restartDelay = 500; };
  return r;
}

function startListening() {
  if (!$('mic_enabled').checked || speechMode !== 'local' || recActive) return;
  rec = makeRec(true); recActive = true;
  try { rec.start(); txt($('voiceState'), 'Waiting for "Hey Whisp"'); voiceStatus('wake_listening'); } catch (_) {}
}
function stopListening() { const was = recActive; recActive = false; try { rec && rec.stop(); } catch (_) {} if (was) voiceStatus('off'); }

// Cloud recognition is push-to-talk only and needs both the consent and speech_mode=cloud_allowed (plan 8.x, voice-engine D7).
function cloudAllowed() { return !!((status && status.consent || {}).cloud_speech && (status && status.settings || {}).speech_mode === 'cloud_allowed'); }

function offerCloud(prefix) {
  speechMode = 'unavailable';
  if (cloudAllowed()) {
    speechMode = 'cloud'; $('ptt').hidden = false;
    setVoiceHint(`${prefix} Until then, hold "Hold to talk (cloud)" and speak.`);
  } else {
    $('ptt').hidden = true;
    setVoiceHint(`${prefix} Type commands, or allow cloud speech in Security & privacy for push-to-talk.`);
  }
}

async function checkSpeech() {
  // The backend's offline listener owns the microphone when it runs: the page must not open a second recognizer.
  if (status && status.speech_engine === 'local_vosk') {
    speechMode = 'backend'; $('installSpeech').hidden = true; $('ptt').hidden = true;
    stopListening();
    setVoiceHint('Say "Hey Whisp", or click the button');
    return;
  }
  if (status && (status.modules || {}).voice && status.modules.voice.state === 'error') {
    log(`On-device listener: ${status.modules.voice.detail || 'error'} (falling back to browser speech)`);
  }
  if (!SR) { speechMode = 'unavailable'; setVoiceHint('No speech recognition in this browser. Use Chrome, or type commands.'); voiceStatus('unavailable', 'unsupported_browser'); return; }
  let avail = 'unavailable';
  try { avail = SR.available ? await SR.available({ langs: ['en-US'], processLocally: true }) : 'unavailable'; } catch (_) {}
  log(`On-device speech (en-US): ${avail}`);
  if (avail === 'available') { speechMode = 'local'; $('installSpeech').hidden = true; $('ptt').hidden = true; voiceHint = ''; startListening(); return; }
  if (avail === 'downloadable' || avail === 'downloading') {
    $('installSpeech').hidden = false;
    offerCloud('"Hey Whisp" needs on-device speech: click "Download on-device speech" once (then restart WhispHand).');
    voiceStatus(speechMode === 'cloud' ? 'off' : 'unavailable', 'local_downloadable'); return;
  }
  $('installSpeech').hidden = true;
  offerCloud('On-device speech is unavailable in this Chrome, so "Hey Whisp" cannot listen.');
  voiceStatus(speechMode === 'cloud' ? 'off' : 'unavailable', 'local_unavailable');
}

// ---------- controls ----------
function wire() {
  $('installSpeech').onclick = async (e) => {
    if (!e.isTrusted) return;
    txt($('voiceState'), 'Downloading on-device speech… (this can take a few minutes)');
    $('installSpeech').disabled = true;
    let ok = false;
    try { ok = await SR.install({ langs: ['en-US'], processLocally: true }); } catch (err) { log(`Speech download failed (${err && err.name})`); }
    $('installSpeech').disabled = false;
    if (ok) log('On-device speech installed. If "Hey Whisp" does not react, close and restart WhispHand (known Chrome issue).');
    checkSpeech();
  };
  $('ptt').onpointerdown = () => { if (speechMode !== 'cloud') return; send('control', { action: 'wake' }); setAwake(true); rec = makeRec(false); try { rec.start(); } catch (_) {} };
  $('ptt').onpointerup = () => { try { rec && rec.stop(); } catch (_) {} };
  $('wakeBtn').onclick = () => {
    if (whispState === 'listening') { send('control', { action: 'dismiss' }); setAwake(false); return; }
    send('control', { action: 'wake' }); setAwake(true);
  };
  $('dismissBtn').onclick = () => { send('control', { action: 'dismiss' }); setAwake(false); };
  $('typed').onsubmit = async (e) => {
    e.preventDefault();
    const text = $('typedText').value.trim();
    if (!text || text.length > 500) return;
    const r = await api('/api/task', 'POST', { text });
    if (r.status === 202) { $('typedText').value = ''; log(`Typed: "${text}"`); }
    else log(r.status === 409 ? 'Busy: one task at a time' : r.status === 423 ? 'Emergency stop is engaged' : `Not accepted (${r.status})`);
  };
  $('cancelTask').onclick = () => plan && api(`/api/task/${plan.task_id}/cancel`, 'POST');
  $('estop').onclick = async () => { await api('/api/estop', 'POST'); send('control', { action: 'estop' }); };
  $('estopReset').onclick = (e) => e.isTrusted && api('/api/estop/reset', 'POST');
  $('browserSetup').onclick = (e) => e.isTrusted && api('/api/browser/setup', 'POST');
  $('permApprove').onclick = (e) => decide(e, true);
  $('permReject').onclick = (e) => decide(e, false);
  for (const k of ['camera_enabled', 'mic_enabled', 'wake_word_enabled', 'gesture_control_armed']) {
    $(k).onchange = async (e) => {
      const r = await api('/api/settings', 'POST', { [k]: e.target.checked });
      if (r.status !== 200) { e.target.checked = !e.target.checked; log(`Setting refused (${r.status})`); }
      if (k === 'mic_enabled' && speechMode !== 'backend') { e.target.checked ? checkSpeech() : stopListening(); }
    };
  }
  const TUNE_DEFAULTS = { gesture_sensitivity: 1.6, gesture_smoothing: 0.5, pinch_threshold: 0.3, click_cooldown_ms: 400, scroll_speed: 1.0 };
  for (const el of document.querySelectorAll('[data-tune]')) {
    el.oninput = () => txt($('o_' + el.dataset.tune), el.value);
    el.onchange = async () => {
      const k = el.dataset.tune, v = Number(el.value);
      const r = await api('/api/settings', 'POST', { [k]: k === 'click_cooldown_ms' ? Math.round(v) : v });
      if (r.status !== 200) log(`Calibration refused (${r.status})`);
    };
  }
  $('tuneReset').onclick = async () => {
    const r = await api('/api/settings', 'POST', TUNE_DEFAULTS);
    if (r.status === 200) log('Calibration reset to defaults'); else log(`Calibration refused (${r.status})`);
  };
  for (const el of document.querySelectorAll('[data-consent]')) {
    el.onchange = async (e) => {
      const flag = el.dataset.consent, want = e.target.checked;
      if (want && !(await askConsent(flag))) { e.target.checked = false; return; }
      const r = await api('/api/settings/consent', 'POST', { flag, value: want });
      if (r.status !== 200) { e.target.checked = !want; return; }
      if (flag === 'cloud_speech') {
        await api('/api/settings', 'POST', { speech_mode: want ? 'cloud_allowed' : 'local_only' });
        if (speechMode !== 'local') { speechMode = want ? 'cloud' : 'unavailable'; $('ptt').hidden = !want; }
      }
    };
  }
}

// ---------- start ----------
(async () => {
  wire();
  const m = location.hash.match(/launch=([\w-]+)/);
  const token = m ? m[1] : null;
  history.replaceState(null, '', location.pathname);   // the one-time token never stays in the URL
  let r;
  try { r = await api('/api/session', 'POST', { launch_token: token }); }
  catch (_) { r = { status: 0, data: null }; }
  if (r.status !== 200) {
    const code = (r.data && r.data.error && r.data.error.code) || '';
    const why = r.status === 0 ? 'The WhispHand backend is not reachable. Start it with "python -m backend.launcher".'
      : !token ? 'This window has no sign-in link (it was reloaded or opened by hand). Close it and restart WhispHand.'
      : r.status === 401 ? 'The one-time sign-in link was rejected: it was already used, expired, or belongs to a different WhispHand instance (for example an older one still running on the same port). Close all WhispHand windows and restart WhispHand.'
      : r.status === 403 ? 'The backend refused this window (Host/Origin check). Open WhispHand only through the launcher.'
      : `Session could not start (HTTP ${r.status}${code ? ', ' + code : ''}). Close and reopen WhispHand.`;
    txt($('conn'), 'Session could not start'); $('conn').className = 'badge bad';
    txt($('voiceState'), 'Not connected'); txt($('gestureState'), 'Not connected');
    log(why);
    return;
  }
  csrf = r.data.csrf_token;
  connect();
  const st = await api('/api/status'); if (st.status === 200) { status = st.data; renderStatus(); }
  checkSpeech();
})();
