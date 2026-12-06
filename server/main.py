import asyncio
import base64
import struct
import sys
import time
import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from audio_engine.audio_server import router as audio_router

from config import (
    BG_JITTER,
    BG_REFRESH,
    CANVAS_H,
    CANVAS_W,
    DURATION_SEC,
    FLIP_NOISE,
    FPS,
    GRID_H,
    GRID_W,
    SCALE,
    SESSION_TTL_SEC,
    STREAM_LEAD_FRAMES,
    STREAM_START_TIMEOUT_SEC,
    TARGET_RADIUS_PX,
    TOTAL_FRAMES,
)
from schemas import ChallengeRequest, EnvInfo, PointerSample, VerifyRequest
from scoring import evaluate_accessible, evaluate_standard
from sessions import SESSIONS, cleanup_expired as _cleanup_expired
from stimulus import generate_loop_stimuli

__all__ = [
    "app",
    "create_challenge",
    "verify_loop",
    "stream_loop",
    "health",
    "SESSIONS",
    "ChallengeRequest",
    "VerifyRequest",
    "PointerSample",
    "EnvInfo",
    "BG_JITTER",
    "BG_REFRESH",
    "CANVAS_H",
    "CANVAS_W",
    "DURATION_SEC",
    "FLIP_NOISE",
    "FPS",
    "GRID_H",
    "GRID_W",
    "SCALE",
    "SESSION_TTL_SEC",
    "STREAM_LEAD_FRAMES",
    "STREAM_START_TIMEOUT_SEC",
    "TARGET_RADIUS_PX",
    "TOTAL_FRAMES",
]

app = FastAPI(title="Bucla 2080")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(audio_router)


@app.get("/health")
def health():
    return {"status": "ok", "engine": "bucla-2080"}


@app.post("/api/loop/challenge")
def create_challenge(req: ChallengeRequest):
    _cleanup_expired()
    cid = f"loop-{uuid.uuid4().hex[:12]}"
    frames, jumps, positions_px = generate_loop_stimuli()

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


@app.post("/api/loop/verify")
def verify_loop(req: VerifyRequest):
    session = SESSIONS.get(req.challenge_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found or expired.")
    if session["used"]:
        raise HTTPException(status_code=409, detail="Session already used.")

    session["used"] = True
    session.pop("frames", None)

    if session["stream_state"] not in ("streaming", "done"):
        return {
            "verdict": "bot",
            "score": 3,
            "reasons": ["The animation wasn't received from the server."],
            "metrics": {"taus_ms": [], "acquired": 0},
            "curve": [],
        }

    if req.mode == "accessible":
        return evaluate_accessible(session, req.key_frames, req.env)
    return evaluate_standard(session, req.samples, req.env)


from hardening import install_hardening

install_hardening(app, sys.modules[__name__])
