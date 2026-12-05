# Repository instructions

## Project layout and architecture

The runnable MVP is in `bio-mirror-2080/`. Its React/Vite frontend obtains a short-lived challenge from the FastAPI backend. The backend keeps challenge secrets in the process-local `challenges` dictionary, generates challenge media, and scores answer, pointer-path efficiency, and elapsed reaction time in `/api/verify`. The challenge generator creates an offline WAV with the secret signal in stereo antiphase and a low-contrast PNG carrying the subliminal instruction. The frontend switches between the animated canvas and audio player and provides the contrast/waveform diagnostics. The attack console streams output from a local Playwright subprocess started by `/api/attack/run`.

The client sends mouse-path and reaction-time measurements as scoring inputs; they are not stored as identity data. The challenge API returns renderable challenge material to the browser. Do not treat this demo's in-memory state, client-side challenge rendering, or trap inputs as production security controls.

## Build, test, and run

Run backend commands from `bio-mirror-2080/backend/`:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m playwright install --with-deps chromium
uvicorn main:app --reload --host 0.0.0.0 --port 8000
python -m unittest discover -s tests
python -m unittest tests.test_api.VerificationTests.test_valid_answer_uses_weighted_trust_score
```

Run frontend commands from `bio-mirror-2080/frontend/`:

```bash
npm install
npm run dev
npm run build
```

The attack console requires both servers to be running and Playwright's Chromium installed. No lint command is configured in the project manifests.

## Repository-specific conventions

- Keep the API contract in `backend/main.py`; challenge media creation belongs in `backend/generators/`, and the local browser attack runner belongs in `backend/bot/`.
- The React app uses JavaScript/JSX modules and Tailwind utility classes; keep user-interface components in `frontend/src/components/` and browser-only telemetry helpers in `frontend/src/utils/`.
- Audio/image challenge generation must stay offline and deterministic with respect to the supplied challenge data; do not introduce a network speech or image-generation dependency.
- Verification scoring is weighted as 50% perception match, 30% path efficiency, and 20% reaction-time score; recognized trap answers or a triggered honeypot must always return `AI_DETECTED` with score zero.
- Backend tests use Python's built-in `unittest` runner and live under `backend/tests/`.
