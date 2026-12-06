import base64
import time
import uuid
import random
import secrets
import subprocess
from pathlib import Path
from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import unicodedata

router = APIRouter(prefix="/api/audio", tags=["Audio Challenge"])

BASE_DIR = Path(__file__).resolve().parent
SOUNDS_DIR = BASE_DIR / "sounds"
TMP_DIR = BASE_DIR / "tmp_encoded"
TMP_DIR.mkdir(exist_ok=True)

SECRET_TRANSCRIPTS = {
    "mesaj_secret1.wav": "scaun",
    "mesaj_secret2.wav": "dulap",
    "mesaj_secret3.wav": "caiet",
    "mesaj_secret4.wav": "birou",
    "mesaj_secret5.wav": "avion",
    "mesaj_secret6.wav": "borcan",
    "mesaj_secret7.wav": "tractor",
    "mesaj_secret8.wav": "telefon",
    "mesaj_secret9.wav": "monitor",
    "mesaj_secret10.wav": "canapea",
    "mesaj_secret11.wav": "robinet",
    "mesaj_secret12.wav": "semafor",
    "mesaj_secret13.wav": "buzunar",
    "mesaj_secret14.wav": "portofel",
    "mesaj_secret15.wav": "calendar",
}

AUDIO_SESSIONS: dict = {}
SESSION_TTL_SEC = 300
OCTAVE_TIMEOUT_SEC = 300


class AudioVerifyRequest(BaseModel):
    challenge_id: str
    answer: str


def _cleanup_expired() -> None:
    now = time.time()
    expired = [cid for cid, s in AUDIO_SESSIONS.items() if now - s["created_at"] > SESSION_TTL_SEC]
    for cid in expired:
        AUDIO_SESSIONS.pop(cid, None)

def _strip_accents(text: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", text)
        if not unicodedata.combining(c)
    )

def _call_octave_encode(input_wav: Path, output_wav: Path, key_seed: int) -> None:
    eval_cmd = (
        f"addpath('{BASE_DIR.as_posix()}'); "
        f"encode_audio('{input_wav.as_posix()}', '{output_wav.as_posix()}', {key_seed});"
    )
    subprocess.run(["octave", "--quiet", "--no-gui", "--eval", eval_cmd], check=True, timeout=OCTAVE_TIMEOUT_SEC)


def _call_octave_validate(user_answer: str, expected_answer: str) -> bool:
    safe_user = _strip_accents(user_answer).replace("'", "''")
    safe_exp = _strip_accents(expected_answer).replace("'", "''")
    eval_cmd = (
        f"addpath('{BASE_DIR.as_posix()}'); "
        f"res = validate_audio('{safe_user}', '{safe_exp}'); "
        f"fprintf('RESULT:%d\\n', res);"
    )
    output = subprocess.check_output(
        ["octave", "--quiet", "--no-gui", "--eval", eval_cmd],
        text=True,
        timeout=OCTAVE_TIMEOUT_SEC,
    )
    for line in output.splitlines():
        if line.startswith("RESULT:"):
            return line.split(":")[1].strip() == "1"
    return False


@router.post("/challenge")
def create_audio_challenge():
    _cleanup_expired()
    available_files = [
        SOUNDS_DIR / fname
        for fname in SECRET_TRANSCRIPTS
        if (SOUNDS_DIR / fname).exists()
    ]
    if not available_files:
        raise HTTPException(status_code=500, detail="No .wav files found in audio_engine/sounds/")

    chosen_wav = random.choice(available_files)
    key_seed = secrets.randbelow(2**31 - 1)
    cid = f"audio-{uuid.uuid4().hex[:12]}"
    encoded_wav = TMP_DIR / f"{cid}.wav"

    try:
        _call_octave_encode(chosen_wav, encoded_wav, key_seed)
        audio_bytes = encoded_wav.read_bytes()
    finally:
        encoded_wav.unlink(missing_ok=True)

    AUDIO_SESSIONS[cid] = {
        "created_at": time.time(),
        "expected_answer": SECRET_TRANSCRIPTS[chosen_wav.name],
        "key_seed": key_seed,
        "used": False,
    }

    return {
        "challenge_id": cid,
        "mime_type": "audio/wav",
        "audio_b64": base64.b64encode(audio_bytes).decode("ascii"),
    }


@router.post("/verify")
def verify_audio_challenge(req: AudioVerifyRequest):
    session = AUDIO_SESSIONS.get(req.challenge_id)
    if not session:
        raise HTTPException(status_code=404, detail="Audio session not found or expired.")
    if session["used"]:
        raise HTTPException(status_code=409, detail="Audio session already used.")

    session["used"] = True

    if time.time() - session["created_at"] > SESSION_TTL_SEC:
        return {
            "valid": False,
            "verdict": "failed",
            "score": 0,
            "reasons": ["Time ran out."],
        }

    is_valid = _call_octave_validate(req.answer, session["expected_answer"])
    return {
        "valid": is_valid,
        "verdict": "verified" if is_valid else "failed",
        "score": 95 if is_valid else 10,
        "reasons": [
            "Correct answer."
            if is_valid
            else "The answer doesn't match."
        ],
    }


app = FastAPI(title="Pro-AI / Anti-Human Audio Challenge Server")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(router)


@app.get("/health")
def health():
    return {"status": "ok", "engine": "bucla-audio"}