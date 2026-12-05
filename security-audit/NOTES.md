# Jurnal audit CAPTCHA (Bucla 2080)

## Decizii primite
- 2026-12-06: model de amenințare H1, confirmat de proprietar: extensia protejează utilizatorul de un agent AI care îi controlează propriul browser.
- 2026-12-06: permisiune generală („fă ce vrei”) pentru `security-audit/`, căutare web și rularea locală a testelor PoC.

## Acoperit
- Faza 0: inventar complet (server/, audio_engine/, extension/, agent_lab/, test_bots.py, istoric git).
- Faza 1: checklist cu 17 puncte (vezi raportul, §4.1).
- Faza 2: AppSec manual. Fără Semgrep/gitleaks/pip-audit: nu sunt instalate, iar instalarea lor ar adăuga dependențe noi.
- Faza 3: analiză + datele existente din agent_lab/runs. Nu am construit un solver propriu (decizie deliberată, vezi raportul §6.3).
- Faza 5: 13 teste de proprietate în poc/, toate pică pe codul actual (= finding-uri confirmate).

## Ipoteze
- Nu există mediu de producție; totul rulează pe localhost:8000.
- Nu există suită de teste existentă: testele vechi au fost șterse odată cu bio-mirror-2080/ (commit 1df10ad).
- httpx2/httpcore2 din .venv sunt dependențe legitime ale anthropic 2.17 (metadate: github.com/pydantic/httpx2), încă de verificat upstream.

## Faza 6 (2026-12-06)
- Proprietarul a cerut implementarea („hackathon, 10 ore”); branch nou `security/captcha-hardening`.
- Fără dependențe noi: tokenurile folosesc hmac/hashlib din stdlib în loc de `cryptography`.
- Modificări in-place: hook-ul din main.py, content.js, gate.js, loop_player.js, background.js, popup.js, manifest.json, demo.html, timeout-ul Octave. Detalii în CHANGES.md.
- Extensia e într-un singur commit (modificările se suprapun în aceleași fișiere).

## Urmează
- WebAuthn UV pentru acțiuni sensibile; `use_dynamic_url` testat în browser; reproiectarea audio.
