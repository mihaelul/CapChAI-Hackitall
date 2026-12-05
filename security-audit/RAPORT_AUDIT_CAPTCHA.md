# Audit de securitate: Bucla 2080, rezistența la agenți AI

Data: 2026-12-06 · Branch analizat: `security-fixes` (commit `7128fa0`) · Auditor: Claude (Opus 5.5), audit autorizat de proprietar

## 1. Rezumat executiv

**Ce e sistemul.** O extensie Chrome (MV3) interceptează trimiterea formularelor pe orice site și deschide un gate. Gate-ul cere o provocare de la un server FastAPI local: un cerc vizibil doar prin mișcare, transmis prin WebSocket la 60 fps, cu o variantă „tastatură” și o variantă audio. Serverul întoarce un verdict, iar extensia decide dacă formularul pleacă.

**Modelul de amenințare** (confirmat de proprietar, H1): protecția utilizatorului împotriva unui agent AI care îi conduce propriul browser.

**Postura generală: slabă, din cauze de arhitectură, nu de detaliu.** Ideea perceptuală e interesantă. Un cerc vizibil doar prin coerență temporală e într-adevăr greu pentru agenții care raționează pe capturi de ecran, iar datele din `agent_lab/` confirmă asta. Dar:

1. Decizia finală se ia și se aplică exclusiv în browserul controlat de agent. Verdictul nu e semnat, iar setările de securitate (on/off, adresa serverului, contoarele de blocare) pot fi schimbate de oricine conduce browserul.
2. Serverul are încredere în semnalele trimise de client: modul de verificare, telemetria, momentele raportate și flag-ul `webdriver`.
3. Căile alternative (tastatură, audio) sunt mult mai slabe decât calea principală și ocolesc tocmai proprietatea care face calea principală grea pentru AI.

**Top 5 riscuri**

| # | Risc | ID |
|---|---|---|
| 1 | Verdict nesemnat, aplicat doar în client; setările de protecție se pot dezactiva din același browser | CAP-001, CAP-007 |
| 2 | Modul „tastatură” poate fi trecut fără percepție vizuală (fereastră de timp largă, derivată din parametri publici) | CAP-002 |
| 3 | Modul cerut la verificare nu e legat de provocare (downgrade la calea cea mai slabă) | CAP-003 |
| 4 | Telemetria e auto-raportată și nelegată de timp; detecția actuală a boților se bazează doar pe ea | CAP-004 |
| 5 | Audio: 5 cuvinte fixe, cu răspunsurile în codul sursă public | CAP-006 |

**Top 5 acțiuni**

1. Pentru acțiunile sensibile, confirmarea umană să vină dintr-o ceremonie **WebAuthn cu user verification** (passkey, biometrie sau PIN), pe care un agent nu o poate finaliza singur. Puzzle-ul rămâne strat de fricțiune.
2. Igiena protocolului pe server: modul legat de provocare, TTL impus la verificare, timp minim scurs, limite de payload și de rată, răspunsuri minimale.
3. Setările de securitate ale extensiei blocate prin politică gestionată (`storage.managed_schema` + `ExtensionSettings` force-install), cu stare și contoare ținute pe server.
4. Varianta audio scoasă din fluxurile sensibile până la reproiectare. Varianta „tastatură” legată de conținutul vizual.
5. Logare și metrici pe verdicte, plus red teaming continuu cu `agent_lab` pe fiecare schimbare.

## 2. Arhitectura și fluxul

```mermaid
sequenceDiagram
    participant P as Pagina (orice site)
    participant C as content.js
    participant G as gate.html/gate.js (iframe extensie)
    participant B as background.js (service worker)
    participant S as server FastAPI :8000
    P->>C: event submit (formular)
    C->>C: preventDefault + verifică shieldEnabled (chrome.storage.local)
    C->>G: inserează iframe gate.html?host=<site>
    G->>B: LOOP_FETCH_CHALLENGE / AUDIO_FETCH_CHALLENGE
    B->>S: POST /api/loop/challenge (sau /api/audio/challenge)
    S-->>B: challenge_id, primul cadru, stream_path
    G->>S: WebSocket /api/loop/stream/{cid}, mesaj start
    S-->>G: 300 de cadre binare, în ritm de 60 fps
    G->>B: LOOP_VERIFY {mode, samples, key_frames, env}
    B->>S: POST /api/loop/verify
    S-->>B: {verdict, score, reasons, metrics, curve}
    B-->>G: verdict
    G->>C: postMessage {source:'bucla-gate', type:'verified'|'lockout'|'leave'}
    C->>P: form.requestSubmit() dacă verified
```

**Componente**
- `server/main.py` (FastAPI): `/health`, `POST /api/loop/challenge`, `WS /api/loop/stream/{cid}`, `POST /api/loop/verify`. Starea e ținută în memorie, în dicționarul `SESSIONS`.
- `audio_engine/audio_server.py`: router montat în același server, cu `POST /api/audio/challenge` și `POST /api/audio/verify`. Codificarea și validarea rulează prin Octave, ca subprocese.
- `extension/`: `manifest.json` (MV3, `<all_urls>`), `content.js` (interceptarea `submit`), `focus_guard.js`, `gate.js` + `loop_player.js` (UI-ul provocării), `background.js` (proxy către API, blocări prin `declarativeNetRequest`), `popup.js` (setări), `blocked.js`.
- `agent_lab/`: laboratorul echipei, cu un bot `framediff` și rulările lui (`runs/`).
- Stocare: doar în memorie (server) și `chrome.storage.local` (extensie). Nu există bază de date, CDN, WAF, CI sau IaC.

**Căile spre acțiunea protejată** (trimiterea unui formular de către agent în browserul utilizatorului), Faza 0, pasul 5:

| Cale | Trece prin gate? |
|---|---|
| Click sau Enter pe un formular HTML clasic (eveniment `submit`) | Da |
| Trimitere programatică care nu emite evenimentul `submit` | Nu (CAP-012) |
| Cereri făcute de JavaScript-ul paginii (majoritatea SPA-urilor) | Nu (CAP-012) |
| Formulare în shadow DOM sau în iframe-uri | Nu (CAP-012) |
| Extensia oprită din popup sau `apiBase` schimbat | Nu (CAP-007) |

**Ipoteze:** nu există producție; serverul rulează local. Documentația (README, copilot-instructions) e depășită și descrie un prototip șters.

## 3. Modelul de amenințare

Acțiunea protejată: orice formular trimis din browserul utilizatorului. Valoarea ei variază de la zero la foarte mare (plăți, mesaje, transferuri; vezi `demo.html` „vault-form”).

| Nivel | Interpretare sub H1 | În scop |
|---|---|---|
| T0 | Scripturi care atacă direct API-ul (DoS, recoltare, oracol). Nu ating formularul utilizatorului. | Da, pentru API |
| T1 | Agent care conduce browserul real prin CDP/Playwright (are acces la DOM, JS și pagini de extensie) | Da, principal |
| T2 | Solvere specializate: CV (diferență de cadre), ASR (Whisper) | Da |
| T3 | Agent multimodal „computer use” care vede ecranul și folosește mouse-ul și tastatura, inclusiv pe dispozitivul real | Da, principal |
| T4 | Atacator adaptiv care citește codul public, folosește răspunsurile ca oracol și combină T1–T3 | Da |

În afara scopului: un malware cu privilegii de sistem (poate face orice) și compromiterea Chrome Web Store.

Observație de fond: sub H1, atacatorul are în browser **aceleași puteri ca utilizatorul**. Orice control care stă doar în browser (setări, contoare, verdict) e în domeniul de încredere al atacatorului, dacă nu e protejat de un mecanism extern: politică gestionată de OS sau administrator, autentificator hardware, server.

## 4. Tabelul de finding-uri

| ID | Titlu | Sev. | Categorie | Locație | Status | Efort |
|---|---|---|---|---|---|---|
| CAP-001 | Verdict nesemnat, aplicat exclusiv în client | Critical | Logică CAPTCHA | `extension/content.js:63-96`, `extension/gate.js:260-315`, `server/main.py:494-506` | Confirmat | L |
| CAP-002 | Modul „tastatură” trece fără percepție vizuală | Critical | Rezistență AI | `server/main.py:114-120`, `509-593` | Confirmat (analiză de cod) | M |
| CAP-003 | Modul de verificare nu e legat de provocare | High | Logică CAPTCHA | `server/main.py:176-184`, `616-618` | Confirmat (test) | S |
| CAP-004 | Telemetrie auto-raportată, nelegată de timp | High | Logică CAPTCHA / Rezistență AI | `server/main.py:57-73`, `295-506`, `607-614`; `extension/loop_player.js:110-180` | Confirmat (test) | M |
| CAP-006 | Audio: spațiu de 5 răspunsuri, publice | High | Rezistență AI | `audio_engine/audio_server.py:20-26`, `86` | Confirmat (test) | M |
| CAP-007 | Setări și contoare de securitate modificabile din browser; API pe HTTP | High | Logică CAPTCHA | `extension/popup.js:18-31`, `background.js:13-20`, `gate.js:25-35` | Confirmat | M |
| CAP-009 | Epuizarea resurselor: fără limite de rată, de sesiuni sau de payload | High | AppSec | `server/main.py:41-48`, `170-226`; `audio_server.py:49-72` | Confirmat (test + măsurare) | M |
| CAP-012 | Interceptarea acoperă doar evenimentul `submit` din documentul principal | High | Logică CAPTCHA | `extension/content.js:74-96`; `manifest.json:23-41` | Confirmat (cod) / parțial Suspect | M |
| CAP-005 | Răspunsul de verificare e un oracol (reasons, metrics, curve) | Medium | Rezistență AI | `server/main.py:308-330`, `494-506` | Confirmat (test) | S |
| CAP-008 | TTL-ul nu e impus la verificare | Medium | Logică CAPTCHA | `server/main.py:76-80`, `596-604` | Confirmat (test) | S |
| CAP-010 | postMessage fără verificarea originii, cu țintă `'*'` | Medium | AppSec | `extension/content.js:63-72`; `gate.js:22` | Confirmat (cod) / exploatabilitate Suspect | S |
| CAP-018 | Accesibilitate și confidențialitate | Medium | Conformitate | `extension/gate.html`, `loop_player.js`, `manifest.json` | Suspect, necesită revizuire | M |
| CAP-011 | Resurse web-accessible pentru `<all_urls>`, fără `use_dynamic_url` | Low | AppSec | `extension/manifest.json:43-56` | Confirmat (test) | S |
| CAP-013 | Cursă check-then-set pe `used` | Low | Logică CAPTCHA | `server/main.py:601-604`; `audio_server.py:116-119` | Suspect | S |
| CAP-014 | Generatoare de numere aleatoare necriptografice | Low | Logică CAPTCHA | `server/main.py:112`; `audio_server.py:86` | Confirmat (cod), impact Suspect | S |
| CAP-015 | Căderea serverului e numărată ca eșec al utilizatorului; configurația nu e validată la pornire | Low | Logică CAPTCHA | `extension/gate.js:189-204`, `299-311`; `server/main.py:36-46` | Confirmat | S |
| CAP-016 | CORS `*`, `/docs` expus, fără logare sau metrici | Low | AppSec | `server/main.py:21-27`; `audio_server.py:142-149` | Confirmat | S |
| CAP-017 | Lanț de aprovizionare și igiena repo-ului | Low | Supply chain | `server/requirements.txt`, `agent_lab/requirements.txt`, `.venv`, `audio_engine/tmp_encoded/` | Confirmat | S |

CVSS v4.0 nu e foarte relevant pentru un prototip care rulează local. Severitățile reflectă exploatabilitatea realistă sub H1.

### 4.1 Checklistul Fazei 1

| # | Punct | Rezultat |
|---|---|---|
| 1 | Verificare exclusiv pe server | **Problemă**: serverul calculează verdictul, dar consumatorul lui e clientul (CAP-001) |
| 2 | Scurgerea soluției | **Problemă**: răspunsurile audio sunt în sursă (CAP-006); curba de distanță e trimisă clientului (CAP-005). Pozițiile țintei nu sunt trimise: OK |
| 3 | Generare predictibilă / spațiu mic | **Problemă** la audio (CAP-006). Loop: spațiu mare, generator PCG64 neseedat determinist (CAP-014, Low) |
| 4 | Replay / unică folosință | OK în general (`used`); cursă teoretică (CAP-013) |
| 5 | Clearance reutilizabil | N/A: nu se emite clearance, fiecare formular cere un gate nou. Ca efect secundar, fricțiune mare |
| 6 | Expirare | **Problemă**: TTL de 900 s, impus doar la curățare (CAP-008) |
| 7 | Legarea de context | **Problemă**: nicio legare de site, acțiune sau mod (CAP-001, CAP-003) |
| 8 | Integritate criptografică | **Problemă**: nu există token și nimic nu e semnat (CAP-001) |
| 9 | Limite de încercări / rate limiting | **Problemă**: doar în client (CAP-007); niciuna pe API (CAP-009) |
| 10 | Fail-open | Parțial OK: serverul căzut nu lasă formularul să treacă. Dar oprirea extensiei e un fail-open voluntar (CAP-007), iar căderea serverului e numărată ca eșec (CAP-015). Nu există chei de test sau bypass-uri de dezvoltare pe server: OK |
| 11 | Oracole | **Problemă** (CAP-005) |
| 12 | Relay | Nu se verifică faptul că mediul care rezolvă e același cu cel care execută. Sub H1, „relay-ul” către omul real e de fapt comportamentul dorit |
| 13 | Încadrare / postMessage | **Problemă** (CAP-010, CAP-011) |
| 14 | Alternativa accesibilă | **Problemă**: ambele alternative sunt mai slabe decât calea principală (CAP-002, CAP-006) |
| 15 | Ordinea pașilor | Parțial: verificarea fără stream e respinsă (OK), dar e acceptată înainte ca stream-ul să se fi putut termina (CAP-004) |
| 16 | Telemetria din client | **Problemă** (CAP-004) |
| 17 | Multi-tenant | N/A |

## 5. Detaliul finding-urilor

### CAP-001: Verdict nesemnat, aplicat exclusiv în client
- **Severitate:** Critical · **Categorie:** Logică CAPTCHA · **Status:** Confirmat
- **Locație:** `extension/content.js:63-96`, `extension/gate.js:290-296`, `server/main.py:494-506`
- **Dovadă:** serverul întoarce un dicționar simplu `{"verdict": "human", ...}`, fără semnătură sau token. `gate.js` îl transformă în `postMessage({type:'verified'})`, iar `content.js` apelează `form.requestSubmit()`. Nimic din afara browserului nu mai verifică ceva.
- **Scenariu:** un agent T1 care controlează browserul influențează direct starea pe baza căreia extensia ia decizia. Orice componentă care răspunde cu `verdict: human` e acceptată.
- **Impact:** sub H1, protecția se reduce la cât de greu îi e agentului să atingă interfața; nu e o garanție criptografică.
- **Remediere:** (a) Server: emite un token v2 de scurtă durată, de unică folosință, semnat cu Ed25519 sau HMAC-SHA-256 printr-o bibliotecă matură (`cryptography` / PyNaCl), legat de `challenge_id`, mod, host și acțiune. Se adaugă alături de verdictul existent, fără să schimbe formatul actual (fișier nou + extensie aditivă). (b) Pentru acțiunile sensibile, confirmarea umană prin WebAuthn cu `userVerification: "required"`, verificată pe server (strategic, §7). (c) Site-urile care vor să participe pot verifica tokenul server-to-server, după modelul siteverify.
- **Referințe:** CWE-602, CWE-345; OWASP Bot Management Cheat Sheet.
- **Test de regresie:** `poc/test_server_properties.py::test_cap_001_*` (cere un token în răspuns).

### CAP-002: Modul „tastatură” trece fără percepție vizuală
- **Severitate:** Critical · **Categorie:** Rezistență AI · **Status:** Confirmat prin analiza codului
- **Locație:** `server/main.py:114-120` (intervalele salturilor), `509-593` (`_evaluate_accessible`)
- **Dovadă:** momentele salturilor sunt trase din intervale fixe, cunoscute din codul public. Fereastra de timp acceptată pentru o apăsare corectă e suficient de largă față de aceste intervale încât un răspuns care **nu se uită deloc la stimul** primește verdictul `human` cu probabilitate foarte mare. Pentru acest mod nu există nicio altă verificare (mișcare, consistență).
- **Scenariu:** un agent T1/T3 alege „Use the keyboard instead” și apasă tasta după un program de timp, fără să proceseze cadrele. Asta anulează exact proprietatea (coerența temporală) care face modul principal greu pentru agenții multimodali. Am omis intenționat parametrii concreți.
- **Impact:** ocolirea întregului gate pentru orice formular, cu cost aproape zero.
- **Remediere:** (1) Leagă răspunsul de conținutul vizual: de exemplu, utilizatorul indică și *zona* în care a apărut cercul (cadran, între 4 și 9 opțiuni), nu doar momentul. (2) Randomizează numărul de salturi (inclusiv „zero salturi”) și distribuția lor, cu momente-capcană. (3) Folosește un prag statistic: măsoară pe server rata de succes a unui răspuns aleator uniform și impune ca ea să fie sub 1%. (4) Sub H1, alternativa accesibilă cea mai robustă e WebAuthn cu UV, nu un alt puzzle perceptual (CAP-018).
- **Referințe:** W3C „Inaccessibility of CAPTCHA”; WCAG 2.2 SC 3.3.8; [COGNITION, USENIX Security 2026](https://www.usenix.org/conference/usenixsecurity26/presentation/wang-junyu).
- **Test de regresie (Faza 6):** un test statistic care trimite răspunsuri aleatoare, independente de provocare, și cere o rată de trecere sub 1%. Testul e defensiv: măsoară, nu optimizează.

### CAP-003: Modul de verificare nu e legat de provocare
- **Severitate:** High · **Status:** Confirmat (test)
- **Locație:** `server/main.py:176-184` (stochează `"mode": req.mode`), `616-618` (folosește `req.mode` din cererea de verificare)
- **Dovadă:** `session["mode"]` nu e citit nicăieri.
- **Scenariu:** o provocare cerută în modul standard poate fi verificată în alt mod, adică pe calea cea mai slabă.
- **Remediere:** respinge verificarea dacă `req.mode != session["mode"]` (extensie aditivă, middleware de validare).
- **Test:** `test_cap_003_verify_rejects_mode_other_than_challenge_mode`.

### CAP-004: Telemetrie auto-raportată, nelegată de timp
- **Severitate:** High · **Status:** Confirmat (test)
- **Locație:** `server/main.py:57-73` (modelele `PointerSample`, `EnvInfo`), `295-506`, `607-614`; `extension/loop_player.js:110-180`
- **Dovadă:** indexul de cadru `f` al fiecărui eșantion, eșantioanele în sine și `env.webdriver` vin toate de la client. Verificarea e acceptată cât timp `stream_state` e `streaming`, deci înainte ca stream-ul să se fi putut termina. Nu există nicio legătură între momentul livrării cadrelor de către server și momentele raportate.
- **Dovezi empirice din repo:** botul `framediff` al echipei a obținut 15/15 verdicte `human` (rulările `20261205-213858` până la `214318`). După introducerea euristicilor de mișcare, eșecurile lui au fost atribuite doar unor caracteristici raportate de client („prea lin”, „prea puține evenimente”, `webdriver`); vezi `runs/20261206-012607_framediff/trial_01/result.json`. Aceste caracteristici sunt sub controlul clientului.
- **Scenariu (conceptual):** un atacator T2/T4 primește toate cadrele, le poate analiza în afara timpului real și controlează complet telemetria pe care o trimite.
- **Remediere:** (1) Server: respinge verificarea până nu a trecut durata stream-ului plus un prag, și după o fereastră maximă (aditiv). (2) Server: tratează telemetria ca semnal slab, nu ca dovadă. (3) Opțional, legare temporală: serverul înregistrează momentul trimiterii fiecărui cadru, iar clientul trimite eșantioanele în flux pe același WebSocket, ca serverul să compare cu timpul propriu. (4) Pe termen lung, pentru acțiunile sensibile, dovada umană vine din WebAuthn UV (§7).
- **Referințe:** CWE-602, CWE-807; OWASP Bot Management Cheat Sheet („client-side signals can be spoofed”).
- **Test:** `test_cap_004_verify_rejects_before_stream_could_have_finished`.

### CAP-005: Răspunsul de verificare e un oracol
- **Severitate:** Medium · **Status:** Confirmat (test)
- **Locație:** `server/main.py:308-330` (`curve` cu distanța față de țintă la fiecare 50 ms), `494-506` (`reasons`, `metrics.motion`)
- **Impact:** un atacator T4 află exact ce euristică a picat și primește etichete pentru traiectoria țintei, ceea ce scurtează mult ciclul de adaptare. Istoricul `agent_lab/runs` arată chiar acest ciclu.
- **Remediere:** un flag `BUCLA_MINIMAL_RESPONSE`: în modul activ, răspunsul public conține doar `verdict` și, opțional, un mesaj generic. Detaliile merg în logurile serverului. Formatul vechi se păstrează pentru laborator (flag oprit). Varianta in-place minimă aici e un middleware care filtrează răspunsul.
- **Referințe:** CWE-203, CWE-209.
- **Test:** `test_cap_005_verify_response_exposes_no_scoring_internals`.

### CAP-006: Audio, spațiu de 5 răspunsuri, publice
- **Severitate:** High · **Status:** Confirmat (test); transformarea favorabilă ASR e Suspect
- **Locație:** `audio_engine/audio_server.py:20-26`, `86`; `audio_engine/encode_audio.m:2`, `73-91`
- **Dovadă:** `SECRET_TRANSCRIPTS` are 5 cuvinte, în clar, în repo-ul public. Un răspuns ales orb trece cu probabilitatea de 1/5 per încercare. În plus, comentariul de pe linia 2 a encoderului arată că zgomotul e pus deasupra benzii pe care o folosesc modelele ASR obișnuite. Scramblingul de fază păstrează magnitudinea spectrală pe care o folosesc modelele ASR. Ambele aspecte trebuie măsurate (`test_bots.py` există, dar nu am rulat Whisper: descărcarea modelelor ar fi o dependență nouă).
- **Remediere:** scoate modul audio din fluxurile sensibile (flag). Dacă rămâne: vocabular mare, generat per provocare și nepăstrat în repo, eventual secvențe de cifre generate cu CSPRNG. Atenție însă: ASR-ul modern face orice provocare audio de tip transcriere ușoară pentru T2. Sub H1, alternativa recomandată e WebAuthn UV.
- **Test:** `test_cap_006_audio_answer_space_is_not_tiny`.

### CAP-007: Setări și contoare de securitate modificabile din browser; API pe HTTP
- **Severitate:** High · **Status:** Confirmat
- **Locație:** `extension/popup.js:18-31` (`shieldEnabled`, `apiBase`), `extension/background.js:13-20`, `140-145` (`CLEAR_LOCKOUTS`), `extension/gate.js:25-35` (contorul `gateFailures` în `chrome.storage.local`)
- **Dovadă:** toate controalele stau în `chrome.storage.local` și pot fi schimbate din popup sau din paginile extensiei. Adresa API-ului e implicit `http://127.0.0.1:8000`, fără TLS și fără validare. Verdictul nu e semnat (CAP-001).
- **Scenariu:** un agent T1/T3 care conduce browserul poate folosi aceleași elemente de interfață ca utilizatorul.
- **Remediere:** (1) `storage.managed_schema` în manifest, iar valorile din `chrome.storage.managed` au prioritate; administratorul (sau utilizatorul, prin politica locală a OS-ului) blochează `shieldEnabled` și `apiBase` ([Chrome ExtensionSettings](https://support.google.com/chrome/a/answer/9867568)). (2) Instalare forțată prin `ExtensionSettings`, ca extensia să nu poată fi eliminată. (3) Contorul de eșecuri și blocările ținute și pe server. (4) HTTPS obligatoriu pentru orice `apiBase` diferit de localhost, plus verificarea tokenului semnat (CAP-001).
- **Referințe:** CWE-284, CWE-345, CWE-807.
- **Teste:** `test_cap_007_*` din `poc/test_extension_properties.py`.

### CAP-009: Epuizarea resurselor
- **Severitate:** High · **Status:** Confirmat (test + măsurare)
- **Măsurat local** (`poc/measure_resources.py`): ~140 ms CPU și ~445 KB memorie per provocare, păstrate până la 900 s. Sesiunile se curăță doar când se creează o provocare nouă. La 10 cereri/s rezultă ~9.000 de sesiuni, adică ~3,9 GB RAM, iar un singur nucleu se saturează la ~7 cereri/s.
- **Alte puncte:** nu există rate limiting; liste `samples`/`key_frames` și `answer` nelimitate (testele `test_cap_009_*`); câte un proces Octave per cerere audio (`audio_server.py:54`, `65`), fără timeout și fără limită de concurență; WebSocket-ul poate fi ținut deschis 900 s (`STREAM_START_TIMEOUT_SEC`); CORS `*` permite oricărui site să genereze trafic din browserele vizitatorilor.
- **Impact:** căderea serviciului blochează toate formularele utilizatorilor extensiei (CAP-015).
- **Remediere:** un middleware de rate limiting per IP (sau un reverse proxy cu `limit_req`), un plafon pentru `SESSIONS`, eliberarea cadrelor după stream, `max_length` pe câmpuri (Pydantic `Field(max_length=...)`), `timeout=` pe subprocese, un semafor pentru Octave și timeout de start pentru WebSocket de 10–15 s.
- **Referințe:** CWE-400, CWE-770, CWE-799; OWASP API4:2023.

### CAP-012: Interceptarea acoperă doar evenimentul `submit` din documentul principal
- **Severitate:** High · **Status:** Confirmat (cod) / parțial Suspect
- **Locație:** `extension/content.js:74-96`; `manifest.json:23-41` (fără `all_frames`)
- **Dovadă:** gate-ul se declanșează doar la evenimentul `submit` capturat pe `document`. Specificația HTML permite trimiteri care nu emit acest eveniment. Cererile făcute din JavaScript nu sunt formulare. Evenimentul `submit` nu traversează granițele shadow DOM, iar content script-ul nu rulează în subframe-uri.
- **Impact:** o parte mare din acțiunile web moderne nu trec deloc prin gate.
- **Remediere:** limitarea e de fond: o extensie nu poate intercepta fiabil toate „acțiunile” unei pagini. Cel mult se poate: `all_frames: true`, ascultători pe shadow root-uri deschise și, opțional, `declarativeNetRequest` pentru cererile POST spre domenii sensibile configurate. Soluția robustă e ca site-urile sensibile să ceară ele însele o dovadă (CAP-001 c) sau o ceremonie WebAuthn.
- **Test (Faza 6):** un test Playwright local, pe `demo.html`, care enumeră căile de trimitere și raportează acoperirea, ca metrică.

### CAP-008: TTL-ul nu e impus la verificare
- **Severitate:** Medium · **Locație:** `server/main.py:76-80`, `596-604` · **Status:** Confirmat (test)
- Verificarea nu compară `created_at` cu TTL-ul, iar curățarea rulează doar la crearea unei provocări noi. Practic, timpul de rezolvare e nelimitat, ceea ce permite analiza offline (CAP-004). Remediere: fereastra de verificare impusă pe server (de exemplu, durata stream-ului + 30 s). **Test:** `test_cap_008_verify_enforces_session_ttl`.

### CAP-010: postMessage fără verificarea originii
- **Severitate:** Medium · **Status:** codul confirmat; exploatabilitatea e Suspect (necesită test în browser)
- `content.js:63-72` verifică doar `e.source === frameEl.contentWindow`, nu și `e.origin`. `gate.js:22` trimite mesajul către `'*'`. Identitatea ferestrei sursă nu garantează și originea documentului încărcat în acel moment în iframe. Remediere: verificarea `e.origin === chrome.runtime.getURL('').slice(0, -1)`, plus țintă explicită la `postMessage`, sau un `MessageChannel` creat de extensie. Modificare in-place minimă. **Referințe:** CWE-346.

### CAP-018: Accesibilitate și confidențialitate
- **Severitate:** Medium · **Status:** Suspect, necesită revizuire de specialitate
- Toate modurile cer vedere (modurile vizuale) sau auz (audio), plus reacții sub o secundă, într-o fereastră fixă de 5 s. Asta intră în tensiune cu WCAG 2.2 SC 2.2.1 (timp ajustabil) și cu nota W3C despre CAPTCHA. Zgomotul binar la 60 fps trebuie evaluat pentru SC 2.3.1 (fără flash-uri) cu un instrument de tip PEAT; nu l-am evaluat. Gate-ul apare la **fiecare** formular de pe **orice** site, cu fricțiune foarte mare.
- GDPR/ePrivacy: traiectoriile mouse-ului (semnal comportamental) și informații despre dispozitiv (`webdriver`, `touch`) pleacă spre server; content script-ul rulează pe toate site-urile. Serverul nu le stochează după verificare (OK). E nevoie de revizuire juridică pentru art. 5(3) ePrivacy (EDPB Guidelines 2/2023) și de o evaluare DPIA dacă produsul ajunge la utilizatori. [de verificat juridic]

### CAP-011, CAP-013 – CAP-017 (Low)
- **CAP-011:** `gate.html`, `blocked.html` etc. sunt accesibile oricărui site, fără `use_dynamic_url`. Asta permite detectarea extensiei (fingerprinting), încadrarea gate-ului de orice site și influențarea contorului de eșecuri per host (parametrul `host` vine din URL). Remediere: `use_dynamic_url: true`, plus contorul ținut pe server.
- **CAP-013:** handlerele sincrone rulează în threadpool; între `if session["used"]` și `session["used"] = True` există o fereastră teoretică. Remediere: un `threading.Lock` per sesiune sau `dict.pop` atomic.
- **CAP-014:** `np.random.default_rng()` (PCG64) și `random.choice` (Mersenne Twister) nu sunt CSPRNG. Impactul e mic, pentru că fiecare provocare are un generator nou, seedat din entropia OS-ului. Recomandare: `secrets` / `numpy.random.Generator(PCG64(secrets.randbits(128)))` pentru parametrii secreți (salturi), CSPRNG pentru alegerea audio.
- **CAP-015:** o eroare de rețea la verificare devine `retry` și incrementează eșecurile (`gate.js:198-203`, `299-300`). Trei căderi ale serverului înseamnă că utilizatorul legitim e blocat 10 minute. Variabilele `BUCLA_*` nu sunt validate (de exemplu, o durată foarte mică strică provocarea).
- **CAP-016:** CORS `*` (fără credențiale, deci fără furt de date), `/docs` și `/openapi.json` expuse, nicio logare a verdictelor sau anomaliilor (OWASP A09).
- **CAP-017:** dependențe nefixate (`>=`), fără lockfile Python sau hash-uri; `.venv` conține pachete care nu apar în requirements (`anthropic`, `httpx2`), iar `faster_whisper` lipsește. Nu există CI, nu există teste automate (șterse în `1df10ad`), README-ul e depășit, iar fișiere generate (`audio_engine/tmp_encoded/*.wav`) sunt în git. Nu am găsit secrete în arbore sau în istoric.

## 6. Rezistența la agenți AI

### 6.1 Clasificarea mecanismelor
- **M1:** urmărirea vizuală a unui cerc vizibil doar prin coerența mișcării (perceptual-temporal, interacțiune)
- **M2:** apăsare de tastă la salt (perceptual-temporal, interacțiune minimă)
- **M3:** transcriere audio (perceptual)
- **M4:** euristici comportamentale pe telemetria clientului (invizibil, bazat pe semnale)
- **M5:** aplicarea în client și blocarea locală (control de mediu)

### 6.2 Matricea mecanism × T0–T4 (sub H1)

| | T0 | T1 (CDP) | T2 (solver dedicat) | T3 (computer use) | T4 (adaptiv) |
|---|---|---|---|---|---|
| M1 | N/A pentru formular | Mică: atacatorul controlează și telemetria (CAP-004) | Mică: diferența de cadre e o tehnică clasică; laboratorul o demonstrează | **Medie-Mare**: un singur cadru nu conține informația, iar agenții pe capturi de ecran au latență de ordinul secundelor | Mică |
| M2 | N/A | Mică (CAP-002) | Mică | Mică (CAP-002) | Mică |
| M3 | N/A | Mică | Mică (ASR + spațiu de 5) | Mică-Medie | Mică |
| M4 | N/A | Mică (valori raportate de client) | Mică | Medie (agenții nu falsifică intenționat) | Mică |
| M5 | N/A | Mică (CAP-007, CAP-012) | N/A | Mică-Medie (poate folosi popup-ul) | Mică |

Justificare pentru celula M1 × T3: rulările `local:gemini-*` din `agent_lab/runs` au 0 verdicte `human` din ~8 încercări. Rezultatul e consecvent cu lucrările care arată că modelele multimodale au dificultăți la consistența între cadre ([COGNITION](https://arxiv.org/abs/2512.02318); „Time Blindness”, CVPR 2026, în folderul părinte). E singurul punct cu adevărat solid al designului. Aceeași literatură avertizează însă că acest decalaj e temporar.

### 6.3 Auto-testul controlat
Nu am încercat să construiesc sau să rulez un solver propriu. Repo-ul conține deja dovezi empirice (botul `framediff`, rulările cu Gemini), iar un solver suplimentar n-ar fi schimbat concluziile. Testele din `poc/` verifică proprietățile de securitate, nu ocolirea.

### 6.4 Analiza economică
Sub H1, atacatorul nu e de obicei un fraudator care calculează costul per rezolvare, ci un agent (bine intenționat, prea zelos sau manipulat prin prompt injection) care încearcă să-și termine sarcina. Pentru el, costul ocolirii e dat de cel mai ieftin drum: CAP-002, CAP-007 și CAP-012 au cost aproape zero. Valoarea acțiunii protejate (plăți, mesaje, ștergeri) poate fi mare. Costul pentru utilizatorul legitim e ridicat: ~10 s per formular, la fiecare formular.

### 6.5 Agentul legitim care acționează pentru om
Recomandare de politică:
- Agentul poate lucra, dar **acțiunile sensibile cer confirmare umană prin WebAuthn UV**. Ceremonia cere gest de utilizator și verificare biometrică sau PIN la nivelul OS-ului, pe care un agent nu le poate produce singur ([FIDO Alliance, 2026](https://fidoalliance.org/authenticate-2026-day-3-trusting-the-transaction-in-the-agentic-economy/)).
- Agenții identificați criptografic pot primi un drum oficial. [Web Bot Auth](https://datatracker.ietf.org/wg/webbotauth/about/) e încă draft de working group (`draft-ietf-webbotauth-httpsig-protocol-01`, 2026-10-29), deci e bun pentru experimente, nu pentru dependențe ferme.
- Gate-ul ar trebui declanșat **după risc** (domenii sau acțiuni sensibile configurate de utilizator), nu la orice formular.

## 7. Arhitectura-țintă pe straturi

```mermaid
flowchart TB
    subgraph Browser
      CS[content.js<br/>interceptare + all_frames] --> GATE[gate]
      POL[chrome.storage.managed<br/>politici blocate] -.-> CS
      GATE -->|risc scăzut| PZ[puzzle M1 ca fricțiune]
      GATE -->|acțiune sensibilă| WA[WebAuthn UV<br/>passkey / biometrie / PIN]
    end
    subgraph Server
      RL[rate limit + plafoane] --> HYG[igienă protocol:<br/>mod legat, TTL, timp minim,<br/>payload limitat, răspuns minimal]
      HYG --> SC[scoring + logare/metrici]
      SC --> TOK[token v2 semnat Ed25519<br/>scurt, unic, legat de host+acțiune]
      WA --> RP[verificare WebAuthn RP]
      RP --> TOK
    end
    PZ --> RL
    TOK --> CS
    TOK -.siteverify opțional.-> SITE[site-uri participante]
```

**Build vs. buy (sub H1)**

| Opțiune | Acoperire H1 | Observații |
|---|---|---|
| Turnstile / reCAPTCHA (Google Cloud Fraud Defense) / hCaptcha / Friendly Captcha | Slabă: protejează **site-ul**, nu utilizatorul de propriul agent | Utile dacă produsul pivotează spre H2. Transferurile de date în afara UE trebuie analizate (Friendly Captcha e furnizor UE) [de verificat: prețuri actuale] |
| Bot management (Cloudflare, DataDome, HUMAN, Kasada, Akamai, F5, Arkose) | Slabă sub H1 | Pentru H2; cost și lock-in ridicate |
| PoW (ALTCHA, mCaptcha) | Nulă sub H1 | Scumpește scara, nu dovedește prezența umană |
| WebAuthn UV (biblioteca `py_webauthn` sau echivalent matur) | **Mare** pentru acțiunile sensibile | Standard W3C, acces fără puzzle, fără cost per utilizare. Limită: dovedește prezența unui om autorizat, nu „umanitatea” la crearea unui cont |
| Politici Chrome Enterprise (ExtensionSettings, managed storage) | Mare pentru integritatea setărilor | Necesită un dispozitiv gestionat sau politici locale ale OS-ului |
| Build propriu (puzzle M1 îmbunătățit) | Medie vs T3, mică vs T2 | Strat de fricțiune și cercetare; nu poate fi singurul strat |

## 8. Roadmap

**Quick wins (≤ 1 săptămână; aditive, cu flag-uri în modul observare)**
1. Middleware de igienă pe `/api/loop/verify`: mod legat, TTL, timp minim scurs (CAP-003, CAP-004, CAP-008)
2. Limite de payload, plafon de sesiuni, timeout-uri pentru Octave și WebSocket (CAP-009)
3. Rate limiting per IP pe generare și verificare (CAP-009)
4. Răspuns minimal controlat de flag (CAP-005)
5. Verificarea originii la postMessage și `use_dynamic_url` (CAP-010, CAP-011)
6. Logare structurată a verdictelor și anomaliilor (CAP-016)

**Termen mediu (1–4 săptămâni)**
7. Token v2 semnat Ed25519, emis alături de verdict (CAP-001)
8. `managed_schema` + `chrome.storage.managed` pentru `shieldEnabled` și `apiBase`; contoare de eșecuri pe server (CAP-007)
9. Modul „tastatură” legat de conținutul vizual, plus testul statistic (CAP-002)
10. Audio scos din fluxurile sensibile, apoi reproiectat sau eliminat (CAP-006)
11. Gate declanșat după risc (listă de domenii sau acțiuni sensibile)
12. Lockfile Python, CI cu testele din `security-audit/poc/` (CAP-017)

**Strategic (1–3 luni)**
13. Confirmare WebAuthn UV pentru acțiunile sensibile (§7)
14. Ghid de implementare gestionată (ExtensionSettings force-install, politici de blocare)
15. Evaluare de accesibilitate (inclusiv flash) și revizuire juridică GDPR/ePrivacy (CAP-018)
16. Drum oficial pentru agenți identificați (Web Bot Auth, când se stabilizează)

## 9. Monitorizare și testare continuă
- **Metrici:** rata de verdicte `human`/`retry`/`bot` per mod; distribuția timpilor de reacție și a timpului total; rata de verificări respinse de igiena protocolului (din modul observare); rata cererilor per IP; dimensiunea `SESSIONS`; latența generării.
- **Alerte:** creșterea bruscă a ratei `human` într-un mod; ponderea modurilor alternative; atingerea plafoanelor de rată sau de sesiuni.
- **Red teaming:** rularea `agent_lab` (framediff + un agent multimodal actual) la fiecare schimbare a scorului. Rezultatul se compară cu un baseline uman; pragul de regresie e rata botului.

## 10. Acoperire, întrebări deschise, limite
- **Nu am rulat:** Semgrep, gitleaks, pip-audit sau Trivy (ar fi însemnat instalări noi); Whisper pe audio (descărcare de modele); teste în browser pentru CAP-010 și CAP-012.
- **Nu am verificat:** flash-urile (SC 2.3.1); prețurile și disponibilitatea în UE ale serviciilor gestionate; dacă WebAuthn funcționează direct din paginile `chrome-extension://` sau necesită o origine web dedicată [de verificat].
- **Întrebări:** pe ce branch se face Faza 6 (`security-fixes` există deja, identic cu `main`)? Produsul rămâne strict H1 sau va servi și site-uri (H2)?

## 11. Planul pentru Faza 6 (aștept aprobarea)

Toate flag-urile au implicit valoarea `observe` (doar logare). Rollback: flag pe `off` sau `git revert` pe commit-ul respectiv.

| # | Schimbare | Rezolvă | Tip | Fișiere | Flag | Risc de regresie |
|---|---|---|---|---|---|---|
| 1 | `server/hardening.py`: middleware pe `/api/loop/verify` (mod legat, TTL, timp minim) | CAP-003, CAP-004, CAP-008 | fișier nou + **1 linie de înregistrare** în `main.py` | `server/hardening.py`, `server/main.py` | `BUCLA_VERIFY_HYGIENE=off\|observe\|enforce` | Mic: în modul observare nu schimbă răspunsul |
| 2 | Limite de payload (content-length + număr de elemente) în același middleware | CAP-009 | aditiv | `server/hardening.py` | `BUCLA_PAYLOAD_LIMITS` | Mic |
| 3 | Rate limiting în memorie per IP + plafon de sesiuni | CAP-009 | aditiv | `server/hardening.py` | `BUCLA_RATE_LIMIT` | Mediu (prag) |
| 4 | Răspuns minimal | CAP-005 | aditiv (middleware de răspuns) | `server/hardening.py` | `BUCLA_MINIMAL_RESPONSE=off` (laboratorul are nevoie de detalii) | Mic |
| 5 | Logare structurată a verdictelor | CAP-016 | aditiv | `server/hardening.py` | mereu activă | Mic |
| 6 | `timeout=` pe subprocesele Octave | CAP-009 | **in-place minim** (2 linii) | `audio_engine/audio_server.py` | — | Mic; trebuie aprobat separat |
| 7 | Verificarea `e.origin` + țintă explicită la postMessage | CAP-010 | **in-place minim** | `extension/content.js`, `extension/gate.js` | — | Mic; trebuie aprobat separat |
| 8 | `use_dynamic_url: true` | CAP-011 | **in-place** (manifest) | `extension/manifest.json` | — | Mic; trebuie aprobat separat |
| 9 | Token v2 semnat, alături de verdict | CAP-001 | fișier nou + câmp nou în răspuns | `server/tokens.py` | `BUCLA_TOKEN_V2` | Mic; **dependență nouă** (`cryptography`), trebuie aprobată |
| 10 | `managed_schema` + citire `chrome.storage.managed` | CAP-007 | fișier nou + cheie nouă în manifest + punct de conectare | `extension/managed_schema.json`, `manifest.json`, `content.js` | politica însăși | Mic |

**Baseline:** nu există teste existente de rulat. Ca baseline voi rula testele din `security-audit/poc/` (toate pică acum, așa cum e de așteptat) și opțional o rulare `agent_lab` locală.

**Recomandare pentru enforce direct:** schimbările 1 (modul legat) și 2 pot trece direct pe `enforce`, fiindcă nu afectează niciun client legitim (extensia trimite deja modul corect și payload-uri mici). Restul pornesc în modul `observe`.

## Surse (consultate la 2026-12-06)
- [IETF webbotauth WG](https://datatracker.ietf.org/wg/webbotauth/about/) · [draft-ietf-webbotauth-httpsig-protocol](https://datatracker.ietf.org/doc/draft-ietf-webbotauth-httpsig-protocol/)
- [Chrome ExtensionSettings policy](https://support.google.com/chrome/a/answer/9867568) · [Set app and extension policies](https://support.google.com/chrome/a/answer/9039146)
- [COGNITION, USENIX Security 2026](https://www.usenix.org/conference/usenixsecurity26/presentation/wang-junyu) · [arXiv 2512.02318](https://arxiv.org/abs/2512.02318) · [Open CaptchaWorld, arXiv 2505.24878](https://arxiv.org/abs/2505.24878)
- [OWASP Bot Management and Anti-Automation Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Bot_Management_and_Anti-Automation_Cheat_Sheet) · [OWASP ASVS](https://owasp.org/www-project-asvs/) (numerotarea V2.4 din 5.0 trebuie confirmată în fișierele oficiale)
- [FIDO Alliance: Trusting the transaction in the agentic economy (2026)](https://fidoalliance.org/authenticate-2026-day-3-trusting-the-transaction-in-the-agentic-economy/) · [1Password: user verification](https://1password.com/blog/user-verification-passkeys)
