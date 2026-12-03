// Pure speech helpers (wake word, stop phrases). No browser APIs here, so they are unit-testable.
export const WAKE = ['hey whisp', 'hey wisp', 'hey whisper', 'hey whispy', 'hey whist', 'hey wish', 'a whisp', 'hey whisk'];
export const STOP = ['stop', 'cancel', 'never mind', 'nevermind'];
export const ESTOP = ['emergency stop'];
export const DISMISS = ['dismiss', 'go away'];

export function norm(s) {
  return String(s || '').toLowerCase().replace(/[^\p{L}\p{N}\s']/gu, ' ').replace(/\s+/g, ' ').trim();
}

// Returns {wake: bool, rest: string}: rest is the command after the wake phrase in the same utterance.
export function splitWake(text) {
  const t = norm(text);
  for (const w of WAKE) {
    const i = t.indexOf(w);
    if (i !== -1) return { wake: true, rest: t.slice(i + w.length).trim() };
  }
  return { wake: false, rest: t };
}

// Whole-utterance control phrases. Voice can cancel or stop; it can NEVER approve ("yes"/"approve" mean nothing).
export function controlOf(text) {
  const t = norm(text);
  if (ESTOP.includes(t)) return 'estop';
  if (STOP.includes(t)) return 'cancel_task';
  if (DISMISS.includes(t)) return 'dismiss';
  return null;
}
