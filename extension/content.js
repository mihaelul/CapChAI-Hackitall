(async () => {
  const { LoopPlayer, renderResponseCurve } = await import(
    chrome.runtime.getURL('loop_player.js')
  );

  let hostEl = null;
  let shadow = null;
  let player = null;
  let currentChallenge = null;
  let currentAudioChallengeId = null;
  let currentAudioUrl = null;
  let currentMode = 'standard';
  let pendingForm = null;

  function loadSettings() {
    return new Promise((resolve) => {
      chrome.storage.local.get(['shieldEnabled', 'preferredMode'], (data) => {
        currentMode = data.preferredMode === 'accessible' ? 'accessible' : 'standard';
        resolve(data.shieldEnabled !== false);
      });
    });
  }

  function cleanupAudio() {
    if (currentAudioUrl) {
      URL.revokeObjectURL(currentAudioUrl);
      currentAudioUrl = null;
    }
    currentAudioChallengeId = null;
  }

  function destroyGate() {
    if (player) {
      player.destroy();
      player = null;
    }
    cleanupAudio();
    if (hostEl) {
      hostEl.remove();
      hostEl = null;
      shadow = null;
    }
  }

  async function buildGateUI() {
    if (hostEl) destroyGate();

    hostEl = document.createElement('div');
    hostEl.id = 'bucla-2080-gate';
    hostEl.setAttribute('data-testid', 'bucla-gate');
    shadow = hostEl.attachShadow({ mode: 'open' });

    const cssUrl = chrome.runtime.getURL('overlay.css');
    shadow.innerHTML = `
      <link rel="stylesheet" href="${cssUrl}" />
      <div class="bm-backdrop">
        <div class="bm-modal" role="dialog" aria-modal="true" aria-label="Bucla 2080 — Verificare Umană">
          <div class="bm-header">
            <div>
              <div id="bm-instr-top" class="bm-instr-small"></div>
              <div id="bm-instr-main" class="bm-instr-big"></div>
              <div id="bm-instr-sub" class="bm-instr-sub"></div>
            </div>
            <button id="bm-close" type="button" class="bm-close" title="Anulează">✕</button>
          </div>

          <div class="bm-stage">
            <div class="bm-canvas-wrap">
              <canvas id="bm-canvas" data-testid="loop-canvas" class="bm-canvas"></canvas>
              <div id="bm-start-overlay" class="bm-start-overlay">
                <button id="bm-start-btn" data-testid="loop-start-btn" type="button" class="bm-anchor">
                  <span class="bm-checkbox"></span>
                  <span id="bm-start-label" class="bm-anchor-label">Nu sunt robot</span>
                  <span class="bm-anchor-brand"><span class="bm-anchor-logo">◈</span>Bucla 2080</span>
                </button>
              </div>
            </div>

            <div id="bm-audio-panel" style="display:none;flex-direction:column;gap:10px;padding:14px;background:rgba(15,23,42,0.75);border:1px solid #1e293b;border-radius:10px;">
              <div style="font-size:12px;color:#cbd5e1;">Ascultă semnalul codificat sub-Nyquist și introdu fraza detectată:</div>
              <audio id="bm-audio-player" controls style="width:100%;height:36px;"></audio>
              <input id="bm-audio-input" type="text" placeholder="Introdu fraza decodificată..." style="padding:9px 12px;border-radius:6px;border:1px solid #334155;background:#0f172a;color:#f8fafc;font-size:13px;outline:none;" />
              <button id="bm-audio-submit" type="button" style="width:100%;padding:10px;border:none;border-radius:6px;background:#0891b2;color:#f8fafc;font-weight:600;cursor:pointer;">Verifică Răspunsul Audio</button>
            </div>

            <div class="bm-progress-track"><div id="bm-progress" class="bm-progress-bar"></div></div>
            <div id="bm-hint" class="bm-hint"></div>
          </div>

          <div id="bm-verdict" data-testid="loop-verdict" class="bm-verdict bm-hidden">
            <div class="bm-verdict-head">
              <span id="bm-verdict-title"></span>
              <span id="bm-verdict-score"></span>
            </div>
            <canvas id="bm-curve" class="bm-curve-canvas bm-hidden"></canvas>
            <ul id="bm-verdict-reasons"></ul>
            <div id="bm-retry-bar" class="bm-retry-bar bm-hidden">
              <button id="bm-retry-btn" data-testid="loop-retry-btn" type="button" class="bm-retry-btn">Încercare nouă</button>
            </div>
          </div>

          <div class="bm-footer">
            <div class="bm-tools">
              <button id="bm-reload" type="button" class="bm-icon" title="Challenge nou">
                <svg viewBox="0 0 24 24"><path d="M17.65 6.35A7.958 7.958 0 0 0 12 4c-4.42 0-7.99 3.58-7.99 8s3.57 8 7.99 8c3.73 0 6.84-2.55 7.73-6h-2.08A5.99 5.99 0 0 1 12 18c-3.31 0-6-2.69-6-6s2.69-6 6-6c1.66 0 3.14.69 4.22 1.78L13 11h7V4l-2.35 2.35z"/></svg>
              </button>
              <button id="bm-mode-accessible" data-testid="mode-accessible" type="button" class="bm-icon" title="Mod accesibil: tasta SPACE">
                <svg viewBox="0 0 24 24"><path d="M20 5H4c-1.1 0-1.99.9-1.99 2L2 17c0 1.1.9 2 2 2h16c1.1 0 2-.9 2-2V7c0-1.1-.9-2-2-2zm-9 3h2v2h-2V8zm0 3h2v2h-2v-2zM8 8h2v2H8V8zm0 3h2v2H8v-2zm-1 2H5v-2h2v2zm0-3H5V8h2v2zm9 7H8v-2h8v2zm0-4h-2v-2h2v2zm0-3h-2V8h2v2zm3 3h-2v-2h2v2zm0-3h-2V8h2v2z"/></svg>
              </button>
              <button id="bm-mode-standard" data-testid="mode-standard" type="button" class="bm-icon" title="Mod cu mouse-ul">
                <svg viewBox="0 0 24 24"><path d="M13 1.07V9h7c0-4.08-3.05-7.44-7-7.93zM4 15c0 4.42 3.58 8 8 8s8-3.58 8-8v-4H4v4zm7-13.93C7.05 1.56 4 4.92 4 9h7V1.07z"/></svg>
              </button>
              <button id="bm-mode-audio" data-testid="mode-audio" type="button" class="bm-icon" title="Provocare audio">
                <svg viewBox="0 0 24 24"><path d="M3 9v6h4l5 5V4L7 9H3zm13.5 3A4.5 4.5 0 0 0 14 7.97v8.05c1.48-.73 2.5-2.25 2.5-4.02zM14 3.23v2.06c2.89.86 5 3.54 5 6.71s-2.11 5.85-5 6.71v2.06c4.01-.91 7-4.49 7-8.77s-2.99-7.86-7-8.77z"/></svg>
              </button>
              <span class="bm-icon bm-info" title="Cercul există doar prin mișcare: textura lui alunecă invers față de fundal. Un singur cadru e doar zgomot.">
                <svg viewBox="0 0 24 24"><path d="M11 7h2v2h-2zm0 4h2v6h-2zm1-9C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm0 18c-4.41 0-8-3.59-8-8s3.59-8 8-8 8 3.59 8 8-3.59 8-8 8z"/></svg>
              </span>
            </div>
            <div id="bm-timer" class="bm-timer"></div>
          </div>
        </div>
      </div>
    `;

    document.documentElement.appendChild(hostEl);
    bindEvents();
    await fetchNewChallenge();
  }

  function updateModeUI() {
    const isStd = currentMode === 'standard';
    const isAcc = currentMode === 'accessible';
    const isAud = currentMode === 'audio';
    shadow.getElementById('bm-mode-standard').classList.toggle('bm-hidden', isStd);
    shadow.getElementById('bm-mode-accessible').classList.toggle('bm-hidden', isAcc);
    shadow.getElementById('bm-mode-audio').classList.toggle('bm-hidden', isAud);

    shadow.querySelector('.bm-canvas-wrap').style.display = isAud ? 'none' : '';
    shadow.querySelector('.bm-progress-track').style.display = isAud ? 'none' : '';
    shadow.getElementById('bm-audio-panel').style.display = isAud ? 'flex' : 'none';

    const texts = {
      standard: ['Ține cursorul pe cercul', 'care apare doar din mișcare', 'Când sare, mergi după el.'],
      accessible: ['Apasă tasta SPACE', 'de fiecare dată când cercul sare', 'Cercul apare doar din mișcare. Nu ai nevoie de mouse.'],
      audio: ['Ascultă mesajul audio', 'și scrie fraza auzită', 'Bariera Nyquist (>8.15 kHz) maschează semnalul pentru urechea umană.'],
    }[currentMode];
    shadow.getElementById('bm-instr-top').textContent = texts[0];
    shadow.getElementById('bm-instr-main').textContent = texts[1];
    shadow.getElementById('bm-instr-sub').textContent = texts[2];
    shadow.getElementById('bm-hint').textContent = '';
  }

  function setTimer(text, cls = '') {
    const el = shadow?.getElementById('bm-timer');
    if (!el) return;
    el.textContent = text;
    el.className = `bm-timer ${cls}`.trim();
  }

  async function fetchNewChallenge() {
    if (player) {
      player.destroy();
      player = null;
    }
    cleanupAudio();
    updateModeUI();
    shadow.getElementById('bm-verdict').classList.add('bm-hidden');
    shadow.getElementById('bm-progress').style.width = '0%';

    // --- MODUL AUDIO (Octave / Capcana Nyquist) ---
    if (currentMode === 'audio') {
      const submitBtn = shadow.getElementById('bm-audio-submit');
      const inputEl = shadow.getElementById('bm-audio-input');
      const audioEl = shadow.getElementById('bm-audio-player');

      inputEl.value = '';
      setTimer('');
      submitBtn.disabled = true;
      submitBtn.textContent = 'Se codifică sunetul pe server...';

      const resp = await chrome.runtime.sendMessage({ type: 'AUDIO_FETCH_CHALLENGE' });
      if (!resp?.ok) {
        submitBtn.disabled = false;
        submitBtn.textContent = 'Reîncearcă încărcarea audio';
        shadow.getElementById('bm-hint').textContent =
          `Serverul Audio nu răspunde (${resp?.error || 'offline'}).`;
        return;
      }

      const binary = atob(resp.data.audio_b64);
      const bytes = new Uint8Array(binary.length);
      for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
      const blob = new Blob([bytes], { type: resp.data.mime_type || 'audio/wav' });

      currentAudioUrl = URL.createObjectURL(blob);
      currentAudioChallengeId = resp.data.challenge_id;
      audioEl.src = currentAudioUrl;

      submitBtn.disabled = false;
      submitBtn.textContent = 'Verifică Răspunsul Audio';
      return;
    }

    // --- MODUL VIZUAL (Bucla 2080) ---
    shadow.getElementById('bm-start-overlay').classList.remove('bm-hidden');
    const startBtn = shadow.getElementById('bm-start-btn');
    const startLabel = shadow.getElementById('bm-start-label');
    startBtn.disabled = true;
    startLabel.textContent = 'Se generează...';
    setTimer('');

    const resp = await chrome.runtime.sendMessage({
      type: 'LOOP_FETCH_CHALLENGE',
      mode: currentMode,
    });

    if (!resp?.ok) {
      startBtn.disabled = false;
      startLabel.textContent = 'Reîncearcă conectarea';
      shadow.getElementById('bm-hint').textContent =
        `Serverul Bucla nu răspunde (${resp?.error || 'offline'}). Verifică URL-ul din popup.`;
      currentChallenge = null;
      return;
    }

    currentChallenge = resp.data;
    player = new LoopPlayer(shadow.getElementById('bm-canvas'), currentChallenge, {
      onProgress: (pct) => {
        const bar = shadow?.getElementById('bm-progress');
        if (bar) bar.style.width = `${pct}%`;
        const total = currentChallenge ? currentChallenge.frame_count / currentChallenge.fps : 5;
        setTimer(`${(((100 - pct) / 100) * total).toFixed(1).replace('.', ',')} s`);
      },
      onError: (message) => {
        if (player?.running) player.stop();
        const hint = shadow?.getElementById('bm-hint');
        if (hint) hint.textContent = `${message} Cere un challenge nou.`;
        setTimer('Eroare', 'bot');
      },
      onComplete: async (payload) => {
        setTimer('Se verifică…');
        const verifyResp = await chrome.runtime.sendMessage({
          type: 'LOOP_VERIFY',
          payload,
        });
        if (verifyResp?.ok) {
          showVerdict(verifyResp.data);
        } else {
          showVerdict({
            verdict: 'retry',
            score: 0,
            reasons: [`Eroare comunicare server: ${verifyResp?.error || 'unknown'}`],
            curve: [],
          });
        }
      },
    });

    startBtn.disabled = false;
    startLabel.textContent = 'Nu sunt robot';
    setTimer(`${(currentChallenge.frame_count / currentChallenge.fps).toFixed(1).replace('.', ',')} s`);
  }

  async function handleAudioSubmit() {
    if (!currentAudioChallengeId) {
      await fetchNewChallenge();
      return;
    }
    const inputEl = shadow.getElementById('bm-audio-input');
    const submitBtn = shadow.getElementById('bm-audio-submit');
    const answer = inputEl.value.trim();

    if (!answer) {
      shadow.getElementById('bm-hint').textContent = 'Introdu mai întâi textul mesajului.';
      return;
    }

    submitBtn.disabled = true;
    submitBtn.textContent = 'Octave validează răspunsul...';

    const verifyResp = await chrome.runtime.sendMessage({
      type: 'AUDIO_VERIFY',
      payload: {
        challenge_id: currentAudioChallengeId,
        answer,
      },
    });

    currentAudioChallengeId = null;
    submitBtn.disabled = false;
    submitBtn.textContent = 'Verifică Răspunsul Audio';

    if (verifyResp?.ok) {
      const ok = Boolean(verifyResp.data.valid);
      showVerdict({
        verdict: ok ? 'human' : 'bot',
        score: verifyResp.data.score ?? (ok ? 95 : 10),
        reasons: verifyResp.data.reasons || [],
        curve: [],
      });
    } else {
      showVerdict({
        verdict: 'retry',
        score: 0,
        reasons: [`Eroare server audio: ${verifyResp?.error || 'unknown'}`],
        curve: [],
      });
    }
  }

  function showVerdict({ verdict, score, reasons = [], curve = [] }) {
    const box = shadow.getElementById('bm-verdict');
    box.className = `bm-verdict ${verdict}`;
    box.setAttribute('data-verdict', verdict);
    setTimer({ human: 'Verificat', retry: 'Mai încearcă', bot: 'Respins' }[verdict] || 'Respins', verdict);

    const titles = {
      human: '✓ VERIFICARE CONFIRMATĂ',
      retry: '⚠ REZULTAT LA LIMITĂ — MAI ÎNCEARCĂ O DATĂ',
      bot: '✕ VERIFICARE EȘUATĂ — BLOCAT',
    };

    shadow.getElementById('bm-verdict-title').textContent = titles[verdict] || titles.bot;
    shadow.getElementById('bm-verdict-score').textContent = `Scor: ${score}/100`;
    shadow.getElementById('bm-verdict-reasons').innerHTML = reasons.map((r) => `<li>${r}</li>`).join('');

    const curveCanvas = shadow.getElementById('bm-curve');
    if (curve && curve.length > 2) {
      curveCanvas.classList.remove('bm-hidden');
      renderResponseCurve(curveCanvas, curve, verdict);
    } else {
      curveCanvas.classList.add('bm-hidden');
    }

    shadow.getElementById('bm-retry-bar').classList.toggle('bm-hidden', verdict === 'human');
    chrome.runtime.sendMessage({ type: 'RECORD_VERDICT', verdict });

    if (verdict === 'human') {
      setTimeout(() => {
        const formToSubmit = pendingForm;
        pendingForm = null;
        destroyGate();
        if (formToSubmit) {
          formToSubmit.dataset.buclaVerified = 'true';
          formToSubmit.requestSubmit ? formToSubmit.requestSubmit() : formToSubmit.submit();
        }
      }, 1500);
    }
  }

  function bindEvents() {
    shadow.getElementById('bm-close').addEventListener('click', () => {
      pendingForm = null;
      destroyGate();
    });

    shadow.getElementById('bm-mode-standard').addEventListener('click', () => {
      if (currentMode === 'standard') return;
      currentMode = 'standard';
      fetchNewChallenge();
    });

    shadow.getElementById('bm-mode-accessible').addEventListener('click', () => {
      if (currentMode === 'accessible') return;
      currentMode = 'accessible';
      fetchNewChallenge();
    });

    shadow.getElementById('bm-mode-audio').addEventListener('click', () => {
      if (currentMode === 'audio') return;
      currentMode = 'audio';
      fetchNewChallenge();
    });

    shadow.getElementById('bm-audio-submit').addEventListener('click', () => {
      handleAudioSubmit();
    });

    shadow.getElementById('bm-audio-input').addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        e.preventDefault();
        handleAudioSubmit();
      }
    });

    shadow.getElementById('bm-start-btn').addEventListener('click', (e) => {
      if (!currentChallenge || !player) {
        fetchNewChallenge();
        return;
      }
      shadow.getElementById('bm-start-overlay').classList.add('bm-hidden');
      player.start({ x: e.clientX, y: e.clientY });
    });

    shadow.getElementById('bm-retry-btn').addEventListener('click', () => fetchNewChallenge());
    shadow.getElementById('bm-reload').addEventListener('click', () => fetchNewChallenge());
  }

  document.addEventListener(
    'submit',
    async (e) => {
      const form = e.target;
      if (!(form instanceof HTMLFormElement)) return;
      if (form.dataset.buclaVerified === 'true') return;

      const enabled = await loadSettings();
      if (!enabled) return;

      e.preventDefault();
      e.stopImmediatePropagation();
      pendingForm = form;
      await buildGateUI();
    },
    true
  );

  chrome.runtime.onMessage.addListener((msg) => {
    if (msg.type === 'MANUAL_TRIGGER_GATE') {
      pendingForm = null;
      loadSettings().then(() => buildGateUI());
    }
  });
})();