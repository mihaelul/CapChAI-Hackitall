import math
from typing import List, Optional

import numpy as np

from config import FPS, TARGET_RADIUS_PX, TIME_SCALE, TOTAL_FRAMES
from schemas import EnvInfo, PointerSample


def sigmoid_score(log_odds: float) -> int:
    return int(round(100.0 / (1.0 + math.exp(-log_odds))))


def run_signature(by_frame: dict, per_frame: dict) -> Optional[dict]:
    if not by_frame:
        return None
    f0 = min(by_frame)
    pts, last = [], by_frame[f0]
    for f in range(f0, TOTAL_FRAMES):
        last = by_frame.get(f, last)
        pts.append(last)
    if len(pts) < 60:
        return None
    xy = np.array(pts, dtype=float)
    spd = np.hypot(*np.diff(xy, axis=0).T)
    still = spd == 0

    longest, run = 0, 0
    for st in still:
        run = run + 1 if st else 0
        longest = max(longest, run)

    segments, i = [], 0
    while i < len(spd):
        if still[i]:
            i += 1
            continue
        j = i
        quiet = 0
        while j < len(spd) and quiet < 3:
            quiet = quiet + 1 if still[j] else 0
            j += 1
        segments.append(spd[i:j - quiet])
        i = j
    long_segs = [g for g in segments if len(g) >= 8]
    clean = 0
    for g in long_segs:
        pk = int(np.argmax(g))
        ratio = pk / (len(g) - 1)
        rise_ok = np.all(np.diff(g[: pk + 1]) >= -0.35 * g[pk])
        fall_ok = np.all(np.diff(g[pk:]) <= 0.35 * g[pk])
        if rise_ok and fall_ok and 0.38 <= ratio <= 0.62:
            clean += 1

    moving_frames = [f0 + k + 1 for k in np.nonzero(~still)[0]]
    rates = [per_frame.get(f, 0) for f in moving_frames]
    return {
        "still_frac": round(float(still.mean()), 2),
        "longest_still_frames": longest,
        "segments": len(long_segs),
        "clean_segments": clean,
        "max_events_per_frame": max(rates) if rates else None,
    }


def synthetic_indicators(sig: Optional[dict]) -> List[str]:
    if not sig:
        return []
    found = []
    if sig["clean_segments"] >= 2:
        found.append("Mouse movements are too smooth, with no hesitation or corrections.")
    if sig["max_events_per_frame"] is not None and sig["max_events_per_frame"] <= 2:
        found.append("The mouse sends too few events for a real mouse.")
    return found


def evaluate_standard(session: dict, samples: List[PointerSample], env: EnvInfo) -> dict:
    positions = session["positions_px"]
    jumps = session["jumps"]
    reasons: List[str] = []
    log_odds = 0.0

    by_frame: dict[int, tuple[float, float]] = {}
    per_frame: dict[int, int] = {}
    for s in samples:
        if 0 <= s.f < TOTAL_FRAMES:
            by_frame[s.f] = (s.x, s.y)
            per_frame[s.f] = per_frame.get(s.f, 0) + 1

    curve = []
    last_pt: Optional[tuple[float, float]] = None
    jump_frames = {j["frame"] for j in jumps}
    for f in range(TOTAL_FRAMES):
        if f in by_frame:
            last_pt = by_frame[f]
        if f % 3 == 0 or f in jump_frames:
            tx, ty = positions[f]
            dist = round(math.hypot(last_pt[0] - tx, last_pt[1] - ty), 1) if last_pt else None
            curve.append({
                "t_ms": round(f * 1000 / FPS),
                "dist_px": dist,
                "jump": f in jump_frames,
            })

    if len(by_frame) < 20:
        return {
            "verdict": "bot",
            "score": 4,
            "reasons": ["The cursor didn't follow the circle."],
            "metrics": {"taus_ms": [], "acquired": 0},
            "curve": curve,
        }

    init_hits = 0
    f1 = jumps[0]["frame"]
    for f in range(max(0, f1 - 35), f1):
        if f in by_frame:
            tx, ty = positions[f]
            if math.hypot(by_frame[f][0] - tx, by_frame[f][1] - ty) <= TARGET_RADIUS_PX + 24:
                init_hits += 1

    if init_hits >= 5:
        log_odds += 0.8
    else:
        log_odds -= 0.8
        reasons.append("The cursor wasn't on the circle before the first jump.")

    taus: List[int] = []
    acquired_count = 0
    subhuman_flag = False
    robotic_line_count = 0
    constant_speed_count = 0
    natural_motion_count = 0

    for idx, jmp in enumerate(jumps):
        jf = jmp["frame"]
        next_limit = jumps[idx + 1]["frame"] if idx + 1 < len(jumps) else TOTAL_FRAMES
        to_x, to_y = jmp["to_px"]

        start_pt = None
        for back in range(jf, max(-1, jf - 10), -1):
            if back in by_frame:
                start_pt = by_frame[back]
                break
        if start_pt is None:
            continue

        dx = to_x - start_pt[0]
        dy = to_y - start_pt[1]
        total_dist = math.hypot(dx, dy)
        if total_dist < 20:
            continue
        ux, uy = dx / total_dist, dy / total_dist

        react_frame = None
        acquire_frame = None
        traj = []

        for f in range(jf, min(next_limit, jf + int(1.35 * FPS * TIME_SCALE))):
            if f not in by_frame:
                continue
            px, py = by_frame[f]
            proj = (px - start_pt[0]) * ux + (py - start_pt[1]) * uy
            if react_frame is None and proj >= 10.0:
                react_frame = f
            if react_frame is not None and acquire_frame is None:
                traj.append((f, px, py))
                if math.hypot(px - to_x, py - to_y) <= TARGET_RADIUS_PX + 18:
                    acquire_frame = f
                    break

        if acquire_frame is None or react_frame is None:
            log_odds -= 2.2
            reasons.append(f"Jump {idx + 1} wasn't followed in time.")
            continue

        acquired_count += 1
        tau_ms = round((react_frame - jf) * 1000.0 / FPS)
        taus.append(tau_ms)

        if tau_ms < 100:
            subhuman_flag = True
            log_odds -= 4.5
            reasons.append(f"Jump {idx + 1}: reaction too fast for a human ({tau_ms} ms).")
        elif 150 <= tau_ms <= 700:
            log_odds += 1.6
            reasons.append(f"Jump {idx + 1}: normal reaction time ({tau_ms} ms).")
        elif 100 <= tau_ms < 150:
            log_odds -= 0.8
            reasons.append(f"Jump {idx + 1}: very fast reaction ({tau_ms} ms).")
        else:
            log_odds += 0.2
            reasons.append(f"Jump {idx + 1}: slow reaction ({tau_ms} ms).")

        if len(traj) >= 4:
            p0 = traj[0]
            p_end = traj[-1]
            direct = math.hypot(p_end[1] - p0[1], p_end[2] - p0[2])
            path_len = 0.0
            max_lat = 0.0
            speeds = []

            for i in range(1, len(traj)):
                f_prev, x_prev, y_prev = traj[i - 1]
                f_cur, x_cur, y_cur = traj[i]
                seg = math.hypot(x_cur - x_prev, y_cur - y_prev)
                path_len += seg
                dt_f = max(1, f_cur - f_prev)
                speeds.append(seg / dt_f)
                lat = abs((x_cur - p0[1]) * -uy + (y_cur - p0[2]) * ux)
                if lat > max_lat:
                    max_lat = lat

            straightness = direct / path_len if path_len > 1 else 1.0
            mean_spd = sum(speeds) / len(speeds) if speeds else 0.0
            spd_cv = (
                math.sqrt(sum((v - mean_spd) ** 2 for v in speeds) / len(speeds)) / mean_spd
                if mean_spd > 0.1
                else 0.0
            )

            if direct > 45 and straightness > 0.996 and max_lat < 2.2:
                robotic_line_count += 1
                log_odds -= 2.4
                reasons.append(f"Jump {idx + 1}: the cursor moved in a perfectly straight line.")
            elif spd_cv < 0.14 and len(speeds) >= 5:
                constant_speed_count += 1
                log_odds -= 1.8
                reasons.append(f"Jump {idx + 1}: the cursor speed was perfectly constant.")
            else:
                natural_motion_count += 1
                log_odds += 0.7
        elif len(traj) <= 2:
            robotic_line_count += 1
            log_odds -= 2.8
            reasons.append(f"Jump {idx + 1}: the cursor snapped straight onto the target.")

    if acquired_count == 0:
        return {
            "verdict": "bot",
            "score": 5,
            "reasons": ["The circle wasn't found."],
            "metrics": {"taus_ms": taus, "acquired": 0},
            "curve": curve,
        }

    signature = run_signature(by_frame, per_frame)
    synthetic = synthetic_indicators(signature)
    if len(synthetic) >= 2:
        subhuman_flag = True
        log_odds -= 4.0
        reasons.extend(synthetic)
    elif synthetic:
        log_odds -= 1.2
        reasons.extend(synthetic)

    if natural_motion_count >= 1 and robotic_line_count == 0 and constant_speed_count == 0 and not synthetic:
        reasons.append("Hand movement looks natural.")

    if env.webdriver:
        log_odds -= 1.2
        reasons.append("The browser is being automated (webdriver).")

    if subhuman_flag:
        score = min(12, sigmoid_score(log_odds))
        verdict = "bot"
    else:
        score = sigmoid_score(log_odds)
        if acquired_count == len(jumps) and score >= 70:
            verdict = "human"
        elif score >= 40:
            verdict = "retry"
        else:
            verdict = "bot"

    return {
        "verdict": verdict,
        "score": score,
        "reasons": reasons,
        "metrics": {
            "taus_ms": taus,
            "avg_tau_ms": round(sum(taus) / len(taus)) if taus else None,
            "acquired": acquired_count,
            "total_jumps": len(jumps),
            "motion": signature,
        },
        "curve": curve,
    }


def evaluate_accessible(session: dict, key_frames: List[int], env: EnvInfo) -> dict:
    jumps = session["jumps"]
    reasons: List[str] = []
    log_odds = 0.0

    cleaned: List[int] = []
    for kf in sorted(key_frames):
        if 0 <= kf < TOTAL_FRAMES and (not cleaned or kf - cleaned[-1] >= 9):
            cleaned.append(kf)

    if len(cleaned) > 6:
        return {
            "verdict": "bot",
            "score": 6,
            "reasons": [f"Too many key presses ({len(cleaned)})."],
            "metrics": {"taus_ms": [], "acquired": 0},
            "curve": [],
        }

    taus: List[int] = []
    matched = 0
    subhuman = False

    for idx, jmp in enumerate(jumps):
        jf = jmp["frame"]
        next_limit = jumps[idx + 1]["frame"] if idx + 1 < len(jumps) else TOTAL_FRAMES
        hit = next((kf for kf in cleaned if jf <= kf < next_limit), None)
        if hit is None:
            log_odds -= 2.2
            reasons.append(f"Jump {idx + 1}: no key press.")
            continue

        tau_ms = round((hit - jf) * 1000.0 / FPS)
        taus.append(tau_ms)
        matched += 1
        if tau_ms < 100:
            subhuman = True
            log_odds -= 4.5
            reasons.append(f"Jump {idx + 1}: reaction too fast for a human ({tau_ms} ms).")
        elif 150 <= tau_ms <= 850:
            log_odds += 1.9
            reasons.append(f"Jump {idx + 1}: normal reaction time ({tau_ms} ms).")
        else:
            log_odds += 0.2
            reasons.append(f"Jump {idx + 1}: late reaction ({tau_ms} ms).")

    if env.webdriver:
        log_odds -= 1.2
        reasons.append("The browser is being automated (webdriver).")

    jump_set = {j["frame"] for j in jumps}
    key_set = set(cleaned)
    curve = [
        {
            "t_ms": round(f * 1000 / FPS),
            "dist_px": 15.0 if f in key_set else 120.0,
            "jump": f in jump_set,
        }
        for f in range(0, TOTAL_FRAMES, 3)
    ]

    if subhuman or matched == 0:
        score = min(12, sigmoid_score(log_odds))
        verdict = "bot"
    else:
        score = sigmoid_score(log_odds)
        if matched == len(jumps) and score >= 70:
            verdict = "human"
        elif score >= 40:
            verdict = "retry"
        else:
            verdict = "bot"

    return {
        "verdict": verdict,
        "score": score,
        "reasons": reasons,
        "metrics": {
            "taus_ms": taus,
            "avg_tau_ms": round(sum(taus) / len(taus)) if taus else None,
            "acquired": matched,
            "total_jumps": len(jumps),
        },
        "curve": curve,
    }
