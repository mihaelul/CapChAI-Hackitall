import os
import subprocess
import sys
import threading
import time
import urllib.request
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable, TypeVar
from urllib.parse import urlparse

from .config import REPO_ROOT, SERVER_DIR

DEFAULT_API_PORT = 8000
STARTUP_ATTEMPTS = 50
STARTUP_POLL_S = 0.2

T = TypeVar("T")


def poll(check: Callable[[], T], timeout: float, interval: float = 0.05) -> T | None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = check()
        if value:
            return value
        time.sleep(interval)
    return None


def is_api_up(api: str) -> bool:
    try:
        with urllib.request.urlopen(f"{api}/health", timeout=1) as response:
            return response.status == 200
    except OSError:
        return False


def ensure_api_server(api: str, duration: float | None = None) -> subprocess.Popen | None:
    if is_api_up(api):
        if duration:
            print(f"Warning: the server is already running, so --duration {duration} is ignored. Restart it to apply.")
        return None

    port = urlparse(api).port or DEFAULT_API_PORT
    print(f"No server at {api}, starting uvicorn on port {port}...")
    extra_env = {"BUCLA_MINIMAL_RESPONSE": "off"}
    if duration:
        extra_env["BUCLA_DURATION_SEC"] = str(duration)
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=SERVER_DIR,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env={**os.environ, **extra_env},
    )
    if poll(lambda: is_api_up(api), STARTUP_ATTEMPTS * STARTUP_POLL_S, STARTUP_POLL_S):
        return process
    process.terminate()
    sys.exit(f"Could not start the server. Start it manually: cd server && uvicorn main:app --port {port}")


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def start_static_server(port: int) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", port), partial(_QuietHandler, directory=str(REPO_ROOT)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
