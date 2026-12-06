import json
import os
import urllib.error
import urllib.request

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from starlette.concurrency import run_in_threadpool

VISUAL_URL = os.environ.get("BUCLA_VISUAL_URL", "http://127.0.0.1:8000").rstrip("/")
AUDIO_URL = os.environ.get("BUCLA_AUDIO_URL", "http://127.0.0.1:8001").rstrip("/")
PROXY_TIMEOUT = 15
HEALTH_TIMEOUT = 3

GAMES = [
    {"key": "visual", "name": "Visual challenge", "url": VISUAL_URL},
    {"key": "audio", "name": "Audio challenge", "url": AUDIO_URL},
]

app = FastAPI(title="Bucla 2080 Gateway")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _get_health(url: str) -> dict:
    try:
        req = urllib.request.Request(f"{url}/health", method="GET")
        with urllib.request.urlopen(req, timeout=HEALTH_TIMEOUT) as r:
            return {"online": r.status == 200, "engine": json.loads(r.read()).get("engine")}
    except Exception:
        return {"online": False, "engine": None}


def _proxy_post(base: str, path: str, body: bytes):
    req = urllib.request.Request(
        f"{base}{path}", data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=PROXY_TIMEOUT) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except urllib.error.URLError:
        return 502, json.dumps({"detail": "Upstream game server is unreachable."}).encode()


def _json_response(status: int, raw: bytes) -> Response:
    return Response(content=raw, status_code=status, media_type="application/json")


@app.get("/health")
def health():
    return {"status": "ok", "engine": "bucla-gateway", "visual": VISUAL_URL, "audio": AUDIO_URL}


@app.get("/api/servers")
async def servers():
    out = []
    for game in GAMES:
        state = await run_in_threadpool(_get_health, game["url"])
        out.append({**game, **state})
    return {"servers": out}


@app.post("/api/loop/challenge")
async def loop_challenge(request: Request):
    status, raw = await run_in_threadpool(_proxy_post, VISUAL_URL, "/api/loop/challenge", await request.body())
    if status != 200:
        return _json_response(status, raw)
    data = json.loads(raw)
    data["stream_url"] = VISUAL_URL.replace("http", "ws", 1) + data["stream_path"]
    return data


@app.post("/api/loop/verify")
async def loop_verify(request: Request):
    status, raw = await run_in_threadpool(_proxy_post, VISUAL_URL, "/api/loop/verify", await request.body())
    return _json_response(status, raw)


@app.post("/api/token/verify")
async def token_verify(request: Request):
    status, raw = await run_in_threadpool(_proxy_post, VISUAL_URL, "/api/token/verify", await request.body())
    return _json_response(status, raw)


@app.post("/api/audio/challenge")
async def audio_challenge(request: Request):
    status, raw = await run_in_threadpool(_proxy_post, AUDIO_URL, "/api/audio/challenge", await request.body())
    return _json_response(status, raw)


@app.post("/api/audio/verify")
async def audio_verify(request: Request):
    status, raw = await run_in_threadpool(_proxy_post, AUDIO_URL, "/api/audio/verify", await request.body())
    return _json_response(status, raw)
