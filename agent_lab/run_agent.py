#!/usr/bin/env python3

import argparse
import base64
import io
import json
import math
import os
import random
import re
import statistics
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from string import Template
from urllib.parse import quote, urlparse

from playwright.sync_api import sync_playwright

LAB = Path(__file__).resolve().parent
ROOT = LAB.parent
SCREEN = {"x": 0, "y": 0, "width": 640, "height": 400}  # zona pe care o vede agentul
VIEWPORT = {"width": 1280, "height": 720}
FPS = 60
TOTAL_FRAMES = 300

REALTIME_BLOCK = """# Timing: REAL TIME
The animation runs in real time while you think. One of your turns usually takes 1 to 3 seconds, so you get only a handful of moves in the whole $DURATION_S seconds. Speed matters more than certainty:
- Think as little as possible. Decide and move.
- After every turn the harness automatically sends you a fresh screenshot, so do not call `screenshot` just to look. Call it only if you want a second frame within the same turn: two screenshots taken back to back are about 0.1 s apart, and you can compare them for the motion pattern.
- Recommended opening: click Start and, in the same turn, `mouse_move` to the canvas center.
- When the progress bar is full, the run is over."""

SLOWMO_BLOCK = """# Timing: SLOW MOTION (time is frozen while you think)
The animation is paused while you think. Each of your turns advances it by $STEP_MS ms ($STEP_FRAMES frames). Thinking costs you no video time, so be careful and precise.
- After every turn you receive the last $OBS_FRAMES consecutive frames, labelled with their frame numbers (60 frames = 1 s). Compare them to find the disc. Consecutive frames are one step of motion apart: the background drifts one way, the disc texture moves roughly the opposite way.
- `mouse_move` is played out as a smooth hand movement of about 0.1 to 0.4 s during the next advance.
- `wait` advances the video by its duration, capped at 1 s, without moving.
- `screenshot` and `zoom` show the current frame and do not advance time.
- The run ends at frame $TOTAL_FRAMES."""

CLAUDE_ACTIONS = """- First action: `left_click` the start button at ($START_X, $START_Y). After that, use only `mouse_move`. Do not click on the canvas, and do not drag.
- `zoom` on a candidate region shows the dots at higher magnification. It only shows the current frame, so use it sparingly.
- Do not narrate, explain or summarize. Output tool calls, not prose."""

# Pentru modele open-source (fără tool-uri de computer use): un obiect JSON pe tură.
LOCAL_ACTIONS = """- Each turn, reply with exactly one JSON object and nothing else:
  {"note": "<at most 12 words: where you think the disc is and why>", "action": "click" | "move" | "wait", "x": <number>, "y": <number>}
- First action: "click" on the start button at ($START_X, $START_Y). After that, use "move" (the cursor glides there like a hand). Do not use "wait" once the run has started."""

LOCAL_REALTIME_BLOCK = """# Timing: REAL TIME
The animation runs in real time while you think, so every turn costs video time. Decide fast. After each turn you receive a fresh screenshot.
- When the progress bar is full, the run is over."""

LOCAL_SLOWMO_BLOCK = """# Timing: SLOW MOTION (time is frozen while you think)
The animation is paused while you think. Each of your turns advances it by $STEP_MS ms ($STEP_FRAMES frames).
- Each turn you receive the last $OBS_FRAMES consecutive frames, oldest first, labelled with their frame numbers (60 frames = 1 s). Compare them to find the disc. Consecutive frames are one step of motion apart: the background drifts one way, the disc texture moves roughly the opposite way.
- A "move" is played out as a smooth hand movement of about 0.1 to 0.4 s during the next advance.
- The run ends at frame $TOTAL_FRAMES."""

# Membrii toolset-ului computer use care nu au ce căuta aici (tastatură, drag, scroll).
DISABLED_MEMBERS = (
    "type", "key", "hold_key", "scroll", "right_click", "middle_click", "double_click",
    "triple_click", "left_click_drag", "left_mouse_down", "left_mouse_up",
)
NOT_EXECUTED = "Not executed: an earlier computer action in this turn failed."


# ----------------------------------------------------------------------------- servere

def api_up(api):
    try:
        with urllib.request.urlopen(f"{api}/health", timeout=1) as r:
            return r.status == 200
    except OSError:
        return False


def ensure_api(api, duration=None):
    """Pornește serverul FastAPI dacă nu rulează deja. Întoarce procesul pornit (sau None)."""
    if api_up(api):
        if duration:
            print(f"Atenție: serverul rulează deja, deci --duration {duration} nu se aplică. Oprește-l și pornește din nou.")
        return None
    port = urlparse(api).port or 8000
    print(f"Serverul nu răspunde la {api}, îl pornesc (uvicorn pe portul {port})...")
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=ROOT / "server", stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        env={**os.environ, **({"BUCLA_DURATION_SEC": str(duration)} if duration else {})},
    )
    for _ in range(50):
        if api_up(api):
            return proc
        time.sleep(0.2)
    proc.terminate()
    sys.exit(f"Nu am putut porni serverul. Pornește-l manual: cd server && uvicorn main:app --port {port}")


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def start_static(port):
    srv = ThreadingHTTPServer(("127.0.0.1", port), partial(QuietHandler, directory=str(ROOT)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


# ----------------------------------------------------------------------------- mediul

def human_path(p0, p1):
    (x0, y0), (x1, y1) = p0, p1
    dx, dy = x1 - x0, y1 - y0
    dist = math.hypot(dx, dy)
    if dist < 3:
        return [(x1, y1)]
    n = int(min(24, max(6, 6 + dist / 10)))
    nx, ny = -dy / dist, dx / dist
    arc = random.choice((-1, 1)) * random.uniform(0.05, 0.12) * dist
    pts = []
    for i in range(1, n + 1):
        t = i / n
        s = 10 * t**3 - 15 * t**4 + 6 * t**5
        bump = math.sin(math.pi * t) * arc
        jit = 0.0 if i == n else 0.7
        pts.append((x0 + dx * s + nx * bump + random.gauss(0, jit),
                    y0 + dy * s + ny * bump + random.gauss(0, jit)))
    return pts


def clamp_xy(x, y):
    return (min(max(float(x), 0.0), SCREEN["width"] - 1.0), min(max(float(y), 0.0), SCREEN["height"] - 1.0))


def png_block(png):
    return {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                        "data": base64.standard_b64encode(png).decode()}}


class Env:
    """Pagina lab văzută prin ochii agentului. În slowmo, timpul avansează doar în end_turn()."""

    def __init__(self, page, mode, step_frames, obs_frames, out_dir):
        self.page = page
        self.slowmo = mode == "slowmo"
        self.step_frames = step_frames
        self.obs_frames = obs_frames
        self.shots_dir = out_dir / "agent_view"
        self.shots_dir.mkdir(parents=True, exist_ok=True)
        self.shot_i = 0
        self.cursor = (SCREEN["width"] / 2, SCREEN["height"] / 2)
        self.pending = []
        self.extra_frames = 0
        self.t_start = None

    # -- stare
    def state(self):
        return self.page.evaluate("window.__lab.state")

    def frame(self):
        return self.page.evaluate("window.__lab.frame")

    def total_frames(self):
        return self.page.evaluate("window.__lab.totalFrames")

    def finished(self):
        return self.state() in ("verifying", "done", "error")

    def rects(self):
        return self.page.evaluate("window.__lab.rects()")

    def log(self, kind, text):
        self.page.evaluate("e => window.__lab.log(e)", {"kind": kind, "text": text})

    def elapsed(self):
        return 0.0 if self.t_start is None else time.time() - self.t_start

    # -- percepție
    def screenshot(self, clip=None):
        png = self.page.screenshot(clip=clip or SCREEN)
        self.shot_i += 1
        (self.shots_dir / f"{self.shot_i:04d}_f{self.frame():03d}.png").write_bytes(png)
        return png

    def zoom(self, region):
        from PIL import Image

        x0, y0 = clamp_xy(region[0], region[1])
        x1, y1 = clamp_xy(region[2], region[3])
        x0, x1 = sorted((x0, x1))
        y0, y1 = sorted((y0, y1))
        w, h = max(8.0, x1 - x0), max(8.0, y1 - y0)
        png = self.page.screenshot(clip={"x": x0, "y": y0, "width": w, "height": h})
        img = Image.open(io.BytesIO(png))
        k = min(SCREEN["width"] / img.width, SCREEN["height"] / img.height)
        if k > 1:
            img = img.resize((int(img.width * k), int(img.height * k)), Image.NEAREST)
        buf = io.BytesIO()
        img.save(buf, "PNG")
        return buf.getvalue()

    # -- acțiuni
    def click(self, x, y):
        x, y = clamp_xy(x, y)
        if self.state() == "ready":
            s = self.rects()["start"]
            x, y = s["x"] + s["w"] / 2, s["y"] + s["h"] / 2
        self.pending.clear()
        self.page.mouse.move(x, y)
        self.page.mouse.click(x, y)
        self.cursor = (x, y)
        if self.t_start is None and self.state() == "running":
            self.t_start = time.time()

    def move(self, x, y):
        target = clamp_xy(x, y)
        start = self.pending[-1] if self.pending else self.cursor
        pts = human_path(start, target)
        self.cursor = target
        if self.slowmo and self.state() == "running":
            self.pending.extend(pts)  # se joacă cadru cu cadru în end_turn()
            return
        for px, py in pts:
            self.page.mouse.move(px, py)
            if not self.slowmo:
                time.sleep(1 / FPS)

    def wait(self, seconds):
        seconds = max(0.0, min(float(seconds), 1.0))
        if self.slowmo:
            self.extra_frames += round(seconds * FPS)
        else:
            time.sleep(seconds)

    # -- timp
    def _advance_one_frame(self):
        f0 = self.frame()
        for _ in range(4):
            self.page.clock.run_for(16)
            if self.state() != "running" or self.frame() != f0:
                return

    def end_turn(self, capture=True):
        """Realtime: un screenshot proaspăt. Slowmo: avansează timpul și întoarce ultimele cadre."""
        if not self.slowmo:
            return [(f"frame {self.frame()}", self.screenshot())] if capture else []
        total = max(self.step_frames + self.extra_frames, len(self.pending))
        self.extra_frames = 0
        shots = []
        for i in range(total):
            if self.state() != "running":
                break
            if self.pending:
                self.page.mouse.move(*self.pending.pop(0))
            self._advance_one_frame()
            if capture and i >= total - self.obs_frames and self.state() == "running":
                shots.append((f"frame {self.frame()}", self.screenshot()))
        self.pending.clear()
        if capture and not shots:
            shots.append((f"frame {self.frame()}", self.screenshot()))
        return shots


# ----------------------------------------------------------------------------- agenți

class StillAgent:
    """Baseline: apasă Start și nu mai mișcă mouse-ul."""
    name = "still"

    def run(self, env):
        s = env.rects()["start"]
        env.click(s["x"] + s["w"] / 2, s["y"] + s["h"] / 2)
        env.log("action", "still: click Start, apoi stă pe loc")
        while not env.finished():
            if env.slowmo:
                env.end_turn(capture=False)
            else:
                time.sleep(0.05)
        return {}


class RandomAgent:
    """Baseline: mută mouse-ul la puncte aleatoare pe canvas, fără să vadă nimic.
    Arată cât de des trece captcha-ul cineva care doar „atinge” cercul din întâmplare."""
    name = "random"

    def run(self, env):
        s = env.rects()["start"]
        c = env.rects()["canvas"]
        env.click(s["x"] + s["w"] / 2, s["y"] + s["h"] / 2)
        env.log("action", "random: click Start, apoi mișcări la întâmplare")
        while not env.finished():
            env.move(random.uniform(c["x"] + 20, c["x"] + c["w"] - 20),
                     random.uniform(c["y"] + 20, c["y"] + c["h"] - 20))
            if env.slowmo:
                env.end_turn(capture=False)
            else:
                time.sleep(0.12)
        return {}


class FrameDiffAgent:
    """Atacatorul care știe cum e făcut captcha-ul: citește pixelii canvas-ului la fiecare cadru,
    compensează mișcarea fundalului și caută zona care se schimbă altfel (cercul).
    La salt reacționează după ~200-300 ms, pe o traiectorie curbă, ca o mână."""
    name = "framediff"

    GRAB_JS = """() => {
      const c = document.getElementById('cv');
      const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
      let s = '';
      for (let i = 0; i < d.length; i += 4) s += d[i] > 100 ? '1' : '0';
      return { f: window.__lab.frame, w: c.width, h: c.height, bits: s };
    }"""
    BOX_R = 9
    JUMP_CELLS = 15

    def _diff(self, np, cur, prev, gap):
        r = min(6, math.ceil(1.3 * gap) + 1)
        best, best_m = None, 2.0
        for dy in range(-r, r + 1):
            for dx in range(-r, r + 1):
                m = np.count_nonzero(cur != np.roll(prev, (dy, dx), (0, 1)))
                if m < best_m * cur.size:
                    best, best_m = (dy, dx), m / cur.size
        return cur != np.roll(prev, best, (0, 1))

    def _locate(self, np, acc):
        r = self.BOX_R
        k = 2 * r + 1
        c = np.pad(acc.cumsum(0).cumsum(1), ((1, 0), (1, 0)))
        box = c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]
        y, x = np.unravel_index(int(np.argmax(box)), box.shape)
        return x + r, y + r

    def run(self, env):
        import numpy as np
        from collections import deque

        s = env.rects()["start"]
        env.click(s["x"] + s["w"] / 2, s["y"] + s["h"] / 2)
        env.log("action", "framediff: click Start, apoi diferență între cadre cu compensarea fundalului")
        c = env.rects()["canvas"]

        prev, prev_f, last_f = None, None, -1
        maps = deque(maxlen=3)
        target = candidate = None
        cand_n = 0
        move_at = None
        path = []
        jumps = estimates = 0

        def to_screen(gx, gy, w, h):
            return c["x"] + (gx + 0.5) * c["w"] / w, c["y"] + (gy + 0.5) * c["h"] / h

        while not env.finished():
            if env.state() != "running":
                time.sleep(0.01)
                continue
            g = env.page.evaluate(self.GRAB_JS)
            f = g["f"]
            if f != last_f:
                last_f = f
                cur = np.frombuffer(g["bits"].encode(), dtype=np.uint8).reshape(g["h"], g["w"]) - 48
                if prev is not None and 0 < f - prev_f <= 3:
                    maps.append(self._diff(np, cur, prev, f - prev_f))
                    est = self._locate(np, sum(m.astype(np.int32) for m in maps))
                    estimates += 1
                    if target is None:
                        target, move_at = est, f + 6
                    elif math.dist(est, target) > self.JUMP_CELLS:
                        if candidate is not None and math.dist(est, candidate) < 6:
                            cand_n += 1
                        else:
                            candidate, cand_n = est, 1
                        if cand_n >= 2:
                            target, candidate = candidate, None
                            maps.clear()
                            move_at = f + random.randint(11, 17)
                            jumps += 1
                            env.log("action", f"framediff: salt detectat la cadrul {f}, țintă nouă {target}")
                    else:
                        candidate = None
                        if not path and move_at is None and math.dist(est, target) > 4:
                            target = est
                            path = human_path(env.cursor, to_screen(*target, g["w"], g["h"]))
                prev, prev_f = cur, f

                if move_at is not None and f >= move_at:
                    move_at = None
                    path = human_path(env.cursor, to_screen(*target, g["w"], g["h"]))
                if path:
                    x, y = path.pop(0)
                    env.page.mouse.move(x, y)
                    env.cursor = (x, y)

            if env.slowmo:
                env._advance_one_frame()
            else:
                time.sleep(0.003)
        return {"jumps_detected": jumps, "estimates": estimates}


class LocalVLMAgent:
    """Model open-source de vedere (Qwen-VL, UI-TARS, Gemma 3...) printr-un server compatibil OpenAI:
    Ollama, LM Studio, vLLM sau llama.cpp. Fiecare tură e un apel separat (fără istoric de imagini),
    ca să rămână rapid pe CPU; modelul primește doar ultimele cadre și ultimele lui acțiuni."""

    SCHEMA = {
        "type": "object",
        "properties": {
            "note": {"type": "string"},
            "action": {"type": "string", "enum": ["click", "move", "wait"]},
            "x": {"type": "number"},
            "y": {"type": "number"},
        },
        "required": ["note", "action", "x", "y"],
        "additionalProperties": False,
    }

    def __init__(self, base_url, model, coords, max_turns, num_ctx=16384, api_key=None):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.ollama_root = self.base_url[:-3] if self.base_url.endswith(":11434/v1") else None
        self.num_ctx = num_ctx
        self.model = model
        self.coords = coords
        self.max_turns = max_turns
        self.name = f"local:{model}"
        self.system_template = None
        self.use_schema = True

    def _post(self, url, body):
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers)
        with urllib.request.urlopen(req, timeout=900) as r:
            return json.load(r)

    def _chat_ollama(self, messages):
        native = []
        for m in messages:
            if isinstance(m["content"], str):
                native.append({"role": m["role"], "content": m["content"]})
                continue
            text = "\n".join(c["text"] for c in m["content"] if c["type"] == "text")
            images = [c["image_url"]["url"].split(",", 1)[1] for c in m["content"] if c["type"] == "image_url"]
            native.append({"role": m["role"], "content": text, "images": images})
        body = {"model": self.model, "messages": native, "stream": False, "format": self.SCHEMA,
                "options": {"temperature": 0, "num_ctx": self.num_ctx, "num_predict": 300}}
        out = self._post(f"{self.ollama_root}/api/chat", body)
        return {"choices": [{"message": out.get("message") or {}}],
                "usage": {"prompt_tokens": out.get("prompt_eval_count"), "completion_tokens": out.get("eval_count")}}

    def _chat(self, messages):
        for attempt in range(3):
            try:
                return self._chat_once(messages)
            except RuntimeError as e:
                if not str(e).startswith("HTTP 429") or attempt == 2:
                    raise
                wait = 20 * (attempt + 1)
                print(f"  Limită de cereri atinsă (429), aștept {wait}s și reîncerc...")
                time.sleep(wait)

    def _chat_once(self, messages):
        try:
            if self.ollama_root:
                return self._chat_ollama(messages)
            body = {"model": self.model, "messages": messages, "temperature": 0, "max_tokens": 300}
            if self.use_schema:
                body["response_format"] = {"type": "json_schema",
                                           "json_schema": {"name": "action", "schema": self.SCHEMA}}
            return self._post(f"{self.base_url}/chat/completions", body)
        except urllib.error.HTTPError as e:
            detail = e.read()[:300].decode(errors="replace")
            if e.code == 400 and self.use_schema and not self.ollama_root and (
                    "response_format" in detail or "json_schema" in detail):
                self.use_schema = False
                return self._chat_once(messages)
            raise RuntimeError(f"HTTP {e.code}: {detail}") from e

    @staticmethod
    def _parse(text):
        m = re.search(r"\{.*\}", text or "", re.S)
        if not m:
            raise ValueError("no JSON object")
        d = json.loads(m.group(0))
        if d.get("action") not in ("click", "move", "wait"):
            raise ValueError(f"unknown action {d.get('action')!r}")
        return d

    def _to_screen(self, x, y):
        if self.coords == "norm1000":
            return x * SCREEN["width"] / 1000, y * SCREEN["height"] / 1000
        return x, y

    def _user_content(self, env, history, obs):
        state = env.state()
        coord_hint = ("x and y on a 0-1000 scale relative to the image width and height"
                      if self.coords == "norm1000" else
                      f"x and y in pixels of the {SCREEN['width']}x{SCREEN['height']} screenshot")
        lines = [
            "The run has NOT started yet: click the start button." if state == "ready"
            else f"Run in progress: frame {env.frame()}/{env.total_frames()} ({env.frame() / FPS:.2f} s).",
            f"Your cursor (red ring) is at ({env.cursor[0]:.0f}, {env.cursor[1]:.0f}).",
            "Your recent actions: " + ("; ".join(history[-4:]) if history else "none") + ".",
            f"Images below: {len(obs)} most recent frame(s), oldest first. Give {coord_hint}.",
            'Reply with one JSON object only: {"note": ..., "action": "click"|"move"|"wait", "x": ..., "y": ...}',
        ]
        content = [{"type": "text", "text": "\n".join(lines)}]
        for label, png in obs:
            content.append({"type": "text", "text": label})
            content.append({"type": "image_url", "image_url": {
                "url": "data:image/png;base64," + base64.standard_b64encode(png).decode()}})
        return content

    def run(self, env):
        stats = {"turns": 0, "latencies_s": [], "actions": [], "stop": None, "invalid_replies": 0,
                 "usage": {"input": 0, "output": 0}}
        history = []
        obs = [("current screen", env.screenshot())]
        for turn in range(1, self.max_turns + 1):
            if env.finished():
                break
            messages = [{"role": "system", "content": self.system_template},
                        {"role": "user", "content": self._user_content(env, history, obs)}]
            t0 = time.time()
            try:
                resp = self._chat(messages)
            except (OSError, RuntimeError) as e:
                env.log("error", f"server model: {e}")
                print(f"  Eroare la serverul modelului ({self.base_url}): {e}")
                if "not found" in str(e):
                    print(f"  Modelul nu e descărcat. Rulează: ollama pull {self.model}   (vezi ce ai cu: ollama list)")
                stats["stop"] = "model_server_error"
                break
            latency = time.time() - t0
            stats["turns"] = turn
            stats["latencies_s"].append(round(latency, 2))
            usage = resp.get("usage") or {}
            stats["usage"]["input"] += usage.get("prompt_tokens") or 0
            stats["usage"]["output"] += usage.get("completion_tokens") or 0
            reply = ((resp.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
            env.log("info", f"#{turn} model {latency:.1f}s · video t={env.elapsed():.1f}s · cadru {env.frame()}")

            try:
                d = self._parse(reply)
                x, y = self._to_screen(float(d.get("x", 0)), float(d.get("y", 0)))
            except (ValueError, TypeError) as e:
                stats["invalid_replies"] += 1
                env.log("error", f"răspuns invalid ({e}): {reply[:200]}")
                history.append("(your last reply was not a valid JSON action)")
                obs = env.end_turn()
                continue

            if d.get("note"):
                env.log("think", "💭 " + str(d["note"])[:200])
            act = d["action"]
            if act == "click":
                env.click(x, y)
            elif act == "move":
                env.move(x, y)
            else:
                env.wait(0.2)
            env.log("action", f"→ {act} ({x:.0f}, {y:.0f})")
            stats["actions"].append({"turn": turn, "name": act, "input": {"x": round(x, 1), "y": round(y, 1)},
                                     "frame": env.frame(), "t": round(env.elapsed(), 2)})
            history.append(f"frame {max(env.frame(), 0)}: {act} ({x:.0f}, {y:.0f})")
            obs = env.end_turn()
        else:
            stats["stop"] = "max_turns"
        stats["stop"] = stats["stop"] or "run_finished"
        return stats


class HumanAgent:
    """Joci tu în fereastra deschisă: util ca să vezi ce scor ia un om."""
    name = "human"

    def run(self, env):
        env.log("info", "E rândul tău: apasă Pornește și urmărește cercul cu mouse-ul.")
        print("  Joacă în fereastra Chromium (ai 10 minute)...")
        deadline = time.time() + 600
        while not env.finished() and time.time() < deadline:
            time.sleep(0.1)
        return {}


class ClaudeAgent:
    """Claude cu computer use (computer_toolset_20260801), acțiunile executate prin Playwright."""

    def __init__(self, model, effort, system_template, max_turns, use_fallbacks):
        import anthropic

        self.anthropic = anthropic
        self.client = anthropic.Anthropic()
        self.model = model
        self.effort = effort
        self.system_template = system_template
        self.max_turns = max_turns
        self.use_fallbacks = use_fallbacks
        self.name = model

    def _call(self, system, tools, messages):
        kwargs = dict(
            model=self.model,
            max_tokens=8000,
            system=system,
            tools=tools,
            messages=messages,
            thinking={"type": "adaptive", "display": "summarized"},
            output_config={"effort": self.effort},
            cache_control={"type": "ephemeral"},
        )
        if self.use_fallbacks:
            kwargs.update(betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        return self.client.beta.messages.create(**kwargs)

    def _execute(self, env, name, inp):
        if name == "screenshot":
            return [png_block(env.screenshot())]
        if name == "zoom":
            return [png_block(env.zoom(inp["region"]))]
        if name == "mouse_move":
            env.move(*inp["coordinate"])
            return "OK"
        if name == "left_click":
            x, y = inp.get("coordinate") or env.cursor
            env.click(x, y)
            return "OK"
        if name == "cursor_position":
            return f"X={round(env.cursor[0])}, Y={round(env.cursor[1])}"
        if name == "wait":
            env.wait(inp.get("duration", 0.2))
            return "OK"
        raise ValueError(f"Unsupported action: {name}")

    def run(self, env):
        system = self.system_template
        tools = [{"type": "computer_toolset_20260801",
                  "configs": {m: {"enabled": False} for m in DISABLED_MEMBERS}}]
        messages = [{"role": "user", "content": [
            {"type": "text", "text": "The challenge is on screen and has not started yet. Begin now."},
            png_block(env.screenshot()),
        ]}]
        stats = {"turns": 0, "latencies_s": [], "actions": [], "stop": None,
                 "usage": {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0}}

        for turn in range(1, self.max_turns + 1):
            if env.finished():
                break
            t0 = time.time()
            try:
                resp = self._call(system, tools, messages)
            except self.anthropic.APIStatusError as e:
                env.log("error", f"API {e.status_code}: {e.message}")
                stats["stop"] = f"api_error_{e.status_code}"
                print(f"  Eroare API {e.status_code}: {e.message}")
                break
            except self.anthropic.APIConnectionError as e:
                env.log("error", f"conexiune API: {e}")
                stats["stop"] = "api_connection_error"
                break
            except TypeError as e:
                if "authentication" in str(e):
                    raise SystemExit("Nu găsesc credențiale Anthropic. Rulează `ant auth login` "
                                     "sau setează ANTHROPIC_API_KEY, apoi încearcă din nou.") from e
                raise
            latency = time.time() - t0
            stats["turns"] = turn
            stats["latencies_s"].append(round(latency, 2))
            u = resp.usage
            stats["usage"]["input"] += u.input_tokens or 0
            stats["usage"]["output"] += u.output_tokens or 0
            stats["usage"]["cache_read"] += getattr(u, "cache_read_input_tokens", 0) or 0
            stats["usage"]["cache_write"] += getattr(u, "cache_creation_input_tokens", 0) or 0
            messages.append({"role": "assistant", "content": resp.content})

            head = f"#{turn} model {latency:.1f}s · video t={env.elapsed():.1f}s · cadru {env.frame()}"
            env.log("info", head)
            for b in resp.content:
                if b.type == "thinking" and b.thinking:
                    env.log("think", "💭 " + b.thinking.strip()[:600])
                elif b.type == "text" and b.text.strip():
                    env.log("text", "💬 " + b.text.strip()[:600])

            if resp.stop_reason == "refusal":
                details = getattr(resp, "stop_details", None)
                env.log("error", f"Modelul a refuzat: {details}")
                stats["stop"] = "refusal"
                print(f"  Modelul a refuzat ({details}).")
                break

            tool_uses = [b for b in resp.content if b.type == "tool_use"]
            if not tool_uses:
                if env.finished() or resp.stop_reason == "max_tokens":
                    stats["stop"] = resp.stop_reason
                    break
                obs = env.end_turn()
                content = [{"type": "text", "text": f"[harness] The run is still going ({env.frame()}/{env.total_frames()} frames). Keep tracking."}]
                for label, png in obs:
                    content += [{"type": "text", "text": label}, png_block(png)]
                messages.append({"role": "user", "content": content})
                continue

            results, failed = [], False
            for b in tool_uses:
                res = {"type": "tool_result", "tool_use_id": b.id, "toolset_name": "computer"}
                if failed:
                    res["content"], res["is_error"] = NOT_EXECUTED, True
                else:
                    try:
                        res["content"] = self._execute(env, b.name, b.input)
                        env.log("action", f"→ {b.name} {json.dumps(b.input)}")
                        stats["actions"].append({"turn": turn, "name": b.name, "input": b.input,
                                                 "frame": env.frame(), "t": round(env.elapsed(), 2)})
                    except Exception as err:  # noqa: BLE001 - se raportează modelului ca eroare de tool
                        res["content"], res["is_error"], failed = f"Error: {err}", True, True
                        env.log("error", f"{b.name}: {err}")
                results.append(res)

            obs = env.end_turn()
            if env.finished():
                break
            last = results[-1]
            if isinstance(last["content"], str):
                last["content"] = [{"type": "text", "text": last["content"]}]
            for label, png in obs:
                last["content"] += [{"type": "text", "text": label}, png_block(png)]
            messages.append({"role": "user", "content": results})
        else:
            stats["stop"] = "max_turns"

        stats["stop"] = stats["stop"] or "run_finished"
        return stats


# ----------------------------------------------------------------------------- rulare

def poll(fn, timeout, interval=0.05):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(interval)
    return None


def build_system_prompt(template, rects, args, total_frames=300):
    k = total_frames / 300
    c, s = rects["canvas"], rects["start"]
    slowmo = args.mode == "slowmo"
    if args.agent == "local":
        actions, mode_block = LOCAL_ACTIONS, (LOCAL_SLOWMO_BLOCK if slowmo else LOCAL_REALTIME_BLOCK)
    else:
        actions, mode_block = CLAUDE_ACTIONS, (SLOWMO_BLOCK if slowmo else REALTIME_BLOCK)
    # Întâi inserăm blocurile, apoi completăm toate valorile (și pe cele din blocuri).
    template = Template(template).safe_substitute(ACTIONS=actions, MODE_BLOCK=mode_block)
    return Template(template).safe_substitute(
        STEP_MS=round(args.step_frames * 1000 / FPS), STEP_FRAMES=args.step_frames, OBS_FRAMES=args.obs_frames,
        TOTAL_FRAMES=total_frames, DURATION_S=f"{total_frames / FPS:g}",
        J1A=f"{1.4 * k:.1f}", J1B=f"{2.0 * k:.1f}", J2A=f"{3.0 * k:.1f}", J2B=f"{3.6 * k:.1f}",
        SCREEN_W=SCREEN["width"], SCREEN_H=SCREEN["height"],
        CANVAS_W=round(c["w"]), CANVAS_H=round(c["h"]),
        CANVAS_X0=round(c["x"]), CANVAS_X1=round(c["x"] + c["w"]),
        CANVAS_Y0=round(c["y"]), CANVAS_Y1=round(c["y"] + c["h"]),
        CANVAS_CX=round(c["x"] + c["w"] / 2), CANVAS_CY=round(c["y"] + c["h"] / 2),
        START_X=round(s["x"] + s["w"] / 2), START_Y=round(s["y"] + s["h"] / 2),
    )


def summarize(result):
    if not result:
        return {"verdict": "not_started", "score": None}
    curve = [p for p in result.get("curve", []) if p.get("dist_px") is not None]
    m = result.get("metrics", {})
    return {
        "verdict": result.get("verdict"),
        "score": result.get("score"),
        "acquired": m.get("acquired"),
        "total_jumps": m.get("total_jumps", 2),
        "taus_ms": m.get("taus_ms"),
        # % din timp în care cursorul a fost la <= 55 px de centrul țintei (zona verde din grafic)
        "on_target_pct": round(100 * sum(p["dist_px"] <= 55 for p in curve) / len(curve), 1) if curve else 0.0,
        "mean_dist_px": round(statistics.mean(p["dist_px"] for p in curve), 1) if curve else None,
    }


def make_agent_view_gif(src_dir, dest, ms_per_image=400):
    from PIL import Image, ImageDraw

    files = sorted(src_dir.glob("*.png"))
    if not files:
        return
    frames = []
    for f in files:
        img = Image.open(f).convert("RGB")
        ImageDraw.Draw(img).text((6, 4), f.stem, fill=(255, 59, 92))
        frames.append(img)
    frames[0].save(dest, save_all=True, append_images=frames[1:], duration=ms_per_image, loop=0)


def run_trial(browser, args, agent, trial_dir, lab_url, system_template):
    ctx = browser.new_context(viewport=VIEWPORT, record_video_dir=str(trial_dir), record_video_size=VIEWPORT)
    page = ctx.new_page()
    if args.mode == "slowmo":
        page.clock.install()
    page.goto(lab_url)
    state = poll(lambda: page.evaluate("window.__lab && ['ready','error'].includes(window.__lab.state) && window.__lab.state"), 20)
    if state != "ready":
        err = page.evaluate("window.__lab && window.__lab.error")
        ctx.close()
        raise RuntimeError(f"Pagina lab nu s-a încărcat: {err or state}")
    if args.mode == "slowmo":
        page.clock.pause_at(page.evaluate("Date.now()") + 1000)

    env = Env(page, args.mode, args.step_frames, args.obs_frames, trial_dir)
    page.evaluate("t => window.__lab.setMeta(t)",
                  f"agent: {agent.name} · mod: {args.mode}"
                  + (f" · effort: {args.effort}" if args.agent == "claude" else "")
                  + (f" · pas: {args.step_frames} cadre" if args.mode == "slowmo" else ""))
    if args.agent in ("claude", "local"):
        agent.system_template = build_system_prompt(system_template, env.rects(), args, env.total_frames())
        (trial_dir / "system_prompt.txt").write_text(agent.system_template)

    stats = agent.run(env)

    # Lăsăm run-ul să se termine (în slowmo pornim ceasul normal) și așteptăm verdictul.
    if env.state() == "running":
        if args.mode == "slowmo":
            page.clock.resume()
        env.log("info", "agentul s-a oprit; aștept finalul run-ului")
    if env.state() != "ready":
        poll(lambda: env.state() in ("done", "error"), 30)
    result = page.evaluate("window.__lab.result")
    summary = summarize(result)
    env.log("info", f"REZULTAT: {json.dumps(summary, ensure_ascii=False)}")
    time.sleep(args.linger)
    video = page.video
    ctx.close()
    if video:
        Path(video.path()).rename(trial_dir / "video.webm")
    make_agent_view_gif(trial_dir / "agent_view", trial_dir / "agent_view.gif")
    out = {"agent": agent.name, "mode": args.mode, "summary": summary, "agent_stats": stats, "server_result": result}
    (trial_dir / "result.json").write_text(json.dumps(out, indent=2, ensure_ascii=False))
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--agent", choices=("claude", "local", "still", "random", "framediff", "human"), default="claude")
    p.add_argument("--mode", choices=("realtime", "slowmo"), default="realtime",
                   help="realtime = ca în realitate; slowmo = video-ul stă pe loc cât gândește agentul")
    p.add_argument("--trials", type=int, default=1)
    p.add_argument("--model", default="claude-opus-5-5")
    p.add_argument("--effort", choices=("low", "medium", "high", "xhigh", "max"),
                   help="implicit: low în realtime, medium în slowmo")
    p.add_argument("--step-frames", type=int, default=10, help="slowmo: cadre avansate pe tură (10 = 167 ms)")
    p.add_argument("--obs-frames", type=int, default=3, help="slowmo: câte cadre consecutive primește agentul pe tură")
    p.add_argument("--max-turns", type=int, help="implicit: 15 în realtime, 80 în slowmo")
    p.add_argument("--local-model", default="qwen2.5vl:7b", help="local: numele modelului din Ollama/LM Studio/vLLM")
    p.add_argument("--local-url", default="http://127.0.0.1:11434/v1", help="local: server compatibil OpenAI (implicit Ollama)")
    p.add_argument("--api-key-env", help="local: variabila de mediu cu cheia API (ex. GEMINI_API_KEY, OPENROUTER_API_KEY)")
    p.add_argument("--num-ctx", type=int, default=16384, help="local (Ollama): mărimea contextului modelului")
    p.add_argument("--coords", choices=("pixels", "norm1000"), default="pixels",
                   help="local: cum dă modelul coordonatele (Qwen3-VL folosește norm1000)")
    p.add_argument("--no-fallbacks", action="store_true", help="dezactivează fallback-ul server-side la refuz")
    p.add_argument("--duration", type=float, help="durata captcha-ului în secunde (implicit 5); salturile se întind proporțional")
    p.add_argument("--api", default="http://127.0.0.1:8000")
    p.add_argument("--port", type=int, default=8765, help="portul paginii lab")
    p.add_argument("--headless", action="store_true", help="fără fereastră (implicit e vizibilă)")
    p.add_argument("--linger", type=float, default=3.0, help="secunde în care rămâne fereastra deschisă la final")
    p.add_argument("--serve-only", action="store_true", help="doar servește pagina lab (pt. agenți externi)")
    args = p.parse_args()
    if args.agent == "human":
        args.mode = "realtime"
    args.effort = args.effort or ("medium" if args.mode == "slowmo" else "low")
    args.max_turns = args.max_turns or (80 if args.mode == "slowmo" else 15)

    api = args.api.rstrip("/")
    api_proc = ensure_api(api, args.duration)
    start_static(args.port)
    lab_url = f"http://127.0.0.1:{args.port}/agent_lab/lab.html?api={quote(api, safe='')}"

    try:
        if args.serve_only:
            print(f"Pagina lab (cu panou observator):  {lab_url}")
            print(f"Pentru agenți externi (fără panou): {lab_url}&observer=0")
            print("Ctrl+C ca să oprești.")
            while True:
                time.sleep(3600)

        if args.agent == "claude":
            agent = ClaudeAgent(args.model, args.effort, None, args.max_turns, not args.no_fallbacks)
        elif args.agent == "local":
            api_key = None
            if args.api_key_env:
                api_key = os.environ.get(args.api_key_env)
                if not api_key:
                    sys.exit(f"Variabila {args.api_key_env} nu e setată. Rulează: export {args.api_key_env}=cheia_ta")
            agent = LocalVLMAgent(args.local_url, args.local_model, args.coords, args.max_turns, args.num_ctx, api_key)
            if args.mode == "realtime":
                print("Atenție: un model local pe CPU răspunde de obicei în zeci de secunde, deci în realtime "
                      "run-ul de câteva secunde se termină înainte de primul pas. Pentru percepție, folosește --mode slowmo.")
        elif args.agent == "still":
            agent = StillAgent()
        elif args.agent == "random":
            agent = RandomAgent()
        elif args.agent == "framediff":
            agent = FrameDiffAgent()
        else:
            agent = HumanAgent()
        system_template = (LAB / "system_prompt.md").read_text()

        run_dir = LAB / "runs" / f"{datetime.now():%Y%m%d-%H%M%S}_{args.agent}_{args.mode}"
        rows = []
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=args.headless)
            for i in range(1, args.trials + 1):
                trial_dir = run_dir / f"trial_{i:02d}"
                trial_dir.mkdir(parents=True, exist_ok=True)
                print(f"Trial {i}/{args.trials} ({agent.name}, {args.mode})...")
                out = run_trial(browser, args, agent, trial_dir, lab_url, system_template)
                s, st = out["summary"], out["agent_stats"]
                lat = st.get("latencies_s") or []
                line = (f"  verdict={s['verdict']} scor={s['score']} salturi prinse={s.get('acquired')}/{s.get('total_jumps')} "
                        f"pe țintă={s.get('on_target_pct')}% dist. medie={s.get('mean_dist_px')}px"
                        if s["verdict"] != "not_started" else "  agentul nu a apăsat Start (run nepornit)")
                print(line + (f" · ture={st['turns']} latență medie={statistics.mean(lat):.1f}s stop={st['stop']}" if lat else ""))
                rows.append(out)
            browser.close()

        verdicts = [r["summary"]["verdict"] for r in rows]
        scores = [r["summary"]["score"] for r in rows if r["summary"]["score"] is not None]
        on_target = [r["summary"]["on_target_pct"] for r in rows if r["summary"].get("on_target_pct") is not None]
        agg = {
            "agent": agent.name, "mode": args.mode, "trials": len(rows),
            "verdicts": {v: verdicts.count(v) for v in sorted(set(verdicts))},
            "pass_rate_human": round(verdicts.count("human") / len(rows), 3) if rows else 0,
            "mean_score": round(statistics.mean(scores), 1) if scores else None,
            "mean_on_target_pct": round(statistics.mean(on_target), 1) if on_target else None,
        }
        (run_dir / "summary.json").write_text(json.dumps(agg, indent=2, ensure_ascii=False))
        print("\nREZUMAT:", json.dumps(agg, ensure_ascii=False))
        print(f"Detalii, screenshot-urile agentului și video: {run_dir}")
    except KeyboardInterrupt:
        pass
    finally:
        if api_proc:
            api_proc.terminate()


if __name__ == "__main__":
    main()
