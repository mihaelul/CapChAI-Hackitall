#!/usr/bin/env python3

import argparse
import json
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from playwright.sync_api import sync_playwright

from harness.config import RUNS_DIR
from harness.framediff import FrameDiffAgent
from harness.servers import ensure_api_server, start_static_server
from harness.trial import run_trial, summarize_run


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the frame-difference bot against the Bucla 2080 captcha.")
    parser.add_argument("--trials", type=int, default=1)
    parser.add_argument("--duration", type=float, help="captcha length in seconds (default 5); jumps scale with it")
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--port", type=int, default=8765, help="port for the lab page")
    parser.add_argument("--headless", action="store_true", help="run without a window")
    parser.add_argument("--linger", type=float, default=3.0, help="seconds the window stays open at the end")
    parser.add_argument("--browser", choices=("chromium", "chrome"), default="chromium",
                        help="chromium: Playwright's bundled build; chrome: the installed Google Chrome")
    args = parser.parse_args()
    args.api = args.api.rstrip("/")
    return args


def describe_trial(record: dict) -> str:
    summary = record["summary"]
    if summary["verdict"] == "not_started":
        return "  the run never started"
    return (f"  verdict={summary['verdict']} score={summary['score']} "
            f"jumps caught={summary.get('acquired')}/{summary.get('total_jumps')} "
            f"on target={summary.get('on_target_pct')}% mean dist={summary.get('mean_dist_px')}px")


def run_trials(args: argparse.Namespace, lab_url: str) -> None:
    agent = FrameDiffAgent()
    run_dir = RUNS_DIR / f"{datetime.now():%Y%m%d-%H%M%S}_{agent.name}"
    records = []

    with sync_playwright() as playwright:
        channel = "chrome" if args.browser == "chrome" else None
        browser = playwright.chromium.launch(headless=args.headless, channel=channel)
        for i in range(1, args.trials + 1):
            trial_dir = run_dir / f"trial_{i:02d}"
            trial_dir.mkdir(parents=True, exist_ok=True)
            print(f"Trial {i}/{args.trials}...")
            record = run_trial(browser, agent, trial_dir, lab_url, args.linger)
            print(describe_trial(record))
            records.append(record)
        browser.close()

    report(run_dir, summarize_run(agent.name, records))


def report(run_dir: Path, run_summary: dict) -> None:
    (run_dir / "summary.json").write_text(json.dumps(run_summary, indent=2, ensure_ascii=False))
    print("\nSUMMARY:", json.dumps(run_summary, ensure_ascii=False))
    print(f"Details and video: {run_dir}")


def main() -> None:
    args = parse_args()
    api_process = ensure_api_server(args.api, args.duration)
    start_static_server(args.port)
    lab_url = f"http://127.0.0.1:{args.port}/agent_lab/lab.html?api={quote(args.api, safe='')}"
    try:
        run_trials(args, lab_url)
    except KeyboardInterrupt:
        pass
    finally:
        if api_process:
            api_process.terminate()


if __name__ == "__main__":
    main()
