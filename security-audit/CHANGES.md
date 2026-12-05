# Modificări de securitate (branch `security/captcha-hardening`)

Data: 2026-12-06. Fiecare rând se poate anula cu `git revert <commit>`.

## Cum se pornește

```bash
cd server
BUCLA_SECURITY_PROFILE=production \
BUCLA_TOKEN_SECRET="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')" \
uvicorn main:app --host 127.0.0.1 --port 8000
```

Fără variabile, serverul pornește în profilul `dev`: comportamentul vechi, iar verificările noi doar loghează. Excepție fac legarea modului de provocare și limitele de payload, care nu afectează niciun client legitim și sunt active direct. Logurile de securitate sunt linii JSON pe stderr (`bucla.security`); IP-urile sunt hash-uite cu o sare care se schimbă la fiecare pornire.

## Ce s-a schimbat

| Commit | Rezolvă | Tip | Fișiere | Flag (dev → production) |
|---|---|---|---|---|
| `188a3d7` | CAP-003 mod legat de provocare | nou + hook de 2 linii | `server/hardening.py`, `server/main.py` | `BUCLA_MODE_BINDING` enforce → enforce |
| `188a3d7` | CAP-004, CAP-008: TTL, timp minim (durata − 0,5 s) și maxim (durata + 60 s) de la startul stream-ului; start nevăzut = respins | nou | `server/hardening.py` | `BUCLA_VERIFY_HYGIENE` observe → enforce |
| `188a3d7` | CAP-009: body ≤ 256 KB, `samples` ≤ 6000, `key_frames` ≤ 64, `answer` ≤ 64 | nou | `server/hardening.py` | `BUCLA_PAYLOAD_LIMITS` enforce → enforce |
| `188a3d7` | CAP-009: rate limit per IP (20 provocări/min, 30 verificări/min, 10 audio/min, 20 stream-uri/min); max. 2 procese Octave simultan | nou | `server/hardening.py` | `BUCLA_RATE_LIMIT` observe → enforce |
| `188a3d7` | CAP-009: plafon de 2000 de sesiuni, sesiunile neîncepute evacuate după 300 s, start de stream ≤ 120 s, cadrele eliberate după stream (de la ~445 KB la câțiva KB per sesiune) | nou | `server/hardening.py` | `BUCLA_SESSION_LIMITS` observe → enforce (eliberarea cadrelor e mereu activă) |
| `188a3d7` | CAP-002: modul tastatură cere pătratul 1–9 în care a sărit cercul | nou | `server/hardening.py` | `BUCLA_ACCESSIBLE_ZONES` observe → enforce |
| `188a3d7` | CAP-005: răspuns minimal (fără reasons, metrics, curve; scor cuantizat) | nou | `server/hardening.py` | `BUCLA_MINIMAL_RESPONSE` off → enforce |
| `188a3d7` | CAP-001: token v2 HMAC-SHA-256, 120 s, unică folosință, legat de challenge, mod, host și acțiune; `POST /api/token/verify` în stilul siteverify | nou, câmpuri noi în răspuns | `server/hardening.py` | `BUCLA_TOKEN_V2` enforce → enforce |
| `188a3d7` | CAP-006: audio dezactivat în production | nou | `server/hardening.py` | `BUCLA_AUDIO` enforce → off |
| `188a3d7` | CAP-015: validarea configurației la pornire (secretul obligatoriu în production, parametrii motorului în limite) | nou | `server/hardening.py` | — |
| `e8d3351` | CAP-010: mesajele gate acceptate doar de la originea extensiei; gate-ul trimite către originea paginii | **in-place minim** | `extension/content.js`, `extension/gate.js` | — |
| `e8d3351` | CAP-002 (UI): grilă 1–9 în modul tastatură; tastele 1–9 trimit `key_zones`, Space merge în continuare | in-place + aditiv | `extension/loop_player.js`, `gate.js`, `gate.html`, `overlay.css` | — |
| `e8d3351` | CAP-001 (client): `context {host, action}` trimis la verificare; tokenul atașat ca `bucla_token` doar formularelor cu `data-bucla-token` | in-place + aditiv | `extension/gate.js`, `content.js`, `demo.html` | opt-in per formular |
| `e8d3351` | CAP-007: `storage.managed_schema`; politica blochează `shieldEnabled`, `apiBase` și ștergerea blocărilor | aditiv + in-place minim | `extension/manifest.json`, `managed_schema.json`, `content.js`, `background.js`, `popup.js` | politica |
| `780de7e` | CAP-009: timeout de 30 s pe Octave | **in-place minim** | `audio_engine/audio_server.py` | — |

Contracte păstrate: toate rutele și câmpurile existente au rămas. Răspunsurile primesc câmpuri noi (`token`, `token_ttl_sec`) doar la verdictul `human`. Cererile acceptă câmpurile noi opționale `key_zones` și `context`. Extensia trimite câmpurile vechi și pe cele noi.

## Politica gestionată (exemplu Linux, Chromium)

`/etc/chromium/policies/managed/bucla.json` (pentru Chrome: `/etc/opt/chrome/policies/managed/`):

```json
{
  "ExtensionSettings": {
    "<ID_EXTENSIE>": { "installation_mode": "force_installed", "update_url": "<URL_UPDATE>" }
  },
  "3rdparty": {
    "extensions": {
      "<ID_EXTENSIE>": { "shieldEnabled": true, "apiBase": "https://bucla.example", "lockSettings": true }
    }
  }
}
```

Pe Windows și macOS se folosesc Group Policy, respectiv profilele de configurare ([documentație](https://support.google.com/chrome/a/answer/9867568)).

## Teste

| Comandă | Ce acoperă | Rezultat |
|---|---|---|
| `.venv/bin/python security-audit/poc/test_server_properties.py` | 22 de teste prin API (profilele production și dev, configurare, token, test statistic: răspuns orb < 2%, răspuns corect ≥ 90%) | 22/22 OK |
| `.venv/bin/python security-audit/poc/test_extension_properties.py` | proprietăți statice ale extensiei | 3 OK, 2 eșecuri așteptate (deschise, vezi mai jos) |
| `.venv/bin/python security-audit/poc/e2e_extension_flow.py` | Chromium headless + extensie, profil production, porturile 8011/8766: gate → grilă → `human` → token atașat → siteverify (succes, host greșit, replay) | PASS |
| `agent_lab/run_agent.py --api http://127.0.0.1:8012` | laboratorul echipei, profil dev | merge, fără respingeri noi |

Baseline: proiectul nu avea teste automate (au fost șterse în `1df10ad`).

## Încă deschise (decizia îți aparține)

- **CAP-012:** extensia vede doar evenimentul `submit` din documentul principal. Soluția reală: site-urile sensibile cer `bucla_token` sau o confirmare WebAuthn.
- **CAP-011:** `use_dynamic_url` nu e activat; îl activez după un test în browser, ca să nu stric încărcarea gate-ului.
- **CAP-007 (parțial):** contorul de eșecuri și blocările rămân locale; trecerea lor pe server cere o identitate a dispozitivului.
- **CAP-006:** audio e doar oprit în production; reproiectarea lui rămâne de făcut.
- **CAP-004 (parțial):** telemetria standard rămâne auto-raportată. Verificările de timp limitează analiza offline, dar nu o fac imposibilă.
- **Strategic:** confirmarea WebAuthn UV pentru acțiunile sensibile, cea mai robustă protecție contra unui agent din browser.
- **Rate limiting-ul e în memorie, per proces.** Cu mai multe instanțe uvicorn e nevoie de Redis sau de un reverse proxy.
