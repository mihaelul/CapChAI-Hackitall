# Biological Mirror vs. AI (2080 Human Verification)

A local hackathon prototype that contrasts human sensory perception with automated inspection. It includes a FastAPI challenge/verification service, an offline stereo audio and subliminal image generator, a React/Vite split-screen demo, passive browser-session telemetry, and a local Playwright attack simulation.

## Requirements

- Python 3.10+
- Node.js 20+
- Chromium installed through Playwright for the attack simulator

## Run the backend

In a terminal from the project directory:

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m playwright install --with-deps chromium
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

The challenge API is available at `http://localhost:8000/docs`. Challenges are kept in process memory and are lost when the backend restarts.

## Run the frontend

In a second terminal from the project directory:

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`. The page supports the silent visual challenge and synthesized stereo audio challenge, verification, live diagnostic displays, and the local bot attack console.

## Test and build

From `backend/`, run all backend tests:

```bash
python -m unittest discover -s tests
```

Run one backend test:

```bash
python -m unittest tests.test_api.VerificationTests.test_valid_answer_uses_weighted_trust_score
```

From `frontend/`, create a production build:

```bash
npm run build
```

## Demo boundary

This is a local demonstration, not an authentication product. The challenge store is in-memory, the frontend receives challenge material for rendering, and biometric signals are demo scoring inputs rather than identity evidence.
