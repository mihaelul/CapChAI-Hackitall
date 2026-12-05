from pathlib import Path

LAB_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = LAB_DIR.parent
SERVER_DIR = REPO_ROOT / "server"
RUNS_DIR = LAB_DIR / "runs"

VIEWPORT = {"width": 1280, "height": 720}
ON_TARGET_RADIUS_PX = 55
