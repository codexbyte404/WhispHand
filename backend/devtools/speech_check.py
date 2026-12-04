"""Real-Chrome check of the control panel's speech prerequisites (local dev tool).

Opens Chrome (dedicated temporary profile) on a page served from http://127.0.0.1 (a secure context, like the
control panel) and reports: Web Speech API presence, on-device availability for en-US, microphone devices,
and the live input level for a few seconds. Audio is measured in memory only; nothing is recorded or sent.
With --recognize it also runs on-device recognition for N seconds and prints the transcripts.

    .\\.venv\\Scripts\\python.exe -m backend.devtools.speech_check [--install] [--recognize 8]

The temporary profile is deleted afterwards, so --install only proves that the download works in this Chrome.
"""

from __future__ import annotations

import json
import sys
import tempfile

PAGE = """<!doctype html><meta charset=utf-8><title>speech check</title><body>
<button id=inst>install</button><script>
window.installResult = null;
document.getElementById('inst').onclick = async () => {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  try { window.installResult = String(await SR.install({ langs: ['en-US'], processLocally: true })); }
  catch (e) { window.installResult = 'error: ' + e.name + ' ' + e.message; }
};
window.runCheck = async (recSeconds) => {
  const out = {};
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  out.has_SpeechRecognition = !!window.SpeechRecognition;
  out.has_webkitSpeechRecognition = !!window.webkitSpeechRecognition;
  out.has_available = !!(SR && SR.available);
  out.has_install = !!(SR && SR.install);
  out.has_processLocally = !!(SR && ('processLocally' in SR.prototype));
  try { out.available_local_enUS = SR && SR.available ? await SR.available({ langs: ['en-US'], processLocally: true }) : 'no_api'; }
  catch (e) { out.available_local_enUS = 'error: ' + e.name + ' ' + e.message; }
  try { out.available_cloud_enUS = SR && SR.available ? await SR.available({ langs: ['en-US'], processLocally: false }) : 'no_api'; }
  catch (e) { out.available_cloud_enUS = 'error: ' + e.name; }
  try {
    const s = await navigator.mediaDevices.getUserMedia({ audio: true });
    const devs = await navigator.mediaDevices.enumerateDevices();
    out.mic_devices = devs.filter(d => d.kind === 'audioinput').map(d => d.label || '(no label)');
    out.track = s.getAudioTracks()[0].label;
    const ctx = new AudioContext(); const src = ctx.createMediaStreamSource(s); const an = ctx.createAnalyser();
    an.fftSize = 2048; src.connect(an); const buf = new Float32Array(an.fftSize); let peak = 0, sum = 0, n = 0;
    const t0 = performance.now();
    while (performance.now() - t0 < 3000) {
      an.getFloatTimeDomainData(buf); let r = 0; for (const v of buf) r += v * v; r = Math.sqrt(r / buf.length);
      peak = Math.max(peak, r); sum += r; n++; await new Promise(f => setTimeout(f, 50));
    }
    out.rms_avg = +(sum / n).toFixed(5); out.rms_peak = +peak.toFixed(5);
    s.getTracks().forEach(t => t.stop()); ctx.close();
  } catch (e) { out.mic_error = e.name + ': ' + e.message; }
  if (recSeconds > 0 && SR) {
    out.transcripts = []; out.rec_errors = [];
    await new Promise((done) => {
      const r = new SR(); r.lang = 'en-US'; r.continuous = true; r.interimResults = false;
      if ('processLocally' in r) r.processLocally = true;
      r.onresult = (e) => { for (let i = e.resultIndex; i < e.results.length; i++) if (e.results[i].isFinal) out.transcripts.push(e.results[i][0].transcript); };
      r.onerror = (e) => out.rec_errors.push(e.error);
      r.onstart = () => { out.rec_started = true; };
      r.onend = () => done();
      try { r.start(); } catch (e) { out.rec_errors.push('start: ' + e.name); done(); }
      setTimeout(() => { try { r.stop(); } catch (_) {} }, recSeconds * 1000);
    });
  }
  return out;
};
</script>"""


def main() -> int:
    rec = 0
    if "--recognize" in sys.argv:
        i = sys.argv.index("--recognize")
        rec = int(sys.argv[i + 1]) if len(sys.argv) > i + 1 else 8
    from playwright.sync_api import sync_playwright

    with tempfile.TemporaryDirectory(prefix="whisp_speech_") as prof, sync_playwright() as p:
        # Playwright disables component updates by default; the on-device language pack is a component.
        # --clean: drop ALL Playwright default flags (they include --disable-background-networking, which blocks
        # the language-pack download), so the browser behaves like the user's normal Chrome.
        ctx = p.chromium.launch_persistent_context(prof, channel="chrome", headless=False,
                                                   ignore_default_args=["--disable-component-update", "--disable-background-networking",
                                                                        "--disable-component-extensions-with-background-pages",
                                                                        "--disable-field-trial-config"] if "--clean" in sys.argv else ["--disable-component-update"],
                                                   args=["--window-position=-2400,0", "--window-size=400,300"])
        ctx.grant_permissions(["microphone"], origin="http://127.0.0.1:8765")
        page = ctx.new_page()
        page.route("http://127.0.0.1:8765/**", lambda r: r.fulfill(status=200, content_type="text/html", body=PAGE))
        page.goto("http://127.0.0.1:8765/check")
        print("Chrome", ctx.browser.version if ctx.browser else "(persistent)")
        if "--install" in sys.argv:  # a real click: SR.install needs a user activation, like the panel's button
            page.click("#inst")
            page.wait_for_function("window.installResult !== null", timeout=240_000)
            print("install result:", page.evaluate("window.installResult"))
        if rec:
            print(f"Recognizing for {rec} s: say 'Hey Whisp, search for weather in Pune'")
        res = page.evaluate("(s) => window.runCheck(s)", rec)
        print(json.dumps(res, indent=2))
        ctx.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
