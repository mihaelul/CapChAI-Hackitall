import importlib.util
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
VISUAL_PORT, AUDIO_PORT, GATEWAY_PORT, WEB_PORT = 8051, 8052, 8053, 8791
GATEWAY = f"http://127.0.0.1:{GATEWAY_PORT}"

os.environ["BUCLA_SECURITY_PROFILE"] = "production"
os.environ["BUCLA_TOKEN_SECRET"] = "gw-" + "k" * 44
os.environ["BUCLA_VISUAL_URL"] = f"http://127.0.0.1:{VISUAL_PORT}"
os.environ["BUCLA_AUDIO_URL"] = f"http://127.0.0.1:{AUDIO_PORT}"

sys.path.insert(0, str(REPO / "server"))
sys.path.insert(0, str(REPO / "audio_engine"))
import main as visual
import audio_server
from hardening import zones_for_target

_spec = importlib.util.spec_from_file_location("bucla_gateway", REPO / "gateway" / "main.py")
gateway = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gateway)

import uvicorn
from playwright.sync_api import sync_playwright

REACTION_FRAMES = 20


def serve(app, port):
    uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")).run()


def wait(url):
    for _ in range(100):
        try:
            with urllib.request.urlopen(url, timeout=1) as r:
                if r.status == 200:
                    return True
        except OSError:
            time.sleep(0.1)
    return False


def newest_accessible_session():
    items = [(s["created_at"], cid) for cid, s in visual.SESSIONS.items() if s["mode"] == "accessible" and not s["used"]]
    return max(items)[1] if items else None


def post_gateway(path, payload):
    req = urllib.request.Request(f"{GATEWAY}{path}", data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())


def run():
    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

    for app, port in ((visual.app, VISUAL_PORT), (audio_server.app, AUDIO_PORT), (gateway.app, GATEWAY_PORT)):
        threading.Thread(target=serve, args=(app, port), daemon=True).start()
    web = ThreadingHTTPServer(("127.0.0.1", WEB_PORT), partial(Quiet, directory=str(EXT)))
    threading.Thread(target=web.serve_forever, daemon=True).start()
    assert wait(f"{GATEWAY}/health") and wait(f"http://127.0.0.1:{VISUAL_PORT}/health")

    report = {}
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            tempfile.mkdtemp(prefix="bucla_gw_"), channel="chromium", headless=True,
            args=[f"--disable-extensions-except={EXT}", f"--load-extension={EXT}"],
        )
        sw = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        for _ in range(50):
            if sw.evaluate("chrome.storage.local.get('stats').then(d => Boolean(d.stats))"):
                break
            time.sleep(0.1)
        sw.evaluate(f"chrome.storage.local.set({{apiBase: '{GATEWAY}'}})")

        page = ctx.new_page()
        page.goto(f"http://127.0.0.1:{WEB_PORT}/demo.html")
        page.fill("#recipient", "gw")
        page.click("#vault-form button[type='submit']")
        gate = page.wait_for_selector("iframe#bucla-2080-gate", timeout=5000).content_frame()
        gate.click("#bm-choose-visual")
        gate.wait_for_selector("#bm-mode-accessible:not(.bm-hidden)")
        gate.click("#bm-mode-accessible")
        gate.wait_for_function("() => document.getElementById('bm-start-label').textContent.includes('ready')", timeout=10000)

        cid = None
        for _ in range(100):
            cid = newest_accessible_session()
            if cid:
                break
            time.sleep(0.1)
        session = visual.SESSIONS[cid]
        plan = sorted(
            (j["frame"] + REACTION_FRAMES, str(min(zones_for_target(j["to_px"], visual.CANVAS_W, visual.CANVAS_H, 0.0))))
            for j in session["jumps"]
        )
        gate.click("#bm-start-btn")
        t0 = time.monotonic()
        for frame, key in plan:
            delay = t0 + frame / visual.FPS - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            page.keyboard.press(key)

        gate.wait_for_selector("#bm-verdict:not(.bm-hidden)", timeout=15000)
        report["verdict"] = gate.get_attribute("#bm-verdict", "data-verdict")
        page.wait_for_selector("#receipt-box.show", timeout=15000)
        token = page.eval_on_selector("input[name='bucla_token']", "el => el.value")
        report["token_via_gateway"] = token.startswith("v2.")
        report["siteverify_via_gateway"] = post_gateway(
            "/api/token/verify", {"token": token, "host": f"127.0.0.1:{WEB_PORT}", "action": "form_submit"}
        ).get("success")
        ctx.close()
    web.shutdown()

    print(json.dumps(report, indent=2))
    ok = report["verdict"] == "human" and report["token_via_gateway"] and report["siteverify_via_gateway"]
    print("E2E GATEWAY", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(run())
