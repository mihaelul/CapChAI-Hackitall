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

The extension talks to one **gateway** (the main server). The gateway routes
challenge traffic to the separate game servers (visual, audio) and reports their
status to the popup. The realtime frame stream goes straight to the visual server.

```mermaid
sequenceDiagram
    participant U as User / AI agent
    participant C as content.js (extension)
    participant G as Gate (iframe UI)
    participant GW as Gateway (main)
    participant S as Visual server
    U->>C: submit a form
    C->>G: intercept submit, open the gate overlay
    G->>GW: POST /api/loop/challenge
    GW->>S: proxy challenge
    S-->>GW: challenge_id + stream path
    GW-->>G: challenge + direct stream_url
    G->>S: WebSocket stream (start) -> ~300 noise frames at 60 fps
    U->>G: follow the circle (mouse) or press the square (keyboard)
    G->>GW: POST /api/loop/verify
    GW->>S: proxy verify (score motion + timing, enforce hygiene)
    S-->>GW: verdict + signed token (if human)
    GW-->>G: verdict + token
    G->>C: let the form submit (token attached if opted in)
```

The audio challenge works the same way, proxied by the gateway to the audio server.

Three ways to answer the challenge:

- **Visual (standard):** follow the moving circle with the mouse.
- **Keyboard (accessible):** press the number (1–9) of the grid square the circle
  jumped into.
- **Audio:** type the spoken word (served by a separate, optional audio server).

On a `human` verdict the server issues a **v2 token** (HMAC-SHA-256, ~120 s,
single-use, bound to challenge, mode, host and action). A site can verify it with
`POST /api/token/verify`, siteverify-style.

## Architecture

Three servers: the **gateway** (main) the extension talks to, and the two **game
servers** it routes to. Challenge frames stream straight from the visual server to the
gate; everything else goes through the gateway.

```mermaid
flowchart LR
    subgraph Browser["User's Chrome"]
        PAGE["Web page + form"]
        subgraph EXT["Bucla 2080 extension"]
            CS["content.js<br/>intercept submit"]
            GATE["gate + loop_player<br/>challenge UI (iframe)"]
            BG["background.js<br/>service worker"]
            POP["popup<br/>server status"]
        end
    end

    subgraph GW["Gateway :8080 — main server"]
        ROUTE["routes /api/*<br/>/api/servers (status)"]
    end

    subgraph VIS["Visual game server :8000"]
        STIM["stimulus<br/>moving circle"]
        SCORE["scoring<br/>motion + timing"]
        HARD["hardening<br/>tokens · limits · hygiene"]
    end

    subgraph AUD["Audio game server :8001"]
        OCT["Octave<br/>word hidden in noise"]
    end

    PAGE --> CS --> GATE --> BG
    BG -->|"challenge / verify"| ROUTE
    POP -->|"health + status"| ROUTE
    ROUTE -->|"proxy"| VIS
    ROUTE -->|"proxy"| AUD
    GATE <-->|"WebSocket frames (direct)"| VIS
    VIS -->|"signed token"| ROUTE --> BG --> PAGE
```

- The extension talks **only to the gateway**; it routes to the game servers and shows their status in the popup.
- Each **game runs on its own server** (visual / audio), started independently.
- On a `human` verdict the visual server issues a **signed, single-use token** that returns through the gateway to the page.

## Repository layout

| Path | What it is |
|---|---|
| `gateway/` | Main server the extension talks to: routes to the game servers and reports their status (`/api/servers`) |
| `server/` | Visual game server (FastAPI): `main.py` (entry + routes), `config.py`, `schemas.py`, `sessions.py`, `stimulus.py` (challenge generation), `scoring.py` (verdict logic), `hardening.py` (security layer: limits, tokens, protocol hygiene) |
| `extension/` | Chrome MV3 extension: `content.js` (intercepts submits), `gate.js` + `loop_player.js` (challenge UI), `background.js` (gateway proxy + lockouts), `popup.js`, `managed_schema.json` (admin policy) |
| `audio_engine/` | Audio game server (`audio_server:app`) + Octave encode/validate scripts |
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

## Run the servers

Three independent servers: the **gateway** (main, port 8080) that the extension talks
to, and the two **game servers** it routes to — visual (8000) and audio (8001). Run
each in its own terminal.

Visual game server (port 8000):

```bash
cd server

# dev: verdict shows reasons, new checks log-only
../.venv/bin/uvicorn main:app --port 8000

# production: minimal verdicts, every check enforced (secret required)
BUCLA_SECURITY_PROFILE=production \
BUCLA_TOKEN_SECRET="$(python3 -c 'import secrets;print(secrets.token_urlsafe(48))')" \
../.venv/bin/uvicorn main:app --port 8000
```

Audio game server (port 8001, needs Octave):

```bash
cd audio_engine
../.venv/bin/uvicorn audio_server:app --port 8001
```

Gateway / main server (port 8080):

```bash
cd gateway
# defaults to the two servers above; override with BUCLA_VISUAL_URL / BUCLA_AUDIO_URL
../.venv/bin/uvicorn main:app --port 8080
```

Check them: <http://127.0.0.1:8080/health> (and `/api/servers` for the games'
status), <http://127.0.0.1:8000/health>, <http://127.0.0.1:8001/health>. Flags per
profile for the visual server are documented in
[`server/.env.example`](server/.env.example).

## Connect the extension to Chrome

1. Go to `chrome://extensions` and turn on **Developer mode**.
2. Click **Load unpacked** and select the `extension/` folder.
3. Open the Bucla 2080 popup. Set **Main server (gateway)** to `http://127.0.0.1:8080`
   (the default) and keep **Shield** on. Under it, the popup lists the gateway and each
   game server with a green/red status dot, so you can see what is online.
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

# gateway routing + game-server status reporting
.venv/bin/python security-audit/poc/test_gateway.py

# full extension flow in headless Chromium (gate -> human -> token -> siteverify)
.venv/bin/python security-audit/poc/e2e_extension_flow.py

# same flow but routed through the gateway (extension -> gateway -> game servers)
.venv/bin/python security-audit/poc/e2e_gateway_flow.py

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
