import math
import random
import time
from collections import deque
from dataclasses import dataclass, field

import numpy as np

from .environment import LabEnvironment
from .geometry import Point, human_path

READ_CANVAS_JS = """() => {
  const c = document.getElementById('cv');
  const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
  let s = '';
  for (let i = 0; i < d.length; i += 4) s += d[i] > 100 ? '1' : '0';
  return { f: window.__lab.frame, w: c.width, h: c.height, bits: s };
}"""

MAX_FRAME_GAP = 3
MAX_SHIFT_CELLS = 6
SHIFT_PER_FRAME_GAP = 1.3
DIFF_HISTORY = 3
DISC_WINDOW_RADIUS = 9
JUMP_THRESHOLD_CELLS = 15
JUMP_CONFIRM_RADIUS_CELLS = 6
JUMP_CONFIRMATIONS = 2
REFINE_THRESHOLD_CELLS = 4
FIRST_MOVE_DELAY_FRAMES = 6
REACTION_DELAY_FRAMES = (11, 17)
POLL_S = 0.003
IDLE_POLL_S = 0.01

GridPoint = tuple[int, int]


@dataclass
class CanvasFrame:
    index: int
    cells: np.ndarray

    @property
    def width(self) -> int:
        return self.cells.shape[1]

    @property
    def height(self) -> int:
        return self.cells.shape[0]


def read_canvas_frame(env: LabEnvironment) -> CanvasFrame:
    raw = env.page.evaluate(READ_CANVAS_JS)
    bits = np.frombuffer(raw["bits"].encode(), dtype=np.uint8) - ord("0")
    return CanvasFrame(raw["f"], bits.reshape(raw["h"], raw["w"]))


def motion_compensated_diff(current: np.ndarray, previous: np.ndarray, frame_gap: int) -> np.ndarray:
    radius = min(MAX_SHIFT_CELLS, math.ceil(SHIFT_PER_FRAME_GAP * frame_gap) + 1)
    shifts = [(dy, dx) for dy in range(-radius, radius + 1) for dx in range(-radius, radius + 1)]
    background_shift = min(shifts, key=lambda s: np.count_nonzero(current != np.roll(previous, s, (0, 1))))
    return current != np.roll(previous, background_shift, (0, 1))


def densest_window_center(heat: np.ndarray, radius: int) -> GridPoint:
    size = 2 * radius + 1
    integral = np.pad(heat.cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    window_sums = integral[size:, size:] - integral[:-size, size:] - integral[size:, :-size] + integral[:-size, :-size]
    y, x = np.unravel_index(int(np.argmax(window_sums)), window_sums.shape)
    return int(x) + radius, int(y) + radius


class DiscLocator:
    def __init__(self):
        self._diffs: deque[np.ndarray] = deque(maxlen=DIFF_HISTORY)
        self._previous: CanvasFrame | None = None

    def reset(self) -> None:
        self._diffs.clear()

    def update(self, frame: CanvasFrame) -> GridPoint | None:
        previous, self._previous = self._previous, frame
        if previous is None or not 0 < frame.index - previous.index <= MAX_FRAME_GAP:
            return None
        self._diffs.append(motion_compensated_diff(frame.cells, previous.cells, frame.index - previous.index))
        heat = sum(diff.astype(np.int32) for diff in self._diffs)
        return densest_window_center(heat, DISC_WINDOW_RADIUS)


@dataclass
class TrackingState:
    target: GridPoint | None = None
    candidate: GridPoint | None = None
    candidate_hits: int = 0
    move_due_frame: int | None = None
    path: list[Point] = field(default_factory=list)
    jumps_detected: int = 0
    estimates: int = 0


class FrameDiffAgent:
    name = "framediff"

    def run(self, env: LabEnvironment) -> dict:
        env.click_start()
        env.log("action", "framediff: clicked Start, now diffing frames with background compensation")
        canvas = env.canvas_rect()
        locator = DiscLocator()
        state = TrackingState()
        last_index = -1

        while not env.is_finished():
            if not env.is_running():
                time.sleep(IDLE_POLL_S)
                continue
            frame = read_canvas_frame(env)
            if frame.index != last_index:
                last_index = frame.index
                self._handle_frame(env, canvas, frame, locator, state)
            time.sleep(POLL_S)

        return {"jumps_detected": state.jumps_detected, "estimates": state.estimates}

    def _handle_frame(self, env, canvas, frame: CanvasFrame, locator: DiscLocator, state: TrackingState) -> None:
        def to_screen(cell: GridPoint) -> Point:
            return (
                canvas["x"] + (cell[0] + 0.5) * canvas["w"] / frame.width,
                canvas["y"] + (cell[1] + 0.5) * canvas["h"] / frame.height,
            )

        estimate = locator.update(frame)
        if estimate is not None:
            state.estimates += 1
            self._react_to_estimate(env, estimate, frame.index, locator, state, to_screen)

        if state.move_due_frame is not None and frame.index >= state.move_due_frame:
            state.move_due_frame = None
            state.path = human_path(env.cursor, to_screen(state.target))
        if state.path:
            env.place_cursor(*state.path.pop(0))

    def _react_to_estimate(self, env, estimate: GridPoint, frame_index: int, locator, state: TrackingState, to_screen) -> None:
        if state.target is None:
            state.target = estimate
            state.move_due_frame = frame_index + FIRST_MOVE_DELAY_FRAMES
        elif math.dist(estimate, state.target) > JUMP_THRESHOLD_CELLS:
            self._track_jump_candidate(env, estimate, frame_index, locator, state)
        else:
            state.candidate = None
            if not state.path and state.move_due_frame is None and math.dist(estimate, state.target) > REFINE_THRESHOLD_CELLS:
                state.target = estimate
                state.path = human_path(env.cursor, to_screen(estimate))

    def _track_jump_candidate(self, env, estimate: GridPoint, frame_index: int, locator, state: TrackingState) -> None:
        if state.candidate is not None and math.dist(estimate, state.candidate) < JUMP_CONFIRM_RADIUS_CELLS:
            state.candidate_hits += 1
        else:
            state.candidate, state.candidate_hits = estimate, 1
        if state.candidate_hits < JUMP_CONFIRMATIONS:
            return
        state.target, state.candidate = state.candidate, None
        locator.reset()
        state.move_due_frame = frame_index + random.randint(*REACTION_DELAY_FRAMES)
        state.jumps_detected += 1
        env.log("action", f"framediff: jump detected at frame {frame_index}, new target {state.target}")
