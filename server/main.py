import asyncio
import base64
import math
import os
import struct
import sys
import time
import uuid
from pathlib import Path
from typing import List, Literal, Optional

import numpy as np
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from audio_engine.audio_server import router as audio_router

app = FastAPI(title="Bucla 2080 — Biological Loop Verification Server")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(audio_router)
# Parametrii grilei kinematogramei (140x80 celule * 3px = 420x240 canvas)
GRID_W = 140
GRID_H = 80
SCALE = 3
CANVAS_W = GRID_W * SCALE
CANVAS_H = GRID_H * SCALE
FPS = 60
DURATION_SEC = float(os.environ.get("BUCLA_DURATION_SEC", "5"))
TIME_SCALE = DURATION_SEC / 5.0
TOTAL_FRAMES = int(round(DURATION_SEC * FPS))
TARGET_RADIUS_GRID = 13  # 39 px pe canvas — vizibil imediat, fără oboseală vizuală
TARGET_RADIUS_PX = TARGET_RADIUS_GRID * SCALE
SESSION_TTL_SEC = 900
DRIFT_SPEED_RANGE = (0.6, 1.2)
REL_SPEED_RANGE = (1.3, 2.0)
BG_REFRESH = float(os.environ.get("BUCLA_BG_REFRESH", "0.05"))
BG_JITTER = float(os.environ.get("BUCLA_BG_JITTER", "0"))
FLIP_NOISE = float(os.environ.get("BUCLA_FLIP_NOISE", "0.05"))
STREAM_LEAD_FRAMES = 3
STREAM_START_TIMEOUT_SEC = SESSION_TTL_SEC

# Stocare sesiuni în RAM (coordonatele NU părăsesc niciodată serverul)
SESSIONS: dict = {}


class ChallengeRequest(BaseModel):
    mode: Literal["standard", "accessible"] = "standard"


class PointerSample(BaseModel):
    f: int
    x: float
    y: float


class EnvInfo(BaseModel):
    webdriver: bool = False
    touch: bool = False


class VerifyRequest(BaseModel):
    challenge_id: str
    mode: Literal["standard", "accessible"] = "standard"
    samples: List[PointerSample] = []
    key_frames: List[int] = []
    env: EnvInfo = EnvInfo()


def _cleanup_expired() -> None:
    now = time.time()
    expired = [cid for cid, s in SESSIONS.items() if now - s["created_at"] > SESSION_TTL_SEC]
    for cid in expired:
        SESSIONS.pop(cid, None)


def _pick_jump_point(rng: np.random.Generator, prev_x: int, prev_y: int) -> tuple[int, int]:
    margin_x = TARGET_RADIUS_GRID + 8
    margin_y = TARGET_RADIUS_GRID + 7
    for _ in range(60):
        nx = int(rng.integers(margin_x, GRID_W - margin_x))
        ny = int(rng.integers(margin_y, GRID_H - margin_y))
        dist = math.hypot(nx - prev_x, ny - prev_y)
        if 38 <= dist <= 62:
            return nx, ny
    # Fallback garantat în cadranul opus
    nx = GRID_W - margin_x - 4 if prev_x < GRID_W // 2 else margin_x + 4
    ny = GRID_H - margin_y - 4 if prev_y < GRID_H // 2 else margin_y + 4
    return nx, ny


def _drift_offsets(rng: np.random.Generator, speed_range, angle: float) -> np.ndarray:
    omega = rng.uniform(-0.04, 0.04)
    speed = rng.uniform(*speed_range)
    pos = np.zeros(2)
    offsets = np.empty((TOTAL_FRAMES, 2), dtype=np.int64)
    for k in range(TOTAL_FRAMES):
        offsets[k] = np.round(pos)
        omega = float(np.clip(omega + rng.normal(0, 0.006), -0.08, 0.08))
        angle += omega
        speed = float(np.clip(speed + rng.normal(0, 0.04), *speed_range))
        pos += speed * np.array([math.cos(angle), math.sin(angle)])
    return offsets


def _generate_loop_stimuli():
    rng = np.random.default_rng()

    x0 = int(rng.integers(GRID_W // 2 - 14, GRID_W // 2 + 15))
    y0 = int(rng.integers(GRID_H // 2 - 8, GRID_H // 2 + 9))

    f1 = int(rng.integers(int(85 * TIME_SCALE), int(118 * TIME_SCALE)))
    f2 = int(rng.integers(int(180 * TIME_SCALE), int(215 * TIME_SCALE)))
    x1, y1 = _pick_jump_point(rng, x0, y0)
    x2, y2 = _pick_jump_point(rng, x1, y1)

    yy, xx = np.indices((GRID_H, GRID_W))
    r2 = TARGET_RADIUS_GRID * TARGET_RADIUS_GRID
    masks = [(xx - cx) ** 2 + (yy - cy) ** 2 <= r2 for cx, cy in ((x0, y0), (x1, y1), (x2, y2))]

    bg_angle = rng.uniform(0, 2 * math.pi)
    rel_angle = bg_angle + math.pi + rng.uniform(-math.pi / 3, math.pi / 3)
    offsets = _drift_offsets(rng, DRIFT_SPEED_RANGE, bg_angle)
    fg_offsets = offsets + _drift_offsets(rng, REL_SPEED_RANGE, rel_angle)
    fg_noise = rng.integers(0, 2, size=(GRID_H, GRID_W), dtype=np.uint8)
    bg = rng.integers(0, 2, size=(GRID_H, GRID_W), dtype=np.uint8)

    frames: List[bytes] = []
    positions_px = []
    for k in range(TOTAL_FRAMES):
        if k < f1:
            mask, (cx, cy) = masks[0], (x0, y0)
        elif k < f2:
            mask, (cx, cy) = masks[1], (x1, y1)
        else:
            mask, (cx, cy) = masks[2], (x2, y2)
        positions_px.append((cx * SCALE, cy * SCALE))

        if k > 0:
            dx, dy = offsets[k] - offsets[k - 1]
            jittered = rng.random((GRID_H, GRID_W)) < BG_JITTER
            jx = np.where(jittered, rng.integers(-1, 2, size=(GRID_H, GRID_W)), 0)
            jy = np.where(jittered, rng.integers(-1, 2, size=(GRID_H, GRID_W)), 0)
            bg = bg[(yy - dy - jy) % GRID_H, (xx - dx - jx) % GRID_W]
            refresh = rng.random((GRID_H, GRID_W)) < BG_REFRESH
            bg = np.where(refresh, rng.integers(0, 2, size=(GRID_H, GRID_W), dtype=np.uint8), bg)

        fg = np.roll(fg_noise, shift=(int(fg_offsets[k][1]), int(fg_offsets[k][0])), axis=(0, 1))
        frame = np.where(mask, fg, bg)
        frame ^= (rng.random((GRID_H, GRID_W)) < FLIP_NOISE).astype(np.uint8)
        frames.append(np.packbits(frame.reshape(-1)).tobytes())

    jumps = [
        {"frame": f1, "from_px": (x0 * SCALE, y0 * SCALE), "to_px": (x1 * SCALE, y1 * SCALE)},
        {"frame": f2, "from_px": (x1 * SCALE, y1 * SCALE), "to_px": (x2 * SCALE, y2 * SCALE)},
    ]
    return frames, jumps, positions_px


@app.get("/health")
def health():
    return {"status": "ok", "engine": "bucla-2080"}


@app.post("/api/loop/challenge")
def create_challenge(req: ChallengeRequest):
    _cleanup_expired()
    cid = f"loop-{uuid.uuid4().hex[:12]}"
    frames, jumps, positions_px = _generate_loop_stimuli()

    SESSIONS[cid] = {
        "created_at": time.time(),
        "mode": req.mode,
        "jumps": jumps,
        "positions_px": positions_px,
        "frames": frames,
        "stream_state": "idle",
        "used": False,
    }

    return {
        "challenge_id": cid,
        "mode": req.mode,
        "grid_w": GRID_W,
        "grid_h": GRID_H,
        "scale": SCALE,
        "fps": FPS,
        "frame_count": TOTAL_FRAMES,
        "first_frame_b64": base64.b64encode(frames[0]).decode("ascii"),
        "stream_path": f"/api/loop/stream/{cid}",
        "stream_lead_frames": STREAM_LEAD_FRAMES,
    }


@app.websocket("/api/loop/stream/{cid}")
async def stream_loop(ws: WebSocket, cid: str):
    await ws.accept()
    session = SESSIONS.get(cid)
    if not session or session["used"] or session["stream_state"] != "idle":
        await ws.close(code=4404)
        return
    session["stream_state"] = "connected"
    try:
        msg = await asyncio.wait_for(ws.receive_json(), timeout=STREAM_START_TIMEOUT_SEC)
        if msg.get("type") != "start":
            await ws.close(code=4400)
            return
        session["stream_state"] = "streaming"
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        for k, payload in enumerate(session["frames"]):
            delay = t0 + (k - STREAM_LEAD_FRAMES) / FPS - loop.time()
            if delay > 0:
                await asyncio.sleep(delay)
            await ws.send_bytes(struct.pack(">H", k) + payload)
        session["stream_state"] = "done"
        await ws.close()
    except (WebSocketDisconnect, asyncio.TimeoutError):
        if session["stream_state"] != "done":
            session["stream_state"] = "aborted"


def _sigmoid_score(log_odds: float) -> int:
    return int(round(100.0 / (1.0 + math.exp(-log_odds))))


def _run_signature(by_frame: dict, per_frame: dict) -> Optional[dict]:
    if not by_frame:
        return None
    f0 = min(by_frame)
    pts, last = [], by_frame[f0]
    for f in range(f0, TOTAL_FRAMES):
        last = by_frame.get(f, last)
        pts.append(last)
    if len(pts) < 60:
        return None
    xy = np.array(pts, dtype=float)
    spd = np.hypot(*np.diff(xy, axis=0).T)
    still = spd == 0

    longest, run = 0, 0
    for st in still:
        run = run + 1 if st else 0
        longest = max(longest, run)

    segments, i = [], 0
    while i < len(spd):
        if still[i]:
            i += 1
            continue
        j = i
        quiet = 0
        while j < len(spd) and quiet < 3:
            quiet = quiet + 1 if still[j] else 0
            j += 1
        segments.append(spd[i:j - quiet])
        i = j
    long_segs = [g for g in segments if len(g) >= 8]
    clean = 0
    for g in long_segs:
        pk = int(np.argmax(g))
        ratio = pk / (len(g) - 1)
        rise_ok = np.all(np.diff(g[: pk + 1]) >= -0.35 * g[pk])
        fall_ok = np.all(np.diff(g[pk:]) <= 0.35 * g[pk])
        if rise_ok and fall_ok and 0.38 <= ratio <= 0.62:
            clean += 1

    moving_frames = [f0 + k + 1 for k in np.nonzero(~still)[0]]
    rates = [per_frame.get(f, 0) for f in moving_frames]
    return {
        "still_frac": round(float(still.mean()), 2),
        "longest_still_frames": longest,
        "segments": len(long_segs),
        "clean_segments": clean,
        "max_events_per_frame": max(rates) if rates else None,
    }


def _synthetic_indicators(sig: Optional[dict]) -> List[str]:
    if not sig:
        return []
    found = []
    if sig["clean_segments"] >= 2:
        found.append("Mișcări de tip minimum-jerk perfecte: un singur vârf de viteză la mijloc, fără corecții.")
    if sig["max_events_per_frame"] is not None and sig["max_events_per_frame"] <= 2:
        found.append("Un singur eveniment de mouse pe cadru în timpul mișcării (un mouse real raportează la 125–1000 Hz).")
    return found


def _evaluate_standard(session: dict, samples: List[PointerSample], env: EnvInfo) -> dict:
    positions = session["positions_px"]
    jumps = session["jumps"]
    reasons: List[str] = []
    log_odds = 0.0

    # Indexăm eșantioanele după cadru (cel mai recent punct pentru fiecare cadru)
    by_frame: dict[int, tuple[float, float]] = {}
    per_frame: dict[int, int] = {}
    for s in samples:
        if 0 <= s.f < TOTAL_FRAMES:
            by_frame[s.f] = (s.x, s.y)
            per_frame[s.f] = per_frame.get(s.f, 0) + 1

    # Construim curba distanței față de țintă pentru graficul de la final (la fiecare 3 cadre)
    curve = []
    last_pt: Optional[tuple[float, float]] = None
    jump_frames = {j["frame"] for j in jumps}
    for f in range(TOTAL_FRAMES):
        if f in by_frame:
            last_pt = by_frame[f]
        if f % 3 == 0 or f in jump_frames:
            tx, ty = positions[f]
            dist = round(math.hypot(last_pt[0] - tx, last_pt[1] - ty), 1) if last_pt else None
            curve.append({
                "t_ms": round(f * 1000 / FPS),
                "dist_px": dist,
                "jump": f in jump_frames,
            })

    if len(by_frame) < 20:
        return {
            "verdict": "bot",
            "score": 4,
            "reasons": ["Nu a fost detectată urmărirea continuă a nucleului în mișcare."],
            "metrics": {"taus_ms": [], "acquired": 0},
            "curve": curve,
        }

    # Verificăm dacă utilizatorul a prins măcar poziția inițială înainte de primul salt
    init_hits = 0
    f1 = jumps[0]["frame"]
    for f in range(max(0, f1 - 35), f1):
        if f in by_frame:
            tx, ty = positions[f]
            if math.hypot(by_frame[f][0] - tx, by_frame[f][1] - ty) <= TARGET_RADIUS_PX + 24:
                init_hits += 1

    if init_hits >= 5:
        log_odds += 0.8
    else:
        log_odds -= 0.8
        reasons.append("Nucleul inițial nu a fost stabilizat clar înainte de primul salt.")

    taus: List[int] = []
    acquired_count = 0
    subhuman_flag = False
    robotic_line_count = 0
    constant_speed_count = 0
    natural_motion_count = 0

    for idx, jmp in enumerate(jumps):
        jf = jmp["frame"]
        next_limit = jumps[idx + 1]["frame"] if idx + 1 < len(jumps) else TOTAL_FRAMES
        to_x, to_y = jmp["to_px"]

        # Poziția cursorului chiar înainte de salt
        start_pt = None
        for back in range(jf, max(-1, jf - 10), -1):
            if back in by_frame:
                start_pt = by_frame[back]
                break
        if start_pt is None:
            continue

        dx = to_x - start_pt[0]
        dy = to_y - start_pt[1]
        total_dist = math.hypot(dx, dy)
        if total_dist < 20:
            continue
        ux, uy = dx / total_dist, dy / total_dist

        # Căutăm momentul reacției (deplasare >= 10 px spre noua țintă) și recucerirea țintei
        react_frame = None
        acquire_frame = None
        traj = []

        for f in range(jf, min(next_limit, jf + int(1.35 * FPS * TIME_SCALE))):
            if f not in by_frame:
                continue
            px, py = by_frame[f]
            proj = (px - start_pt[0]) * ux + (py - start_pt[1]) * uy
            if react_frame is None and proj >= 10.0:
                react_frame = f
            if react_frame is not None and acquire_frame is None:
                traj.append((f, px, py))
                if math.hypot(px - to_x, py - to_y) <= TARGET_RADIUS_PX + 18:
                    acquire_frame = f
                    break

        if acquire_frame is None or react_frame is None:
            log_odds -= 2.2
            reasons.append(f"Saltul #{idx + 1} nu a fost urmărit în timp util.")
            continue

        acquired_count += 1
        tau_ms = round((react_frame - jf) * 1000.0 / FPS)
        taus.append(tau_ms)

        # 1. Timp de reacție (fereastră umană largă: 150–700 ms; sub 100 ms = imposibil biologic)
        if tau_ms < 100:
            subhuman_flag = True
            log_odds -= 4.5
            reasons.append(f"Salt #{idx + 1}: reacție non-umană ({tau_ms} ms < 100 ms).")
        elif 150 <= tau_ms <= 700:
            log_odds += 1.6
            reasons.append(f"Salt #{idx + 1}: latență cauzală umană ({tau_ms} ms).")
        elif 100 <= tau_ms < 150:
            log_odds -= 0.8
            reasons.append(f"Salt #{idx + 1}: reacție la limită inferioară ({tau_ms} ms).")
        else:
            log_odds += 0.2
            reasons.append(f"Salt #{idx + 1}: reacție lentă ({tau_ms} ms).")

        # 2. Analiza traiectoriei (linie perfect dreaptă & viteză constantă = bot)
        if len(traj) >= 4:
            p0 = traj[0]
            p_end = traj[-1]
            direct = math.hypot(p_end[1] - p0[1], p_end[2] - p0[2])
            path_len = 0.0
            max_lat = 0.0
            speeds = []

            for i in range(1, len(traj)):
                f_prev, x_prev, y_prev = traj[i - 1]
                f_cur, x_cur, y_cur = traj[i]
                seg = math.hypot(x_cur - x_prev, y_cur - y_prev)
                path_len += seg
                dt_f = max(1, f_cur - f_prev)
                speeds.append(seg / dt_f)
                lat = abs((x_cur - p0[1]) * -uy + (y_cur - p0[2]) * ux)
                if lat > max_lat:
                    max_lat = lat

            straightness = direct / path_len if path_len > 1 else 1.0
            mean_spd = sum(speeds) / len(speeds) if speeds else 0.0
            spd_cv = (
                math.sqrt(sum((v - mean_spd) ** 2 for v in speeds) / len(speeds)) / mean_spd
                if mean_spd > 0.1
                else 0.0
            )

            if direct > 45 and straightness > 0.996 and max_lat < 2.2:
                robotic_line_count += 1
                log_odds -= 2.4
                reasons.append(f"Salt #{idx + 1}: traiectorie sintetică liniară ({straightness * 100:.2f}%).")
            elif spd_cv < 0.14 and len(speeds) >= 5:
                constant_speed_count += 1
                log_odds -= 1.8
                reasons.append(f"Salt #{idx + 1}: profil de viteză constant (CV = {spd_cv:.2f}).")
            else:
                natural_motion_count += 1
                log_odds += 0.7
        elif len(traj) <= 2:
            # Teleportare direct pe noua țintă în 1-2 cadre
            robotic_line_count += 1
            log_odds -= 2.8
            reasons.append(f"Salt #{idx + 1}: teleportare instantanee a cursorului ({len(traj)} cadre).")

    if acquired_count == 0:
        return {
            "verdict": "bot",
            "score": 5,
            "reasons": ["Ținta în mișcare nu a fost percepută sau urmărită."],
            "metrics": {"taus_ms": taus, "acquired": 0},
            "curve": curve,
        }

    signature = _run_signature(by_frame, per_frame)
    synthetic = _synthetic_indicators(signature)
    if len(synthetic) >= 2:
        subhuman_flag = True
        log_odds -= 4.0
        reasons.extend(synthetic)
    elif synthetic:
        log_odds -= 1.2
        reasons.extend(synthetic)

    if natural_motion_count >= 1 and robotic_line_count == 0 and constant_speed_count == 0 and not synthetic:
        reasons.append("Dinamică naturală a mâinii (accelerație/decelerație și micro-corecții).")

    if env.webdriver:
        log_odds -= 1.2
        reasons.append("Flag de automatizare browser detectat (webdriver).")

    if subhuman_flag:
        score = min(12, _sigmoid_score(log_odds))
        verdict = "bot"
    else:
        score = _sigmoid_score(log_odds)
        if acquired_count == len(jumps) and score >= 70:
            verdict = "human"
        elif score >= 40:
            verdict = "retry"
        else:
            verdict = "bot"

    return {
        "verdict": verdict,
        "score": score,
        "reasons": reasons,
        "metrics": {
            "taus_ms": taus,
            "avg_tau_ms": round(sum(taus) / len(taus)) if taus else None,
            "acquired": acquired_count,
            "total_jumps": len(jumps),
            "motion": signature,
        },
        "curve": curve,
    }


def _evaluate_accessible(session: dict, key_frames: List[int], env: EnvInfo) -> dict:
    jumps = session["jumps"]
    reasons: List[str] = []
    log_odds = 0.0

    # Filtrăm apăsările prea apropiate (debounce 150ms)
    cleaned: List[int] = []
    for kf in sorted(key_frames):
        if 0 <= kf < TOTAL_FRAMES and (not cleaned or kf - cleaned[-1] >= 9):
            cleaned.append(kf)

    if len(cleaned) > 6:
        return {
            "verdict": "bot",
            "score": 6,
            "reasons": [f"Prea multe apăsări de tastă ({len(cleaned)}) — posibil spam automat."],
            "metrics": {"taus_ms": [], "acquired": 0},
            "curve": [],
        }

    taus: List[int] = []
    matched = 0
    subhuman = False

    for idx, jmp in enumerate(jumps):
        jf = jmp["frame"]
        next_limit = jumps[idx + 1]["frame"] if idx + 1 < len(jumps) else TOTAL_FRAMES
        hit = next((kf for kf in cleaned if jf <= kf < next_limit), None)
        if hit is None:
            log_odds -= 2.2
            reasons.append(f"Salt #{idx + 1}: nicio reacție pe tastă detectată.")
            continue

        tau_ms = round((hit - jf) * 1000.0 / FPS)
        taus.append(tau_ms)
        matched += 1
        if tau_ms < 100:
            subhuman = True
            log_odds -= 4.5
            reasons.append(f"Salt #{idx + 1}: reacție non-umană ({tau_ms} ms < 100 ms).")
        elif 150 <= tau_ms <= 850:
            log_odds += 1.9
            reasons.append(f"Salt #{idx + 1}: reacție perceptivă umană ({tau_ms} ms).")
        else:
            log_odds += 0.2
            reasons.append(f"Salt #{idx + 1}: reacție la limită ({tau_ms} ms).")

    if env.webdriver:
        log_odds -= 1.2
        reasons.append("Flag de automatizare browser detectat (webdriver).")

    # Curba simplificată pentru modul accesibil (salturi vs apăsări)
    jump_set = {j["frame"] for j in jumps}
    key_set = set(cleaned)
    curve = [
        {
            "t_ms": round(f * 1000 / FPS),
            "dist_px": 15.0 if f in key_set else 120.0,
            "jump": f in jump_set,
        }
        for f in range(0, TOTAL_FRAMES, 3)
    ]

    if subhuman or matched == 0:
        score = min(12, _sigmoid_score(log_odds))
        verdict = "bot"
    else:
        score = _sigmoid_score(log_odds)
        if matched == len(jumps) and score >= 70:
            verdict = "human"
        elif score >= 40:
            verdict = "retry"
        else:
            verdict = "bot"

    return {
        "verdict": verdict,
        "score": score,
        "reasons": reasons,
        "metrics": {
            "taus_ms": taus,
            "avg_tau_ms": round(sum(taus) / len(taus)) if taus else None,
            "acquired": matched,
            "total_jumps": len(jumps),
        },
        "curve": curve,
    }


@app.post("/api/loop/verify")
def verify_loop(req: VerifyRequest):
    session = SESSIONS.get(req.challenge_id)
    if not session:
        raise HTTPException(status_code=404, detail="Sesiune inexistentă sau expirată.")
    if session["used"]:
        raise HTTPException(status_code=409, detail="Sesiune deja consumată (single-use).")

    session["used"] = True
    session.pop("frames", None)

    if session["stream_state"] not in ("streaming", "done"):
        return {
            "verdict": "bot",
            "score": 3,
            "reasons": ["Stimulul nu a fost redat prin stream-ul server-side."],
            "metrics": {"taus_ms": [], "acquired": 0},
            "curve": [],
        }

    if req.mode == "accessible":
        return _evaluate_accessible(session, req.key_frames, req.env)
    return _evaluate_standard(session, req.samples, req.env)