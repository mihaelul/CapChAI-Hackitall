import time

from config import SESSION_TTL_SEC

SESSIONS: dict = {}


def cleanup_expired() -> None:
    now = time.time()
    expired = [cid for cid, s in SESSIONS.items() if now - s["created_at"] > SESSION_TTL_SEC]
    for cid in expired:
        SESSIONS.pop(cid, None)
