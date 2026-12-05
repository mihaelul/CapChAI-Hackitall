# Agent Lab: frame-difference bot

Runs a scripted bot against the Bucla 2080 captcha in Chromium and records the server's verdict, tracking metrics and a video.

The bot reads the canvas pixels every frame, cancels out the background motion, finds the region that moves differently (the circle), and moves the mouse there along a curved, human-like path about 200-300 ms after each jump.

## Setup

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r agent_lab/requirements.txt
python -m playwright install chromium
```

The FastAPI server starts on its own if nothing is running at `127.0.0.1:8000`.

## Run

```bash
python agent_lab/run_agent.py                          # one run, visible window
python agent_lab/run_agent.py --trials 10 --headless   # ten runs, no window
python agent_lab/run_agent.py --api http://127.0.0.1:8001
```

Options: `--trials`, `--duration`, `--api`, `--port`, `--headless`, `--linger`.

## Code

| File | Purpose |
|---|---|
| `run_agent.py` | Command line entry point |
| `harness/framediff.py` | The bot: frame reading, disc locator, jump tracking |
| `harness/environment.py` | Browser page wrapper the bot acts through |
| `harness/geometry.py` | Human-like mouse paths |
| `harness/trial.py` | Runs one trial, waits for the verdict, saves results |
| `harness/servers.py` | Starts the API server and the static file server |

## Results

In `agent_lab/runs/<date>_framediff/`:
- `summary.json`: verdict counts, pass rate, mean score, share of time on target.
- `trial_XX/result.json`: server verdict, reasons, reaction times, motion metrics.
- `trial_XX/video.webm`: recording of the window.

`acquired` is how many of the 2 jumps were caught, `taus_ms` the reaction times, and `on_target_pct` the share of time the cursor was within 55 px of the circle's center.
