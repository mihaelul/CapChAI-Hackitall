import json
import os
import sys
import tempfile
import threading
import time
import urllib.request
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
EXT = REPO / "extension"
API_PORT = int(os.environ.get("E2E_API_PORT", "8011"))
WEB_PORT = int(os.environ.get("E2E_WEB_PORT", "8766"))
API = f"http://127.0.0.1:{API_PORT}"

os.environ.setdefault("BUCLA_SECURITY_PROFILE", "production")
os.environ.setdefault("BUCLA_TOKEN_SECRET", "e2e-" + "k" * 44)
sys.path.insert(0, str(REPO / "server"))
sys.path.insert(0, str(REPO))

import uvicorn
from playwright.sync_api import sync_playwright

import main
from hardening import zones_for_target

REACTION_FRAMES = 20


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def start_servers():
    server = uvicorn.Server(uvicorn.Config(main.app, host="127.0.0.1", port=API_PORT, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    web = ThreadingHTTPServer(("127.0.0.1", WEB_PORT), partial(Quiet, directory=str(EXT)))
    threading.Thread(target=web.serve_forever, daemon=True).start()
    for _ in range(100):
        try:
            urllib.request.urlopen(f"{API}/health", timeout=1)
            return server, web
        except OSError:
            time.sleep(0.1)
    raise RuntimeError("API did not start")


def newest_accessible_session():
    candidates = [(s["created_at"], cid) for cid, s in main.SESSIONS.items() if s["mode"] == "accessible" and not s["used"]]
    return max(candidates)[1] if candidates else None


def post(path, payload):
    req = urllib.request.Request(f"{API}{path}", data=json.dumps(payload).encode(), headers={"content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read())


def run():
    server, web = start_servers()
    report = {}
    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            tempfile.mkdtemp(prefix="bucla_e2e_"),
            channel="chromium",
            headless=True,
            args=[f"--disable-extensions-except={EXT}", f"--load-extension={EXT}"],
        )
        sw = context.service_workers[0] if context.service_workers else context.wait_for_event("serviceworker")
        for _ in range(50):
            if sw.evaluate("chrome.storage.local.get('stats').then(d => Boolean(d.stats))"):
                break
            time.sleep(0.1)
        sw.evaluate(f"chrome.storage.local.set({{apiBase: '{API}'}})")
        if sw.evaluate("chrome.storage.local.get('apiBase').then(d => d.apiBase)") != API:
            raise RuntimeError("apiBase not applied")
        page = context.new_page()
        page.goto(f"http://127.0.0.1:{WEB_PORT}/demo.html")
        page.fill("#recipient", "e2e-recipient")
        page.click("#vault-form button[type='submit']")
        gate = page.wait_for_selector("iframe#bucla-2080-gate", timeout=5000).content_frame()
        gate.click("#bm-choose-visual")
        gate.wait_for_selector("#bm-mode-accessible:not(.bm-hidden)")
        gate.click("#bm-mode-accessible")
        cid = None
        for _ in range(100):
            cid = newest_accessible_session()
            if cid:
                break
            time.sleep(0.1)
        if not cid:
            raise RuntimeError(f"no accessible session; hint={gate.inner_text('#bm-hint')!r}")
        gate.wait_for_function("() => document.getElementById('bm-start-label').textContent.includes('ready')", timeout=10000)
        report["zone_grid_visible"] = gate.is_visible("#bm-zone-grid")
        session = main.SESSIONS[cid]
        plan = sorted(
            (j["frame"] + REACTION_FRAMES, str(min(zones_for_target(j["to_px"], main.CANVAS_W, main.CANVAS_H, 0.0))))
            for j in session["jumps"]
        )
        gate.click("#bm-start-btn")
        t0 = time.monotonic()
        for frame, key in plan:
            delay = t0 + frame / main.FPS - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            page.keyboard.press(key)

        gate.wait_for_selector("#bm-verdict:not(.bm-hidden)", timeout=15000)
        report["verdict"] = gate.get_attribute("#bm-verdict", "data-verdict")
        page.wait_for_selector("#receipt-box.show", timeout=15000)
        token = page.eval_on_selector("input[name='bucla_token']", "el => el.value")
        report["token_attached"] = token.startswith("v2.")
        report["siteverify_wrong_host"] = post("/api/token/verify", {"token": token, "host": "evil.example"}).get("error")
        report["siteverify"] = post("/api/token/verify", {"token": token, "host": f"127.0.0.1:{WEB_PORT}", "action": "form_submit"})
        report["siteverify_replay"] = post("/api/token/verify", {"token": token}).get("error")
        context.close()
    web.shutdown()
    server.should_exit = True
    print(json.dumps(report, indent=2))
    ok = (
        report["zone_grid_visible"]
        and report["verdict"] == "human"
        and report["token_attached"]
        and report["siteverify"].get("success")
        and report["siteverify_wrong_host"] == "host_mismatch"
        and report["siteverify_replay"] == "already_used"
    )
    print("E2E", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(run())
