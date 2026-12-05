import math
import random

Point = tuple[float, float]

MIN_PATH_POINTS = 6
MAX_PATH_POINTS = 24
PX_PER_EXTRA_POINT = 10
MIN_MOVE_PX = 3
ARC_RATIO_RANGE = (0.05, 0.12)
HAND_JITTER_PX = 0.7


def rect_center(rect: dict) -> Point:
    return rect["x"] + rect["w"] / 2, rect["y"] + rect["h"] / 2


def minimum_jerk(t: float) -> float:
    return 10 * t**3 - 15 * t**4 + 6 * t**5


def human_path(start: Point, end: Point) -> list[Point]:
    (x0, y0), (x1, y1) = start, end
    dx, dy = x1 - x0, y1 - y0
    distance = math.hypot(dx, dy)
    if distance < MIN_MOVE_PX:
        return [(x1, y1)]

    steps = int(min(MAX_PATH_POINTS, max(MIN_PATH_POINTS, MIN_PATH_POINTS + distance / PX_PER_EXTRA_POINT)))
    normal_x, normal_y = -dy / distance, dx / distance
    arc = random.choice((-1, 1)) * random.uniform(*ARC_RATIO_RANGE) * distance

    points = []
    for i in range(1, steps + 1):
        t = i / steps
        progress = minimum_jerk(t)
        bulge = math.sin(math.pi * t) * arc
        jitter = 0.0 if i == steps else HAND_JITTER_PX
        points.append((
            x0 + dx * progress + normal_x * bulge + random.gauss(0, jitter),
            y0 + dy * progress + normal_y * bulge + random.gauss(0, jitter),
        ))
    return points
