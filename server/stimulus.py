import math
from typing import List

import numpy as np

from config import (
    DRIFT_SPEED_RANGE,
    GRID_H,
    GRID_W,
    REL_SPEED_RANGE,
    SCALE,
    TARGET_RADIUS_GRID,
    TIME_SCALE,
    TOTAL_FRAMES,
)
from config import BG_JITTER, BG_REFRESH, FLIP_NOISE


def pick_jump_point(rng: np.random.Generator, prev_x: int, prev_y: int) -> tuple[int, int]:
    margin_x = TARGET_RADIUS_GRID + 8
    margin_y = TARGET_RADIUS_GRID + 7
    for _ in range(60):
        nx = int(rng.integers(margin_x, GRID_W - margin_x))
        ny = int(rng.integers(margin_y, GRID_H - margin_y))
        dist = math.hypot(nx - prev_x, ny - prev_y)
        if 38 <= dist <= 62:
            return nx, ny
    nx = GRID_W - margin_x - 4 if prev_x < GRID_W // 2 else margin_x + 4
    ny = GRID_H - margin_y - 4 if prev_y < GRID_H // 2 else margin_y + 4
    return nx, ny


def drift_offsets(rng: np.random.Generator, speed_range, angle: float) -> np.ndarray:
    omega = rng.uniform(-0.04, 0.04)
    speed = rng.uniform(*speed_range)
    pos = np.zeros(2)
    offsets = np.empty((TOTAL_FRAMES, 2), dtype=np.int64)
    for k in range(TOTAL_FRAMES):
        offsets[k] = np.round(pos)
        omega = float(np.clip(omega + rng.normal(0, 0.006), -0.08, 0.08))
        angle += omega
        speed = float(np.clip(speed + rng.normal(0, 0.04), *speed_range))
        pos += speed * np.array([math.cos(angle), math.sin(angle)])
    return offsets


def generate_loop_stimuli():
    rng = np.random.default_rng()

    x0 = int(rng.integers(GRID_W // 2 - 14, GRID_W // 2 + 15))
    y0 = int(rng.integers(GRID_H // 2 - 8, GRID_H // 2 + 9))

    f1 = int(rng.integers(int(85 * TIME_SCALE), int(118 * TIME_SCALE)))
    f2 = int(rng.integers(int(180 * TIME_SCALE), int(215 * TIME_SCALE)))
    x1, y1 = pick_jump_point(rng, x0, y0)
    x2, y2 = pick_jump_point(rng, x1, y1)

    yy, xx = np.indices((GRID_H, GRID_W))
    r2 = TARGET_RADIUS_GRID * TARGET_RADIUS_GRID
    masks = [(xx - cx) ** 2 + (yy - cy) ** 2 <= r2 for cx, cy in ((x0, y0), (x1, y1), (x2, y2))]

    bg_angle = rng.uniform(0, 2 * math.pi)
    rel_angle = bg_angle + math.pi + rng.uniform(-math.pi / 3, math.pi / 3)
    offsets = drift_offsets(rng, DRIFT_SPEED_RANGE, bg_angle)
    fg_offsets = offsets + drift_offsets(rng, REL_SPEED_RANGE, rel_angle)
    fg_noise = rng.integers(0, 2, size=(GRID_H, GRID_W), dtype=np.uint8)
    bg = rng.integers(0, 2, size=(GRID_H, GRID_W), dtype=np.uint8)

    frames: List[bytes] = []
    positions_px = []
    for k in range(TOTAL_FRAMES):
        if k < f1:
            mask, (cx, cy) = masks[0], (x0, y0)
        elif k < f2:
            mask, (cx, cy) = masks[1], (x1, y1)
        else:
            mask, (cx, cy) = masks[2], (x2, y2)
        positions_px.append((cx * SCALE, cy * SCALE))

        if k > 0:
            dx, dy = offsets[k] - offsets[k - 1]
            jittered = rng.random((GRID_H, GRID_W)) < BG_JITTER
            jx = np.where(jittered, rng.integers(-1, 2, size=(GRID_H, GRID_W)), 0)
            jy = np.where(jittered, rng.integers(-1, 2, size=(GRID_H, GRID_W)), 0)
            bg = bg[(yy - dy - jy) % GRID_H, (xx - dx - jx) % GRID_W]
            refresh = rng.random((GRID_H, GRID_W)) < BG_REFRESH
            bg = np.where(refresh, rng.integers(0, 2, size=(GRID_H, GRID_W), dtype=np.uint8), bg)

        fg = np.roll(fg_noise, shift=(int(fg_offsets[k][1]), int(fg_offsets[k][0])), axis=(0, 1))
        frame = np.where(mask, fg, bg)
        frame ^= (rng.random((GRID_H, GRID_W)) < FLIP_NOISE).astype(np.uint8)
        frames.append(np.packbits(frame.reshape(-1)).tobytes())

    jumps = [
        {"frame": f1, "from_px": (x0 * SCALE, y0 * SCALE), "to_px": (x1 * SCALE, y1 * SCALE)},
        {"frame": f2, "from_px": (x1 * SCALE, y1 * SCALE), "to_px": (x2 * SCALE, y2 * SCALE)},
    ]
    return frames, jumps, positions_px
