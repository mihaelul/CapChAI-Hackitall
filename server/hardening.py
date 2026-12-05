import asyncio
import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import threading
import time
from collections import deque
from typing import Optional

from fastapi import APIRouter
from pydantic import BaseModel
from starlette.middleware import Middleware

log = logging.getLogger("bucla.security")
if not log.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("%(message)s"))
    log.addHandler(_h)
    log.setLevel(logging.INFO)

MODES = ("off", "observe", "enforce")

PROFILE_DEFAULTS = {
    "dev": {
        "BUCLA_VERIFY_HYGIENE": "observe",
        "BUCLA_MODE_BINDING": "enforce",
        "BUCLA_PAYLOAD_LIMITS": "enforce",
        "BUCLA_RATE_LIMIT": "observe",
        "BUCLA_SESSION_LIMITS": "observe",
        "BUCLA_ACCESSIBLE_ZONES": "observe",
        "BUCLA_MINIMAL_RESPONSE": "off",
        "BUCLA_TOKEN_V2": "enforce",
        "BUCLA_AUDIO": "enforce",
    },
    "production": {
        "BUCLA_VERIFY_HYGIENE": "enforce",
        "BUCLA_MODE_BINDING": "enforce",
        "BUCLA_PAYLOAD_LIMITS": "enforce",
        "BUCLA_RATE_LIMIT": "enforce",
        "BUCLA_SESSION_LIMITS": "enforce",
        "BUCLA_ACCESSIBLE_ZONES": "enforce",
        "BUCLA_MINIMAL_RESPONSE": "enforce",
        "BUCLA_TOKEN_V2": "enforce",
        "BUCLA_AUDIO": "off",
    },
}

MAX_BODY_BYTES = 256 * 1024
MAX_SAMPLES = 6000
MAX_KEY_FRAMES = 64
MAX_KEY_ZONES = 64
MAX_ANSWER_CHARS = 64
MAX_CHALLENGE_ID_CHARS = 64
MAX_CONTEXT_CHARS = 253
EARLY_TOLERANCE_SEC = 0.5
LATE_WINDOW_SEC = 60.0
IDLE_SESSION_TTL_SEC = 300.0
MAX_PENDING_SESSIONS = 2000
STREAM_START_TIMEOUT_SEC = 120.0
AUDIO_CONCURRENCY = 2
TOKEN_TTL_SEC = 120
ZONE_COLS = 3
ZONE_ROWS = 3
ZONE_TOLERANCE_FRACTION = 0.5
ACCESSIBLE_TAU_MS = (150, 1500)

RATE_LIMITS = {
    "loop_challenge": (20, 60.0),
    "loop_verify": (30, 60.0),
    "audio": (10, 60.0),
    "token_verify": (120, 60.0),
    "stream": (20, 60.0),
}


class SecurityConfig:
    def __init__(self, env=None):
        env = os.environ if env is None else env
        self.profile = env.get("BUCLA_SECURITY_PROFILE", "dev").strip().lower()
        if self.profile not in PROFILE_DEFAULTS:
            raise RuntimeError(f"BUCLA_SECURITY_PROFILE must be one of {sorted(PROFILE_DEFAULTS)}")
        defaults = PROFILE_DEFAULTS[self.profile]
        self.flags = {}
        for key, default in defaults.items():
            value = env.get(key, default).strip().lower()
            if value not in MODES:
                raise RuntimeError(f"{key} must be one of {MODES}, got {value!r}")
            self.flags[key] = value
        self.trust_proxy = env.get("BUCLA_TRUST_PROXY", "0") == "1"
        secret = env.get("BUCLA_TOKEN_SECRET", "")
        if secret:
            if len(secret) < 32:
                raise RuntimeError("BUCLA_TOKEN_SECRET must be at least 32 characters")
            self.token_secret = secret.encode()
            self.ephemeral_secret = False
        else:
            if self.profile == "production":
                raise RuntimeError("BUCLA_TOKEN_SECRET is required when BUCLA_SECURITY_PROFILE=production")
            self.token_secret = secrets.token_bytes(32)
            self.ephemeral_secret = True

    def mode(self, key: str) -> str:
        return self.flags[key]


def validate_engine(module, cfg: SecurityConfig) -> None:
    problems = []
    if not 3.0 <= module.DURATION_SEC <= 30.0:
        problems.append(f"BUCLA_DURATION_SEC={module.DURATION_SEC} outside [3, 30]")
    for name in ("BG_REFRESH", "BG_JITTER", "FLIP_NOISE"):
        value = getattr(module, name)
        if not 0.0 <= value <= 0.3:
            problems.append(f"{name}={value} outside [0, 0.3]")
    if problems:
        message = "Unsafe engine configuration: " + "; ".join(problems)
        if cfg.profile == "production":
            raise RuntimeError(message)
        log.warning(json.dumps({"event": "config_warning", "detail": message}))


class RateLimiter:
    def __init__(self):
        self._hits: dict = {}
        self._lock = threading.Lock()

    def hit(self, bucket: str, key: str, now: float) -> bool:
        limit, window = RATE_LIMITS[bucket]
        with self._lock:
            q = self._hits.setdefault((bucket, key), deque())
            while q and now - q[0] > window:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            if len(self._hits) > 50_000:
                self._hits = {k: v for k, v in self._hits.items() if v and now - v[-1] <= window}
            return True


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class TokenService:
    PREFIX = "v2"

    def __init__(self, secret: bytes):
        self._secret = secret
        self._used: dict = {}
        self._lock = threading.Lock()

    def _sign(self, body: str) -> str:
        mac = hmac.new(self._secret, f"{self.PREFIX}.{body}".encode("ascii"), hashlib.sha256).digest()
        return _b64e(mac)

    def issue(self, cid: str, mode: str, host: Optional[str], action: Optional[str], now: Optional[float] = None) -> str:
        now = time.time() if now is None else now
        claims = {
            "v": 2,
            "cid": cid,
            "mode": mode,
            "host": host,
            "action": action,
            "iat": int(now),
            "exp": int(now) + TOKEN_TTL_SEC,
            "jti": _b64e(secrets.token_bytes(16)),
        }
        body = _b64e(json.dumps(claims, separators=(",", ":"), sort_keys=True).encode())
        return f"{self.PREFIX}.{body}.{self._sign(body)}"

    def verify(self, token: str, host: Optional[str], action: Optional[str], now: Optional[float] = None) -> dict:
        now = time.time() if now is None else now
        parts = token.split(".") if isinstance(token, str) else []
        if len(parts) != 3 or parts[0] != self.PREFIX:
            return {"success": False, "error": "malformed"}
        if not hmac.compare_digest(self._sign(parts[1]), parts[2]):
            return {"success": False, "error": "bad_signature"}
        try:
            claims = json.loads(_b64d(parts[1]))
        except (ValueError, json.JSONDecodeError):
            return {"success": False, "error": "malformed"}
        if claims.get("v") != 2 or not isinstance(claims.get("exp"), int):
            return {"success": False, "error": "malformed"}
        if now > claims["exp"]:
            return {"success": False, "error": "expired"}
        if now + 5 < claims.get("iat", 0):
            return {"success": False, "error": "not_yet_valid"}
        if host is not None and claims.get("host") != host:
            return {"success": False, "error": "host_mismatch"}
        if action is not None and claims.get("action") != action:
            return {"success": False, "error": "action_mismatch"}
        with self._lock:
            for jti, exp in list(self._used.items()):
                if exp < now:
                    del self._used[jti]
            if claims["jti"] in self._used:
                return {"success": False, "error": "already_used"}
            self._used[claims["jti"]] = claims["exp"]
        return {
            "success": True,
            "challenge_id": claims["cid"],
            "mode": claims["mode"],
            "host": claims.get("host"),
            "action": claims.get("action"),
            "issued_at": claims["iat"],
        }


class TokenVerifyRequest(BaseModel):
    token: str
    host: Optional[str] = None
    action: Optional[str] = None


def zones_for_target(to_px, canvas_w: float, canvas_h: float, tolerance_px: float) -> set:
    x, y = to_px
    zones = set()
    for dx in (-tolerance_px, 0.0, tolerance_px):
        for dy in (-tolerance_px, 0.0, tolerance_px):
            px = min(max(x + dx, 0.0), canvas_w - 1e-6)
            py = min(max(y + dy, 0.0), canvas_h - 1e-6)
            col = int(px // (canvas_w / ZONE_COLS))
            row = int(py // (canvas_h / ZONE_ROWS))
            zones.add(row * ZONE_COLS + col + 1)
    return zones


def check_accessible_zones(session: dict, key_zones, module) -> list:
    if not isinstance(key_zones, list) or not key_zones:
        return ["zones_missing"]
    presses = []
    for item in key_zones:
        if not isinstance(item, dict):
            return ["zones_malformed"]
        f, z = item.get("f"), item.get("z")
        if not isinstance(f, int) or not isinstance(z, int) or not 1 <= z <= ZONE_COLS * ZONE_ROWS:
            return ["zones_malformed"]
        presses.append((f, z))
    jumps = session.get("jumps") or []
    if len(presses) > len(jumps) + 2:
        return ["zones_too_many_presses"]
    tolerance = module.TARGET_RADIUS_PX * ZONE_TOLERANCE_FRACTION
    lo = ACCESSIBLE_TAU_MS[0] * module.FPS / 1000.0
    hi = ACCESSIBLE_TAU_MS[1] * module.FPS / 1000.0
    for idx, jump in enumerate(jumps):
        jf = jump["frame"]
        next_limit = jumps[idx + 1]["frame"] if idx + 1 < len(jumps) else module.TOTAL_FRAMES
        allowed = zones_for_target(jump["to_px"], module.CANVAS_W, module.CANVAS_H, tolerance)
        in_window = [z for f, z in presses if jf + lo <= f < min(next_limit, jf + hi)]
        if not in_window:
            return [f"zones_no_press_jump_{idx + 1}"]
        if in_window[0] not in allowed:
            return [f"zones_wrong_zone_jump_{idx + 1}"]
    return []


class Hardening:
    def __init__(self, app, module, audio_module=None, cfg: Optional[SecurityConfig] = None):
        self.app = app
        self.m = module
        self.audio = audio_module
        self.cfg = cfg or SecurityConfig()
        self.limiter = RateLimiter()
        self.tokens = TokenService(self.cfg.token_secret)
        self.stream_starts: dict = {}
        self.audio_sem = asyncio.Semaphore(AUDIO_CONCURRENCY)
        self.ip_salt = secrets.token_bytes(16)

    def client_ip(self, scope) -> str:
        if self.cfg.trust_proxy:
            for name, value in scope.get("headers") or []:
                if name == b"x-forwarded-for":
                    return value.decode("latin-1").split(",")[0].strip()
        client = scope.get("client")
        return client[0] if client else "unknown"

    def ip_tag(self, ip: str) -> str:
        return hashlib.sha256(self.ip_salt + ip.encode()).hexdigest()[:12]

    def event(self, name: str, **fields) -> None:
        log.info(json.dumps({"event": name, "ts": round(time.time(), 3), **fields}, default=str))

    def decide(self, flag: str, violation: str, **fields) -> bool:
        mode = self.cfg.mode(flag)
        if mode == "off":
            return False
        self.event("violation", flag=flag, violation=violation, action=mode, **fields)
        return mode == "enforce"

    async def __call__(self, scope, receive, send):
        if scope["type"] == "websocket":
            return await self.handle_websocket(scope, receive, send)
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope.get("path", "")
        method = scope.get("method", "GET")
        if method != "POST" or not path.startswith("/api/"):
            return await self.app(scope, receive, send)
        return await self.handle_post(scope, receive, send, path)

    async def respond(self, send, status: int, payload: dict, extra_headers=()) -> None:
        body = json.dumps(payload).encode()
        headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
        headers.extend(extra_headers)
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": body})

    async def read_body(self, receive, keep_all: bool):
        chunks, size, over = [], 0, False
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return None, over
            chunk = message.get("body", b"")
            size += len(chunk)
            if size > MAX_BODY_BYTES:
                over = True
            if not over or keep_all:
                chunks.append(chunk)
            if not message.get("more_body", False):
                break
        return b"".join(chunks), over

    def bucket_for(self, path: str) -> Optional[str]:
        if path == "/api/loop/challenge":
            return "loop_challenge"
        if path == "/api/loop/verify":
            return "loop_verify"
        if path.startswith("/api/audio/"):
            return "audio"
        if path == "/api/token/verify":
            return "token_verify"
        return None

    async def handle_post(self, scope, receive, send, path):
        ip = self.client_ip(scope)
        tag = self.ip_tag(ip)
        now = time.time()

        if path.startswith("/api/audio/") and self.cfg.mode("BUCLA_AUDIO") == "off":
            self.event("audio_disabled", ip=tag, path=path)
            return await self.respond(send, 404, {"detail": "Audio check is disabled."})

        bucket = self.bucket_for(path)
        if bucket and not self.limiter.hit(bucket, ip, now):
            if self.decide("BUCLA_RATE_LIMIT", "rate_limited", ip=tag, bucket=bucket):
                return await self.respond(send, 429, {"detail": "Too many requests."}, [(b"retry-after", b"60")])

        body, over = await self.read_body(receive, self.cfg.mode("BUCLA_PAYLOAD_LIMITS") != "enforce")
        if body is None:
            return
        if over and self.decide("BUCLA_PAYLOAD_LIMITS", "body_too_large", ip=tag, path=path):
            return await self.respond(send, 413, {"detail": "Request body too large."})

        try:
            payload = json.loads(body) if body else {}
        except (ValueError, UnicodeDecodeError):
            payload = None

        if isinstance(payload, dict):
            problem = self.payload_problem(path, payload)
            if problem and self.decide("BUCLA_PAYLOAD_LIMITS", problem, ip=tag, path=path):
                return await self.respond(send, 413, {"detail": "Request fields too large."})

        if path == "/api/loop/challenge":
            blocked = self.before_challenge(tag, now)
            if blocked:
                return await self.respond(send, 503, {"detail": "Server busy, try again shortly."})

        context = {"ip": tag, "path": path}
        if path == "/api/loop/verify" and isinstance(payload, dict):
            rejection = self.before_loop_verify(payload, context, now)
            if rejection:
                status, detail = rejection
                return await self.respond(send, status, {"detail": detail})

        replay = self.replay_receive(body)
        if path in ("/api/loop/verify", "/api/audio/verify"):
            return await self.call_and_rewrite(scope, replay, send, path, payload if isinstance(payload, dict) else {}, context)
        if path.startswith("/api/audio/"):
            return await self.call_audio(scope, replay, send, tag)
        return await self.app(scope, replay, send)

    def replay_receive(self, body: bytes):
        sent = False

        async def receive():
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            await asyncio.sleep(3600)
            return {"type": "http.disconnect"}

        return receive

    def payload_problem(self, path: str, payload: dict) -> Optional[str]:
        cid = payload.get("challenge_id")
        if isinstance(cid, str) and len(cid) > MAX_CHALLENGE_ID_CHARS:
            return "challenge_id_too_long"
        if path == "/api/loop/verify":
            for key, limit in (("samples", MAX_SAMPLES), ("key_frames", MAX_KEY_FRAMES), ("key_zones", MAX_KEY_ZONES)):
                value = payload.get(key)
                if isinstance(value, list) and len(value) > limit:
                    return f"{key}_too_many"
            ctx = payload.get("context")
            if isinstance(ctx, dict):
                for key in ("host", "action"):
                    value = ctx.get(key)
                    if isinstance(value, str) and len(value) > MAX_CONTEXT_CHARS:
                        return f"context_{key}_too_long"
        if path == "/api/audio/verify":
            answer = payload.get("answer")
            if isinstance(answer, str) and len(answer) > MAX_ANSWER_CHARS:
                return "answer_too_long"
        return None

    def before_challenge(self, tag: str, now: float) -> bool:
        sessions = self.m.SESSIONS
        if self.cfg.mode("BUCLA_SESSION_LIMITS") != "off":
            stale = [
                cid for cid, s in list(sessions.items())
                if s.get("stream_state") == "idle" and now - s.get("created_at", now) > IDLE_SESSION_TTL_SEC
            ]
            if stale and self.cfg.mode("BUCLA_SESSION_LIMITS") == "enforce":
                for cid in stale:
                    sessions.pop(cid, None)
                    self.stream_starts.pop(cid, None)
        self.m._cleanup_expired()
        for cid in list(self.stream_starts):
            if cid not in sessions:
                self.stream_starts.pop(cid, None)
        if len(sessions) >= MAX_PENDING_SESSIONS:
            return self.decide("BUCLA_SESSION_LIMITS", "session_cap_reached", ip=tag, pending=len(sessions))
        return False

    def burn(self, session: dict) -> None:
        session["used"] = True
        session.pop("frames", None)

    def before_loop_verify(self, payload: dict, context: dict, now: float):
        cid = payload.get("challenge_id")
        session = self.m.SESSIONS.get(cid) if isinstance(cid, str) else None
        if not session or session.get("used"):
            return None
        context["cid"] = cid
        requested_mode = payload.get("mode", "standard")
        context["mode"] = session.get("mode")

        if requested_mode != session.get("mode"):
            if self.decide("BUCLA_MODE_BINDING", "mode_mismatch", requested=requested_mode, **context):
                self.burn(session)
                return 409, "Challenge mode mismatch."

        age = now - session.get("created_at", now)
        if age > self.m.SESSION_TTL_SEC:
            if self.decide("BUCLA_VERIFY_HYGIENE", "session_expired", age_sec=round(age, 1), **context):
                self.burn(session)
                return 410, "Session expired."

        started = self.stream_starts.get(cid)
        if started is not None:
            elapsed = now - started
            if elapsed < self.m.DURATION_SEC - EARLY_TOLERANCE_SEC:
                if self.decide("BUCLA_VERIFY_HYGIENE", "verify_too_early", elapsed_sec=round(elapsed, 3), **context):
                    self.burn(session)
                    return 409, "Verification arrived before the check could finish."
            elif elapsed > self.m.DURATION_SEC + LATE_WINDOW_SEC:
                if self.decide("BUCLA_VERIFY_HYGIENE", "verify_too_late", elapsed_sec=round(elapsed, 1), **context):
                    self.burn(session)
                    return 410, "Verification window closed."
        elif session.get("stream_state") in ("streaming", "done"):
            if self.decide("BUCLA_VERIFY_HYGIENE", "stream_start_unknown", **context):
                self.burn(session)
                return 409, "Stream start was not observed."

        if session.get("mode") == "accessible" and self.cfg.mode("BUCLA_ACCESSIBLE_ZONES") != "off":
            problems = check_accessible_zones(session, payload.get("key_zones"), self.m)
            if problems and self.decide("BUCLA_ACCESSIBLE_ZONES", problems[0], **context):
                self.burn(session)
                context["forced_verdict"] = "bot"
        return None

    async def call_and_rewrite(self, scope, receive, send, path, payload: dict, context: dict):
        if context.get("forced_verdict"):
            result = {"verdict": "bot", "score": 5, "reasons": ["The key presses didn't match where the circle jumped."], "metrics": {}, "curve": []}
            return await self.finish_verify(send, 200, result, path, payload, context)

        start_msg, chunks = {}, []

        async def capture(message):
            if message["type"] == "http.response.start":
                start_msg.update(message)
            elif message["type"] == "http.response.body":
                chunks.append(message.get("body", b""))

        if path == "/api/audio/verify":
            async with self.audio_sem:
                await self.app(scope, receive, capture)
        else:
            await self.app(scope, receive, capture)

        status = start_msg.get("status", 500)
        raw = b"".join(chunks)
        try:
            result = json.loads(raw) if raw else None
        except ValueError:
            result = None
        if status != 200 or not isinstance(result, dict):
            headers = [(k, v) for k, v in start_msg.get("headers", []) if k.lower() != b"content-length"]
            headers.append((b"content-length", str(len(raw)).encode()))
            await send({"type": "http.response.start", "status": status, "headers": headers})
            await send({"type": "http.response.body", "body": raw})
            return
        return await self.finish_verify(send, status, result, path, payload, context)

    async def finish_verify(self, send, status: int, result: dict, path: str, payload: dict, context: dict):
        if path == "/api/audio/verify":
            verdict = "human" if result.get("valid") else "fail"
            mode = "audio"
            context["cid"] = payload.get("challenge_id")
        else:
            verdict = result.get("verdict")
            mode = context.get("mode") or payload.get("mode", "standard")
        ctx = payload.get("context") if isinstance(payload.get("context"), dict) else {}
        host = ctx.get("host") if isinstance(ctx.get("host"), str) else None
        action = ctx.get("action") if isinstance(ctx.get("action"), str) else None

        self.event(
            "verdict",
            verdict=verdict,
            score=result.get("score"),
            mode=mode,
            host=host,
            reasons=result.get("reasons"),
            **{k: v for k, v in context.items() if k not in ("mode", "forced_verdict")},
        )

        if verdict == "human" and self.cfg.mode("BUCLA_TOKEN_V2") != "off":
            result["token"] = self.tokens.issue(str(context.get("cid")), mode, host, action)
            result["token_ttl_sec"] = TOKEN_TTL_SEC

        if self.cfg.mode("BUCLA_MINIMAL_RESPONSE") == "enforce":
            minimal = {
                "verdict": result.get("verdict", "human" if verdict == "human" else "retry"),
                "score": {"human": 100, "retry": 50}.get(result.get("verdict"), 0),
                "reasons": [],
                "curve": [],
            }
            if path == "/api/audio/verify":
                minimal["valid"] = bool(result.get("valid"))
                minimal["verdict"] = result.get("verdict")
            for key in ("token", "token_ttl_sec"):
                if key in result:
                    minimal[key] = result[key]
            result = minimal

        await self.respond(send, status, result)

    async def call_audio(self, scope, receive, send, tag):
        if self.audio_sem.locked():
            if self.decide("BUCLA_RATE_LIMIT", "audio_busy", ip=tag):
                return await self.respond(send, 503, {"detail": "Audio check busy, try again shortly."})
        async with self.audio_sem:
            await self.app(scope, receive, send)

    async def handle_websocket(self, scope, receive, send):
        path = scope.get("path", "")
        prefix = "/api/loop/stream/"
        if not path.startswith(prefix):
            return await self.app(scope, receive, send)
        cid = path[len(prefix):]
        ip = self.client_ip(scope)
        if not self.limiter.hit("stream", ip, time.time()):
            if self.decide("BUCLA_RATE_LIMIT", "rate_limited", ip=self.ip_tag(ip), bucket="stream"):
                await receive()
                await send({"type": "websocket.close", "code": 4429})
                return
        started = False
        enforce_timeout = self.cfg.mode("BUCLA_SESSION_LIMITS") == "enforce"

        async def wrapped_receive():
            nonlocal started
            if not started and enforce_timeout:
                try:
                    message = await asyncio.wait_for(receive(), timeout=STREAM_START_TIMEOUT_SEC)
                except asyncio.TimeoutError:
                    self.event("violation", flag="BUCLA_SESSION_LIMITS", violation="stream_start_timeout", action="enforce", cid=cid)
                    return {"type": "websocket.disconnect", "code": 1001}
            else:
                message = await receive()
            if not started and message.get("type") == "websocket.receive":
                text = message.get("text")
                if text is None and message.get("bytes"):
                    text = message["bytes"].decode("utf-8", "replace")
                try:
                    if json.loads(text or "{}").get("type") == "start":
                        started = True
                        session = self.m.SESSIONS.get(cid)
                        if session is not None and session.get("stream_state") == "connected":
                            self.stream_starts[cid] = time.time()
                except (ValueError, AttributeError):
                    pass
            return message

        async def wrapped_send(message):
            await send(message)
            if message.get("type") == "websocket.close":
                session = self.m.SESSIONS.get(cid)
                if session is not None and session.get("stream_state") in ("done", "aborted"):
                    session.pop("frames", None)

        try:
            await self.app(scope, wrapped_receive, wrapped_send)
        finally:
            session = self.m.SESSIONS.get(cid)
            if session is not None and session.get("stream_state") in ("done", "aborted"):
                session.pop("frames", None)


def build_token_router(get_hardening) -> APIRouter:
    router = APIRouter(prefix="/api/token", tags=["Token v2"])

    @router.post("/verify")
    def verify_token(req: TokenVerifyRequest):
        hardening = get_hardening()
        result = hardening.tokens.verify(req.token, req.host, req.action)
        hardening.event("token_verify", success=result["success"], error=result.get("error"), host=req.host)
        return result

    return router


def install_hardening(app, module, audio_module=None, cfg: Optional[SecurityConfig] = None) -> Hardening:
    cfg = cfg or SecurityConfig()
    validate_engine(module, cfg)
    holder: dict = {}
    app.include_router(build_token_router(lambda: holder["h"]))

    class _Middleware:
        def __init__(self, inner):
            holder["h"] = Hardening(inner, module, audio_module, cfg)

        async def __call__(self, scope, receive, send):
            await holder["h"](scope, receive, send)

    app.user_middleware.append(Middleware(_Middleware))
    app.state.security_config = cfg
    app.state.security = holder
    if cfg.ephemeral_secret:
        log.warning(json.dumps({"event": "config_warning", "detail": "BUCLA_TOKEN_SECRET not set; tokens use an ephemeral per-process key"}))
    log.info(json.dumps({"event": "security_profile", "profile": cfg.profile, "flags": cfg.flags}))
    return holder
