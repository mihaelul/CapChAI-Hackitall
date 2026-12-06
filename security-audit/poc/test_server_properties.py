import logging
import random
import sys
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "server"))
sys.path.insert(0, str(REPO))

from starlette.testclient import TestClient

import main
import hardening
sys.path.insert(0, str(REPO / "audio_engine"))
import audio_server
from hardening import RateLimiter, SecurityConfig, TokenService, validate_engine, zones_for_target

logging.getLogger("bucla.security").setLevel(logging.WARNING)

SECRET = "s" * 48
ENFORCED = {"BUCLA_TOKEN_SECRET": SECRET}

client = TestClient(main.app)
client.get("/health")
H = main.app.state.security["h"]


def use_config(env):
    H.cfg = SecurityConfig(env)
    H.tokens = TokenService(H.cfg.token_secret)
    H.limiter = RateLimiter()


def new_challenge(mode="standard"):
    r = client.post("/api/loop/challenge", json={"mode": mode})
    assert r.status_code == 200, r.text
    return r.json()["challenge_id"]


def mark_streamed(cid, seconds_ago=None):
    seconds_ago = main.DURATION_SEC + 0.2 if seconds_ago is None else seconds_ago
    main.SESSIONS[cid]["stream_state"] = "done"
    H.stream_starts[cid] = time.time() - seconds_ago


def sighted_zones(cid, delay_frames=18):
    session = main.SESSIONS[cid]
    tolerance = main.TARGET_RADIUS_PX * hardening.ZONE_TOLERANCE_FRACTION
    zones, frames = [], []
    for jump in session["jumps"]:
        zone = min(zones_for_target(jump["to_px"], main.CANVAS_W, main.CANVAS_H, 0.0))
        assert zone in zones_for_target(jump["to_px"], main.CANVAS_W, main.CANVAS_H, tolerance)
        f = jump["frame"] + delay_frames
        zones.append({"f": f, "z": zone})
        frames.append(f)
    return frames, zones


class EnforcedConfig(unittest.TestCase):
    def setUp(self):
        use_config(ENFORCED)
        main.SESSIONS.clear()
        H.stream_starts.clear()

    def test_cap_003_mode_mismatch_rejected(self):
        cid = new_challenge("standard")
        mark_streamed(cid)
        r = client.post("/api/loop/verify", json={"challenge_id": cid, "mode": "accessible", "key_frames": []})
        self.assertEqual(r.status_code, 409)
        self.assertTrue(main.SESSIONS[cid]["used"])

    def test_cap_008_expired_session_rejected(self):
        cid = new_challenge()
        mark_streamed(cid)
        main.SESSIONS[cid]["created_at"] -= main.SESSION_TTL_SEC + 5
        r = client.post("/api/loop/verify", json={"challenge_id": cid})
        self.assertEqual(r.status_code, 410)

    def test_cap_004_verify_before_stream_could_finish_rejected(self):
        cid = new_challenge()
        with client.websocket_connect(f"/api/loop/stream/{cid}") as ws:
            ws.send_json({"type": "start"})
            ws.receive_bytes()
            r = client.post("/api/loop/verify", json={"challenge_id": cid})
        self.assertEqual(r.status_code, 409)

    def test_cap_004_verify_without_observed_stream_start_rejected(self):
        cid = new_challenge()
        main.SESSIONS[cid]["stream_state"] = "done"
        r = client.post("/api/loop/verify", json={"challenge_id": cid})
        self.assertEqual(r.status_code, 409)

    def test_cap_004_late_verify_rejected(self):
        cid = new_challenge()
        mark_streamed(cid, seconds_ago=main.DURATION_SEC + hardening.LATE_WINDOW_SEC + 5)
        r = client.post("/api/loop/verify", json={"challenge_id": cid})
        self.assertEqual(r.status_code, 410)

    def test_cap_005_response_is_minimal(self):
        cid = new_challenge()
        mark_streamed(cid)
        body = client.post("/api/loop/verify", json={"challenge_id": cid}).json()
        self.assertEqual(body["reasons"], [])
        self.assertEqual(body["curve"], [])
        self.assertNotIn("metrics", body)

    def test_cap_009_payload_limits(self):
        cid = new_challenge()
        mark_streamed(cid)
        r = client.post("/api/loop/verify", json={"challenge_id": cid, "samples": [{"f": 0, "x": 0, "y": 0}] * 7000})
        self.assertEqual(r.status_code, 413)
        r = client.post("/api/loop/verify", content=b"{" + b" " * (hardening.MAX_BODY_BYTES + 10) + b"}", headers={"content-type": "application/json"})
        self.assertEqual(r.status_code, 413)

    def test_cap_009_rate_limit_on_challenge_generation(self):
        limit = hardening.RATE_LIMITS["loop_challenge"][0]
        codes = [client.post("/api/loop/challenge", json={}).status_code for _ in range(limit + 1)]
        self.assertEqual(codes[-1], 429)
        self.assertTrue(all(c == 200 for c in codes[:-1]))

    def test_cap_009_session_cap(self):
        original = hardening.MAX_PENDING_SESSIONS
        hardening.MAX_PENDING_SESSIONS = 2
        try:
            new_challenge()
            new_challenge()
            r = client.post("/api/loop/challenge", json={})
            self.assertEqual(r.status_code, 503)
        finally:
            hardening.MAX_PENDING_SESSIONS = original

    def test_cap_009_idle_sessions_evicted(self):
        cid = new_challenge()
        main.SESSIONS[cid]["created_at"] -= hardening.IDLE_SESSION_TTL_SEC + 1
        new_challenge()
        self.assertNotIn(cid, main.SESSIONS)

    def test_cap_006_audio_not_served_by_loop_server(self):
        self.assertEqual(client.post("/api/audio/challenge").status_code, 404)
        self.assertEqual(client.post("/api/audio/verify", json={"challenge_id": "x", "answer": "y"}).status_code, 404)

    def test_cap_002_blind_accessible_responses_rarely_pass(self):
        rng = random.Random(1234)
        trials, passed = 120, 0
        for _ in range(trials):
            H.limiter = RateLimiter()
            cid = new_challenge("accessible")
            mark_streamed(cid)
            frames = sorted(rng.sample(range(main.TOTAL_FRAMES), 2))
            zones = [{"f": f, "z": rng.randint(1, 9)} for f in frames]
            body = client.post(
                "/api/loop/verify",
                json={"challenge_id": cid, "mode": "accessible", "key_frames": frames, "key_zones": zones},
            ).json()
            passed += body.get("verdict") == "human"
        self.assertLess(passed / trials, 0.02, f"{passed}/{trials}")

    def test_cap_002_sighted_accessible_responses_pass(self):
        trials, passed = 30, 0
        for _ in range(trials):
            H.limiter = RateLimiter()
            cid = new_challenge("accessible")
            mark_streamed(cid)
            frames, zones = sighted_zones(cid)
            body = client.post(
                "/api/loop/verify",
                json={"challenge_id": cid, "mode": "accessible", "key_frames": frames, "key_zones": zones},
            ).json()
            passed += body.get("verdict") == "human"
        self.assertGreaterEqual(passed / trials, 0.9, f"{passed}/{trials}")

    def test_cap_001_token_issued_and_single_use(self):
        cid = new_challenge("accessible")
        mark_streamed(cid)
        frames, zones = sighted_zones(cid)
        body = client.post(
            "/api/loop/verify",
            json={
                "challenge_id": cid,
                "mode": "accessible",
                "key_frames": frames,
                "key_zones": zones,
                "context": {"host": "bank.example", "action": "form_submit"},
            },
        ).json()
        self.assertEqual(body["verdict"], "human")
        token = body["token"]
        wrong = client.post("/api/token/verify", json={"token": token, "host": "evil.example"}).json()
        self.assertEqual(wrong["error"], "host_mismatch")
        ok = client.post("/api/token/verify", json={"token": token, "host": "bank.example", "action": "form_submit"}).json()
        self.assertTrue(ok["success"])
        again = client.post("/api/token/verify", json={"token": token, "host": "bank.example"}).json()
        self.assertEqual(again["error"], "already_used")

    def test_cap_001_token_tamper_and_expiry(self):
        svc = TokenService(SECRET.encode())
        token = svc.issue("loop-x", "standard", "a.example", None, now=1000)
        head, body, sig = token.split(".")
        self.assertEqual(svc.verify(f"{head}.{body}.{sig[:-2]}AA", None, None, now=1001)["error"], "bad_signature")
        self.assertEqual(svc.verify(token, None, None, now=1000 + hardening.TOKEN_TTL_SEC + 1)["error"], "expired")
        self.assertEqual(TokenService(b"o" * 32).verify(token, None, None, now=1001)["error"], "bad_signature")

    def test_real_stream_flow_frees_frames_and_accepts_timing(self):
        cid = new_challenge()
        with client.websocket_connect(f"/api/loop/stream/{cid}") as ws:
            ws.send_json({"type": "start"})
            count = 0
            try:
                while True:
                    ws.receive_bytes()
                    count += 1
            except Exception:
                pass
        self.assertEqual(count, main.TOTAL_FRAMES)
        self.assertNotIn("frames", main.SESSIONS[cid])
        r = client.post("/api/loop/verify", json={"challenge_id": cid})
        self.assertEqual(r.status_code, 200)


class PerFlagOverrides(unittest.TestCase):
    def setUp(self):
        main.SESSIONS.clear()
        H.stream_starts.clear()

    def tearDown(self):
        use_config(ENFORCED)

    def test_observe_mode_logs_without_blocking(self):
        use_config({**ENFORCED, "BUCLA_VERIFY_HYGIENE": "observe", "BUCLA_MINIMAL_RESPONSE": "off"})
        cid = new_challenge()
        main.SESSIONS[cid]["stream_state"] = "done"
        H.stream_starts[cid] = time.time()
        r = client.post("/api/loop/verify", json={"challenge_id": cid})
        self.assertEqual(r.status_code, 200)
        self.assertIn("curve", r.json())

    def test_audio_served_by_its_own_server_not_the_loop_server(self):
        use_config(ENFORCED)
        self.assertEqual(client.post("/api/audio/verify", json={"challenge_id": "m", "answer": "x"}).status_code, 404)
        audio_client = TestClient(audio_server.app)
        self.assertEqual(audio_client.get("/health").json()["engine"], "bucla-audio")
        r = audio_client.post("/api/audio/verify", json={"challenge_id": "missing", "answer": "x"})
        self.assertEqual(r.json()["detail"], "Audio session not found or expired.")

    def test_mode_binding_enforced(self):
        use_config(ENFORCED)
        cid = new_challenge("standard")
        main.SESSIONS[cid]["stream_state"] = "done"
        r = client.post("/api/loop/verify", json={"challenge_id": cid, "mode": "accessible"})
        self.assertEqual(r.status_code, 409)


class Configuration(unittest.TestCase):
    def test_short_secret_rejected(self):
        with self.assertRaises(RuntimeError):
            SecurityConfig({"BUCLA_TOKEN_SECRET": "short"})

    def test_missing_secret_uses_ephemeral_key(self):
        cfg = SecurityConfig({})
        self.assertTrue(cfg.ephemeral_secret)
        self.assertEqual(len(cfg.token_secret), 32)

    def test_rejects_unknown_flag_value(self):
        with self.assertRaises(RuntimeError):
            SecurityConfig({"BUCLA_RATE_LIMIT": "maybe"})

    def test_rejects_unsafe_engine(self):
        class Engine:
            DURATION_SEC = 0.5
            BG_REFRESH = 0.05
            BG_JITTER = 0.0
            FLIP_NOISE = 0.05

        with self.assertRaises(RuntimeError):
            validate_engine(Engine)


if __name__ == "__main__":
    unittest.main(verbosity=2)
