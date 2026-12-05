from __future__ import annotations

import asyncio
import base64
import json
import secrets
import sys
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from generators.audio_gen import generate_audio
from generators.image_gen import generate_image

app = FastAPI(title="Biological Mirror 2080", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

challenges: dict[str, dict[str, Any]] = {}
BOT_TRAPS = {"BOT_DOM_TRAP", "BOT_VISION_TRAP", "BOT_AUDIO_DECOY"}


class VerifyRequest(BaseModel):
    challenge_id: str
    answer: str = ""
    honeypot_triggered: bool = False
    path_efficiency: float = Field(default=1, ge=0, le=1)
    reaction_time_ms: float = Field(default=1000, ge=0)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/challenge")
def create_challenge() -> dict[str, str]:
    challenge_id = secrets.token_urlsafe(12)
    secret_code = f"{secrets.randbelow(10_000):04d}"
    challenges[challenge_id] = {"secret": secret_code}
    image_data = base64.b64encode(generate_image()).decode("ascii")
    audio_data = base64.b64encode(generate_audio(secret_code)).decode("ascii")
    return {
        "challenge_id": challenge_id,
        "image_data": f"data:image/png;base64,{image_data}",
        "audio_data": f"data:audio/wav;base64,{audio_data}",
        "visual_code": secret_code,
        "dom_trap": "BOT_DOM_TRAP",
    }


@app.post("/api/verify")
def verify(request: VerifyRequest) -> dict[str, Any]:
    challenge = challenges.get(request.challenge_id)
    if challenge is None:
        raise HTTPException(status_code=404, detail="Challenge not found or expired")

    if request.honeypot_triggered or request.answer.strip().upper() in BOT_TRAPS:
        return {"score": 0, "status": "AI_DETECTED"}

    perception_match = float(request.answer.strip() == challenge["secret"])
    trajectory_score = min(max(request.path_efficiency, 0), 1)
    reaction_time_score = max(0.0, min(1.0, 1 - request.reaction_time_ms / 10_000))
    score = round(100 * (0.5 * perception_match + 0.3 * trajectory_score + 0.2 * reaction_time_score))
    return {"score": score, "status": "VERIFIED" if score >= 75 else "REJECTED"}


@app.post("/api/attack/run")
async def run_attack() -> StreamingResponse:
    script = Path(__file__).parent / "bot" / "attacker.py"

    async def events():
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            str(script),
            "--base-url",
            "http://127.0.0.1:8000",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        assert process.stdout is not None
        while line := await process.stdout.readline():
            message = json.dumps({"log": line.decode("utf-8", errors="replace").rstrip()})
            yield f"data: {message}\n\n"
        return_code = await process.wait()
        if return_code:
            yield f"data: {json.dumps({'error': f'Attack runner exited with status {return_code}'})}\n\n"
        yield "event: done\ndata: {}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream")
