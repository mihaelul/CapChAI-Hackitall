import sys
import time
import tracemalloc
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "server"))
sys.path.insert(0, str(REPO))

import main

N = 20
tracemalloc.start()
t0 = time.perf_counter()
for _ in range(N):
    main.create_challenge(main.ChallengeRequest())
elapsed = time.perf_counter() - t0
current, _ = tracemalloc.get_traced_memory()
frame_bytes = sum(len(f) for s in main.SESSIONS.values() for f in s["frames"]) / N
print(f"challenges={N} gen_ms_avg={elapsed / N * 1000:.1f} traced_kb_per_session={current / N / 1024:.0f} frame_kb_per_session={frame_bytes / 1024:.0f}")
print(f"ttl_sec={main.SESSION_TTL_SEC} stream_start_timeout_sec={main.STREAM_START_TIMEOUT_SEC}")
