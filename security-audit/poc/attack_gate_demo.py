"""Red-team harness: run the framediff bot against the REAL extension gate on demo.html.

Unlike agent_lab (which drives lab.html's window.__lab harness), this loads the
Chrome extension, triggers the gate on the local demo page, and runs the solver
against the gate's own iframe canvas. Local test page only.

    .venv/bin/python security-audit/poc/attack_gate_demo.py --trials 3
    .venv/bin/python security-audit/poc/attack_gate_demo.py --headed    # watch it
"""
import argparse
import colorsys
import os
import sys
import tempfile
import threading
import time
import urllib.request
from datetime import datetime
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
EXT = REPO / "extension"
sys.path.insert(0, str(REPO / "server"))
sys.path.insert(0, str(REPO / "agent_lab"))

import numpy as np
import uvicorn
from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright

import main
from harness.framediff import CanvasFrame, DiscLocator, FrameDiffAgent, TrackingState

POLL_S = 0.004
FPS = 60

READ_GATE_JS = """() => {
  const v = document.getElementById('bm-verdict');
  const finished = !!v && !v.classList.contains('bm-hidden');
  const verdict = v ? v.getAttribute('data-verdict') : null;
  const c = document.getElementById('bm-canvas');
  let bits = null, w = 0, h = 0;
  if (c) {
    w = c.width; h = c.height;
    const d = c.getContext('2d').getImageData(0, 0, w, h).data;
    let s = '';
    for (let i = 0; i < d.length; i += 4) s += d[i] > 100 ? '1' : '0';
    bits = s;
  }
  return { finished, verdict, w, h, bits };
}"""


class GateEnvironment:
    """Adapter exposing the LabEnvironment surface the solver needs, over the gate iframe."""

    def __init__(self, page, gate):
        self.page = page
        self.gate = gate
        self.cursor = (0.0, 0.0)
        self.start_time = None
        self._canvas = None
        self.path_log = []

    def canvas_rect(self):
        if self._canvas is None:
            self._canvas = self.gate.eval_on_selector(
                "#bm-canvas",
                "el => { const b = el.getBoundingClientRect(); return {x: b.left, y: b.top, w: b.width, h: b.height}; }",
            )
        return self._canvas

    def click_start(self):
        box = self.gate.eval_on_selector(
            "#bm-start-btn",
            "el => { const b = el.getBoundingClientRect(); return {x: b.left + b.width/2, y: b.top + b.height/2}; }",
        )
        self.page.mouse.move(box["x"], box["y"])
        self.page.mouse.click(box["x"], box["y"])
        self.cursor = (box["x"], box["y"])
        self.start_time = time.monotonic()

    def place_cursor(self, x, y):
        self.page.mouse.move(x, y)
        self.cursor = (x, y)
        self.path_log.append((x, y))

    def log(self, kind, text):
        pass

    def read(self):
        raw = self.gate.evaluate(READ_GATE_JS)
        if raw["finished"]:
            return None, raw["verdict"]
        if raw["bits"] is None or self.start_time is None:
            return None, None
        idx = int((time.monotonic() - self.start_time) * FPS)
        bits = np.frombuffer(raw["bits"].encode(), dtype=np.uint8) - ord("0")
        return CanvasFrame(idx, bits.reshape(raw["h"], raw["w"])), None


def newest_loop_session():
    items = [(s.get("created_at", 0), cid) for cid, s in main.SESSIONS.items() if cid.startswith("loop-")]
    return max(items)[1] if items else None


def run_one(context, web_port):
    page = context.new_page()
    page.goto(f"http://127.0.0.1:{web_port}/demo.html")
    page.fill("#recipient", "redteam")
    page.click("#vault-form button[type='submit']")
    gate = page.wait_for_selector("iframe#bucla-2080-gate", timeout=8000).content_frame()
    gate.wait_for_selector("#bm-choose-visual", timeout=8000)
    gate.click("#bm-choose-visual")
    gate.wait_for_function(
        "() => document.getElementById('bm-start-label').textContent.includes('ready')",
        timeout=12000,
    )
    cid = newest_loop_session()

    env = GateEnvironment(page, gate)
    agent = FrameDiffAgent()
    env.click_start()
    canvas = env.canvas_rect()
    locator, state, last = DiscLocator(), TrackingState(), -1
    deadline = time.monotonic() + main.DURATION_SEC + 25

    verdict = None
    while time.monotonic() < deadline:
        frame, done = env.read()
        if done is not None:
            verdict = done
            break
        if frame is not None and frame.index != last:
            last = frame.index
            agent._handle_frame(env, canvas, frame, locator, state)
        time.sleep(POLL_S)

    if verdict is None:
        try:
            verdict = gate.eval_on_selector("#bm-verdict", "el => el.getAttribute('data-verdict')") or "timeout"
        except Exception:
            verdict = "timeout"

    session = main.SESSIONS.get(cid)
    trace = None
    if session and session.get("positions_px") and env.path_log:
        trace = {
            "canvas": canvas,
            "path": list(env.path_log),
            "positions": session["positions_px"],
            "jumps": session["jumps"],
        }
    page.close()
    return verdict, trace


def draw_trace(trace, verdict, out_path):
    scale = 2
    width, height = main.CANVAS_W * scale, main.CANVAS_H * scale
    img = Image.new("RGB", (width, height), (20, 24, 34))
    draw = ImageDraw.Draw(img)

    circle = [(x * scale, y * scale) for x, y in trace["positions"]]
    for i in range(1, len(circle)):
        draw.line([circle[i - 1], circle[i]], fill=(74, 84, 100), width=1)

    radius = main.TARGET_RADIUS_PX * scale
    for j in trace["jumps"]:
        cx, cy = j["to_px"][0] * scale, j["to_px"][1] * scale
        draw.ellipse([cx - radius, cy - radius, cx + radius, cy + radius], outline=(214, 170, 70), width=2)

    cv = trace["canvas"]
    bot = [
        ((px - cv["x"]) / cv["w"] * main.CANVAS_W * scale, (py - cv["y"]) / cv["h"] * main.CANVAS_H * scale)
        for px, py in trace["path"]
    ]
    steps = max(1, len(bot) - 1)
    for i in range(1, len(bot)):
        hue = (1 - i / steps) * 0.33
        rgb = tuple(int(c * 255) for c in colorsys.hsv_to_rgb(hue, 0.9, 1.0))
        draw.line([bot[i - 1], bot[i]], fill=rgb, width=2)

    draw.text((6, 6), f"verdict: {verdict}", fill=(240, 240, 240))
    draw.text((6, 18), "circle=gray  jumps=amber  bot cursor=green->red", fill=(150, 156, 168))
    img.save(out_path)


def start_servers(api_port, web_port):
    server = uvicorn.Server(uvicorn.Config(main.app, host="127.0.0.1", port=api_port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()

    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

    web = ThreadingHTTPServer(("127.0.0.1", web_port), partial(Quiet, directory=str(EXT)))
    threading.Thread(target=web.serve_forever, daemon=True).start()
    for _ in range(100):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{api_port}/health", timeout=1)
            return server, web
        except OSError:
            time.sleep(0.1)
    raise RuntimeError("API did not start")


def main_cli():
    parser = argparse.ArgumentParser(description="Run the framediff bot against the real extension gate on demo.html.")
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--headed", action="store_true", help="show the browser window")
    parser.add_argument("--api-port", type=int, default=8014)
    parser.add_argument("--web-port", type=int, default=8769)
    parser.add_argument("--profile", default="dev", choices=("dev", "production"))
    parser.add_argument("--no-trace", action="store_true", help="skip saving trajectory images")
    args = parser.parse_args()

    os.environ["BUCLA_SECURITY_PROFILE"] = args.profile
    os.environ.setdefault("BUCLA_TOKEN_SECRET", "redteam-" + "z" * 40)
    server, web = start_servers(args.api_port, args.web_port)
    api = f"http://127.0.0.1:{args.api_port}"

    verdicts = []
    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            tempfile.mkdtemp(prefix="bucla_attack_"),
            channel="chromium",
            headless=not args.headed,
            args=[f"--disable-extensions-except={EXT}", f"--load-extension={EXT}"],
        )
        sw = context.service_workers[0] if context.service_workers else context.wait_for_event("serviceworker")
        for _ in range(50):
            if sw.evaluate("chrome.storage.local.get('stats').then(d => Boolean(d.stats))"):
                break
            time.sleep(0.1)
        sw.evaluate(f"chrome.storage.local.set({{apiBase: '{api}'}})")

        trace_dir = None
        if not args.no_trace:
            trace_dir = REPO / "agent_lab" / "runs" / f"{datetime.now():%Y%m%d-%H%M%S}_attack_gate"
            trace_dir.mkdir(parents=True, exist_ok=True)

        for i in range(1, args.trials + 1):
            verdict, trace = run_one(context, args.web_port)
            verdicts.append(verdict)
            line = f"trial {i}/{args.trials}: {verdict}"
            if trace_dir and trace:
                out = trace_dir / f"trial_{i:02d}_trace.png"
                draw_trace(trace, verdict, str(out))
                line += f"  trace: {out}"
            print(line)
        context.close()

    web.shutdown()
    server.should_exit = True
    counts = {v: verdicts.count(v) for v in sorted(set(verdicts))}
    human = verdicts.count("human")
    print(f"\nSUMMARY ({args.profile}): {counts}  bot pass rate (human) = {human}/{len(verdicts)}")
    if trace_dir:
        print(f"Trajectory images: {trace_dir}")


if __name__ == "__main__":
    main_cli()
