import json
import statistics
import time
from pathlib import Path

from .config import ON_TARGET_RADIUS_PX, VIEWPORT
from .environment import LabEnvironment
from .framediff import FrameDiffAgent
from .servers import poll

PAGE_LOAD_TIMEOUT_S = 20
VERDICT_TIMEOUT_S = 30
READY_OR_ERROR_JS = "window.__lab && ['ready','error'].includes(window.__lab.state) && window.__lab.state"


def run_trial(browser, agent: FrameDiffAgent, trial_dir: Path, lab_url: str, linger_s: float) -> dict:
    context = browser.new_context(viewport=VIEWPORT, record_video_dir=str(trial_dir), record_video_size=VIEWPORT)
    page = _open_lab_page(context, lab_url)
    env = LabEnvironment(page)
    page.evaluate("t => window.__lab.setMeta(t)", f"agent: {agent.name}")

    stats = agent.run(env)
    result = _wait_for_verdict(env, page)
    summary = summarize_result(result)
    env.log("info", f"RESULT: {json.dumps(summary, ensure_ascii=False)}")
    time.sleep(linger_s)

    _close_and_save_video(context, page, trial_dir)
    record = {"agent": agent.name, "summary": summary, "agent_stats": stats, "server_result": result}
    (trial_dir / "result.json").write_text(json.dumps(record, indent=2, ensure_ascii=False))
    return record


def _open_lab_page(context, lab_url: str):
    page = context.new_page()
    page.goto(lab_url)
    state = poll(lambda: page.evaluate(READY_OR_ERROR_JS), PAGE_LOAD_TIMEOUT_S)
    if state != "ready":
        error = page.evaluate("window.__lab && window.__lab.error")
        context.close()
        raise RuntimeError(f"The lab page didn't load: {error or state}")
    return page


def _wait_for_verdict(env: LabEnvironment, page) -> dict | None:
    if env.state() != "ready":
        poll(lambda: env.state() in ("done", "error"), VERDICT_TIMEOUT_S)
    return page.evaluate("window.__lab.result")


def _close_and_save_video(context, page, trial_dir: Path) -> None:
    video = page.video
    context.close()
    if video:
        Path(video.path()).rename(trial_dir / "video.webm")


def summarize_result(result: dict | None) -> dict:
    if not result:
        return {"verdict": "not_started", "score": None}
    distances = [point["dist_px"] for point in result.get("curve", []) if point.get("dist_px") is not None]
    metrics = result.get("metrics", {})
    return {
        "verdict": result.get("verdict"),
        "score": result.get("score"),
        "acquired": metrics.get("acquired"),
        "total_jumps": metrics.get("total_jumps", 2),
        "taus_ms": metrics.get("taus_ms"),
        "on_target_pct": _percent(sum(d <= ON_TARGET_RADIUS_PX for d in distances), len(distances)),
        "mean_dist_px": round(statistics.mean(distances), 1) if distances else None,
    }


def _percent(part: int, total: int) -> float:
    return round(100 * part / total, 1) if total else 0.0


def summarize_run(agent_name: str, records: list[dict]) -> dict:
    summaries = [record["summary"] for record in records]
    verdicts = [summary["verdict"] for summary in summaries]
    scores = [summary["score"] for summary in summaries if summary["score"] is not None]
    on_target = [summary["on_target_pct"] for summary in summaries if summary.get("on_target_pct") is not None]
    return {
        "agent": agent_name,
        "trials": len(records),
        "verdicts": {verdict: verdicts.count(verdict) for verdict in sorted(set(verdicts))},
        "pass_rate_human": round(verdicts.count("human") / len(records), 3) if records else 0,
        "mean_score": round(statistics.mean(scores), 1) if scores else None,
        "mean_on_target_pct": round(statistics.mean(on_target), 1) if on_target else None,
    }
