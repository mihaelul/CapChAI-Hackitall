# Bucla 2080 — human check for the agent era

Built for **HackITall**.

Bucla 2080 is a browser extension plus a local server that checks whether a **real
human**, and not an AI agent driving the browser, is behind a form submission.

Classic CAPTCHAs assume the attacker is a script. Our threat model is different: an
AI agent running inside the user's own real browser, with their cookies, IP and
history. Against that, a static puzzle is weak. So the core challenge is a **circle
that is only visible while it moves** — it hides in binary noise and a single frame
carries no information. A human follows it instantly; an agent that reasons over
screenshots struggles with the cross-frame, timed coherence. The puzzle is only one
layer; the real robustness is server-side protocol hygiene, signed single-use
tokens, rate limits and (recommended) a WebAuthn step-up for sensitive actions.

> Prototype for a hackathon. Runs locally only — not a production security control yet.

## How it works

```mermaid
sequenceDiagram
    participant U as User / AI agent
    participant P as Any web page
    participant C as content.js (extension)
    participant G as Gate (iframe UI)
    participant S as FastAPI server
    U->>P: submit a form
    C->>C: intercept submit, block it
    C->>G: open the gate overlay
    G->>S: POST /api/loop/challenge
    S-->>G: challenge_id + first frame + stream path
    G->>S: WebSocket /api/loop/stream/{id} (start)
    S-->>G: ~300 noise frames at 60 fps (the moving circle)
    U->>G: follow the circle (mouse) or press the square (keyboard)
    G->>S: POST /api/loop/verify (samples + context)
    S->>S: score motion + timing, enforce protocol hygiene
    S-->>G: verdict + short-lived signed token (if human)
    G->>C: postMessage (verified / lockout / leave)
    C->>P: let the form submit (token attached if opted in)
```

Three ways to answer the challenge:

- **Visual (standard):** follow the moving circle with the mouse.
- **Keyboard (accessible):** press the number (1–9) of the grid square the circle
  jumped into.
- **Audio:** type the spoken word (dev only; disabled in production).

On a `human` verdict the server issues a **v2 token** (HMAC-SHA-256, ~120 s,
single-use, bound to challenge, mode, host and action). A site can verify it with
`POST /api/token/verify`, siteverify-style.

## Repository layout

| Path | What it is |
|---|---|
| `server/` | FastAPI backend: `main.py` (entry + routes), `config.py`, `schemas.py`, `sessions.py`, `stimulus.py` (challenge generation), `scoring.py` (verdict logic), `hardening.py` (security layer: limits, tokens, protocol hygiene) |
| `extension/` | Chrome MV3 extension: `content.js` (intercepts submits), `gate.js` + `loop_player.js` (challenge UI), `background.js` (server proxy + lockouts), `popup.js`, `managed_schema.json` (admin policy) |
| `audio_engine/` | Audio challenge: FastAPI router + Octave encode/validate scripts |
| `agent_lab/` | Red-team lab: a scripted `framediff` bot and recorded runs |
| `security-audit/poc/` | Test suite: server property tests, end-to-end extension flow, and the red-team attack harness |

## Setup

Requirements: Python 3.10+, and [Octave](https://octave.org/) only if you use the
audio challenge.

```bash
# backend
cd server
python3 -m venv ../.venv
../.venv/bin/pip install -r requirements.txt

# for the red-team lab / browser tests
../.venv/bin/pip install -r ../agent_lab/requirements.txt
../.venv/bin/playwright install chromium
```

## Run the server

```bash
cd server

# dev: audio on, verdict shows reasons, new checks log-only
../.venv/bin/uvicorn main:app --port 8000

# production: audio off, minimal verdicts, every check enforced (secret required)
BUCLA_SECURITY_PROFILE=production \
BUCLA_TOKEN_SECRET="$(python3 -c 'import secrets;print(secrets.token_urlsafe(48))')" \
../.venv/bin/uvicorn main:app --port 8000
```

Check it: <http://127.0.0.1:8000/health>. Flags per profile are documented in
[`server/.env.example`](server/.env.example).

## Connect the extension to Chrome

1. Go to `chrome://extensions` and turn on **Developer mode**.
2. Click **Load unpacked** and select the `extension/` folder.
3. Open the Bucla 2080 popup. Set **Server address** to `http://127.0.0.1:8000`
   (the default) and keep **Shield** on.
4. After changing code, press ↻ on the extension card to reload it.

Admins can lock `shieldEnabled`, `apiBase` and lockout-clearing via Chrome policy,
using the schema in [`extension/managed_schema.json`](extension/managed_schema.json).

## Test it

**Manually, as a human:** visit any page with a form (or use **Open portal** in the
popup for the demo page), submit it, and solve the challenge. Expected outcomes:

- `human` → the form submits.
- `retry` → try again (3 tries total).
- `bot` or 3 failures → the site is locked for 10 min (clear it from the popup).

If the server is down, the gate refuses to let the form through (fail-closed). The
gate only intercepts classic form submits, so JavaScript-driven forms may not
trigger it — expected with the current design.

**Automated tests:**

```bash
# server properties (22 tests: hygiene, limits, tokens, mode binding)
.venv/bin/python security-audit/poc/test_server_properties.py

# full extension flow in headless Chromium (gate -> human -> token -> siteverify)
.venv/bin/python security-audit/poc/e2e_extension_flow.py

# red-team: run the framediff bot against the real gate on the demo page
.venv/bin/python security-audit/poc/attack_gate_demo.py --headed

# the lab against the server (open Chrome window)
.venv/bin/python agent_lab/run_agent.py --browser chrome --api http://127.0.0.1:8012
```

The convincing demo: you (a human) get `human`, the bot gets `bot` — on the same
gate.

## Status and limits

- Tested against T1–T4 agents conceptually; the visual challenge resists
  screenshot-reasoning agents best, but that gap is temporary.
- Known open items: JS/iframe form submits bypass the gate, audio needs redesign,
  lockout counters are client-side, and sensitive actions should move to a WebAuthn
  step-up.
- Everything runs on localhost. Do not point the bot or the extension at third-party
  sites you don't own.
