import importlib.util
import json
import os
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
VISUAL_PORT, AUDIO_PORT, GATEWAY_PORT = 8041, 8042, 8043
GATEWAY = f"http://127.0.0.1:{GATEWAY_PORT}"

os.environ["BUCLA_SECURITY_PROFILE"] = "dev"
os.environ["BUCLA_VISUAL_URL"] = f"http://127.0.0.1:{VISUAL_PORT}"
os.environ["BUCLA_AUDIO_URL"] = f"http://127.0.0.1:{AUDIO_PORT}"

sys.path.insert(0, str(REPO / "server"))
sys.path.insert(0, str(REPO / "audio_engine"))
import main as visual
import audio_server

_spec = importlib.util.spec_from_file_location("bucla_gateway", REPO / "gateway" / "main.py")
gateway = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gateway)

import uvicorn


def _serve(app, port):
    uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")).run()


def _wait(url, tries=100):
    for _ in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=1) as r:
                if r.status == 200:
                    return True
        except OSError:
            time.sleep(0.1)
    return False


def _post(path, payload):
    req = urllib.request.Request(
        f"{GATEWAY}{path}", data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"}, method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def _get(path):
    with urllib.request.urlopen(f"{GATEWAY}{path}", timeout=5) as r:
        return r.status, json.loads(r.read())


def setUpModule():
    for app, port in ((visual.app, VISUAL_PORT), (audio_server.app, AUDIO_PORT), (gateway.app, GATEWAY_PORT)):
        threading.Thread(target=_serve, args=(app, port), daemon=True).start()
    assert _wait(f"{GATEWAY}/health"), "gateway did not start"
    assert _wait(f"http://127.0.0.1:{VISUAL_PORT}/health"), "visual did not start"
    assert _wait(f"http://127.0.0.1:{AUDIO_PORT}/health"), "audio did not start"


class GatewayRouting(unittest.TestCase):
    def test_gateway_health(self):
        status, data = _get("/health")
        self.assertEqual(status, 200)
        self.assertEqual(data["engine"], "bucla-gateway")

    def test_servers_report_both_games_online(self):
        _, data = _get("/api/servers")
        by_key = {s["key"]: s for s in data["servers"]}
        self.assertTrue(by_key["visual"]["online"])
        self.assertEqual(by_key["visual"]["engine"], "bucla-2080")
        self.assertTrue(by_key["audio"]["online"])
        self.assertEqual(by_key["audio"]["engine"], "bucla-audio")

    def test_loop_challenge_proxied_with_direct_stream_url(self):
        status, data = _post("/api/loop/challenge", {"mode": "standard"})
        self.assertEqual(status, 200)
        self.assertTrue(data["challenge_id"].startswith("loop-"))
        self.assertTrue(data["stream_url"].startswith(f"ws://127.0.0.1:{VISUAL_PORT}/api/loop/stream/"))

    def test_token_verify_proxied_to_visual(self):
        status, data = _post("/api/token/verify", {"token": "bad"})
        self.assertEqual(status, 200)
        self.assertFalse(data["success"])

    def test_audio_challenge_and_verify_proxied(self):
        status, data = _post("/api/audio/challenge", {})
        self.assertEqual(status, 200)
        self.assertTrue(data.get("audio_b64"))
        status, data = _post("/api/audio/verify", {"challenge_id": "missing", "answer": "x"})
        self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main(verbosity=2)
