// Shared helpers for the ghost and the card (plain ES module). Text is always set with textContent.
export function envelopeOk(m) {
  return m && m.v === 1 && typeof m.type === 'string' && typeof m.payload === 'object';
}

export function setText(el, s) { el.textContent = s == null ? '' : String(s); }

// Window modes from the Whisp state (pure; tested): ghost is never interactive.
export function modeFor(state, connected) {
  if (!connected) return { ghost: 'hidden', card: 'hidden' };
  if (state === 'idle') return { ghost: 'hidden', card: 'hidden' };
  return { ghost: 'passive', card: state === 'confirming' ? 'interactive' : 'hidden' };
}

export async function api(path, method, csrf, body) {
  const r = await fetch(path, {
    method, credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', ...(csrf ? { 'X-WhispHand-CSRF': csrf } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  let data = null;
  try { data = await r.json(); } catch (_) { data = null; }
  return { status: r.status, data };
}
