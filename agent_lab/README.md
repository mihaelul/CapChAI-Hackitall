# Agent Lab: testează agenți AI pe Bucla 2080

Rulează un agent pe captcha într-un Chromium vizibil, ca să-l urmărești live. La final salvează verdictul serverului, metrici de urmărire, ce a văzut agentul și un video.

## Setup (o singură dată)

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r agent_lab/requirements.txt
python -m playwright install chromium
ant auth login          # sau: export ANTHROPIC_API_KEY=...
```

Serverul FastAPI pornește singur dacă nu rulează deja pe `127.0.0.1:8000`.

## Rulare

```bash
python agent_lab/run_agent.py --agent claude                    # Claude, timp real (ca în viața reală)
python agent_lab/run_agent.py --agent claude --mode slowmo      # video-ul stă pe loc cât gândește agentul
python agent_lab/run_agent.py --agent claude --trials 5         # 5 challenge-uri, plus rezumat
python agent_lab/run_agent.py --agent local --mode slowmo       # model open-source local (vezi mai jos)
python agent_lab/run_agent.py --agent random --trials 20        # baseline: mouse la întâmplare
python agent_lab/run_agent.py --agent still  --trials 5         # baseline: stă pe loc
python agent_lab/run_agent.py --agent human                     # joci tu, pentru comparație
python agent_lab/run_agent.py --serve-only                      # doar pagina, pentru alți agenți
```

Opțiuni utile: `--model`, `--effort low|medium|high`, `--step-frames` (slowmo, implicit 10 = 167 ms pe tură), `--obs-frames` (câte cadre consecutive primește agentul pe tură), `--headless`.

## Model open-source, fără cheie API

Agentul `local` folosește orice model de vedere servit printr-un API compatibil OpenAI: Ollama, LM Studio, vLLM sau llama.cpp. Modelul răspunde la fiecare tură cu un JSON de forma `{"action": "move", "x": ..., "y": ...}`.

```bash
curl -fsSL https://ollama.com/install.sh | sh                 # instalează Ollama (cere sudo)
ollama pull qwen2.5vl:7b                                       # sau qwen2.5vl:3b, mai mic și mai rapid
python agent_lab/run_agent.py --agent local --mode slowmo
python agent_lab/run_agent.py --agent local --local-model qwen2.5vl:3b --mode slowmo --step-frames 20
```

- Fără placă video dedicată, modelul rulează pe procesor, iar un pas durează zeci de secunde. În `realtime` cele 5 s trec înainte de primul pas (și ăsta e un rezultat). Pentru a testa percepția, folosește `slowmo`. Cu `--step-frames 20` ai de două ori mai puțini pași.
- Alt server: `--local-url http://127.0.0.1:1234/v1` pentru LM Studio. vLLM pornește-l pe alt port decât 8000, pe care stă API-ul captcha-ului.
- Qwen3-VL dă coordonatele pe o scară 0–1000: adaugă `--coords norm1000`.
- Modelele mici primesc o singură imagine pe tură mai ușor: încearcă `--obs-frames 1` sau `2` dacă serverul se plânge de mai multe imagini.

## Ce vezi live

- **Stânga (640×400):** exact zona din screenshot-urile agentului. Inelul roșu e cursorul lui.
- **Dreapta (observator):** ce gândește agentul (rezumatul gândirii), fiecare acțiune, latența modelului, cadrul curent, traseul cursorului și, la final, verdictul cu graficul distanței față de cerc. Agentul nu vede această zonă.

## Cele două moduri

| Mod | Ce măsoară |
|---|---|
| `realtime` | Testul real: video-ul merge cât timp modelul gândește. O tură de model durează 1–3 s, deci agentul are doar câteva mutări în 5 s. |
| `slowmo` | Doar percepția: timpul e înghețat cât gândește. Fiecare tură avansează video-ul cu 10 cadre, iar agentul primește ultimele 3 cadre consecutive. Așa testezi dacă modelul *vede* cercul, chiar și cu timp nelimitat de gândire. |

În ambele moduri, mișcarea mouse-ului e executată ca o mișcare de mână (traiectorie netedă, ușor curbată). Așa, un eșec vine din percepție, nu din felul în care se mișcă cursorul.

## Rezultate

În `agent_lab/runs/<data>_<agent>_<mod>/`:
- `summary.json`: rata de verdict „human”, scorul mediu, % din timp pe țintă.
- `trial_XX/result.json`: verdictul serverului, motivele, timpii de reacție, acțiunile agentului cu cadrul și momentul, latențele, tokenii.
- `trial_XX/agent_view/*.png`: fiecare imagine trimisă agentului (numele conține cadrul).
- `trial_XX/video.webm`: înregistrarea ferestrei.
- `trial_XX/system_prompt.txt`: promptul exact folosit.

Metrici: `acquired` = câte salturi a prins (din 2). `taus_ms` = timpi de reacție după salt. `on_target_pct` = % din timp în care cursorul a fost la cel mult 55 px de centrul cercului.

## Agenți externi (Claude in Chrome, Operator, browser-use etc.)

Rulează `--serve-only` și dă-i agentului URL-ul cu `&observer=0`. Panoul observatorului dispare, iar verdictul apare sub canvas.

## Calibrare (măsurată)

| Agent | Rezultat |
|---|---|
| Oracol (știe poziția reală, reacție 250 ms) | „human” în 7/8 rulări, ~77% pe țintă |
| `still` | „bot” de fiecare dată |
| `random` | „human” în 1/8 rulări, deși stă pe țintă doar ~12–30% din timp |
