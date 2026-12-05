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
      player.stop();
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
              <span class="bm-badge">◈ BUCLA 2080 · PERCEPȚIE + CAUZALITATE</span>
              <h2 class="bm-title">Verificare <span>Biologică</span></h2>
            </div>
            <button id="bm-close" type="button" class="bm-close" title="Anulează">✕</button>
          </div>

          <div class="bm-modes">
            <button id="bm-mode-standard" data-testid="mode-standard" type="button" class="bm-mode-btn">🎯 Urmărire Nucleu</button>
            <button id="bm-mode-accessible" data-testid="mode-accessible" type="button" class="bm-mode-btn">⌨️ Accesibil (SPACE)</button>
            <button id="bm-mode-audio" data-testid="mode-audio" type="button" class="bm-mode-btn">🔊 Provocare Audio</button>
          </div>

          <div class="bm-stage">
            <div class="bm-canvas-wrap">
              <canvas id="bm-canvas" data-testid="loop-canvas" class="bm-canvas"></canvas>
              <div id="bm-start-overlay" class="bm-start-overlay">
                <div id="bm-overlay-msg" style="font-size:12px;color:#e2e8f0;max-width:300px;"></div>
                <button id="bm-start-btn" data-testid="loop-start-btn" type="button" class="bm-start-btn">Pornește (5s)</button>
              </div>
            </div>

            <div id="bm-audio-panel" style="display:none;flex-direction:column;gap:10px;padding:14px;background:rgba(15,23,42,0.75);border:1px solid #1e293b;border-radius:10px;">
              <div style="font-size:12px;color:#cbd5e1;">Ascultă semnalul codificat sub-Nyquist și introdu fraza detectată:</div>
              <audio id="bm-audio-player" controls style="width:100%;height:36px;"></audio>
              <input id="bm-audio-input" type="text" placeholder="Introdu fraza decodificată..." style="padding:9px 12px;border-radius:6px;border:1px solid #334155;background:#0f172a;color:#f8fafc;font-size:13px;outline:none;" />
              <button id="bm-audio-submit" type="button" class="bm-start-btn" style="width:100%;">Verifică Răspunsul Audio</button>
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
              <button id="bm-retry-btn" data-testid="loop-retry-btn" type="button" class="bm-retry-btn">↻ Încercare nouă</button>
            </div>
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

    shadow.getElementById('bm-mode-standard').className = `bm-mode-btn ${isStd ? 'active' : ''}`;
    shadow.getElementById('bm-mode-accessible').className = `bm-mode-btn ${isAcc ? 'active' : ''}`;
    shadow.getElementById('bm-mode-audio').className = `bm-mode-btn ${isAud ? 'active' : ''}`;

    shadow.querySelector('.bm-canvas-wrap').style.display = isAud ? 'none' : '';
    shadow.querySelector('.bm-progress-track').style.display = isAud ? 'none' : '';
    shadow.getElementById('bm-audio-panel').style.display = isAud ? 'flex' : 'none';

    if (isAud) {
      shadow.getElementById('bm-hint').textContent =
        'Bariera Nyquist (>8.15 kHz) maschează semnalul pentru urechea umană.';
      return;
    }

    shadow.getElementById('bm-overlay-msg').textContent = isStd
      ? 'Vei vedea un cerc care există doar din mișcare. Ține cursorul pe el și urmărește-l când sare.'
      : 'Vei vedea un cerc care există doar din mișcare. Apasă tasta SPACE de fiecare dată când îl vezi sărind.';
    shadow.getElementById('bm-hint').textContent = isStd
      ? 'Ține cursorul în nucleul în mișcare timp de 5 secunde.'
      : 'Apasă SPACE la fiecare salt al nucleului (fără precizie de mouse).';
  }

  async function fetchNewChallenge() {
    if (player) {
      player.stop();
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
    startBtn.disabled = true;
    startBtn.textContent = 'Se generează pe server...';

    const resp = await chrome.runtime.sendMessage({
      type: 'LOOP_FETCH_CHALLENGE',
      mode: currentMode,
    });

    if (!resp?.ok) {
      startBtn.disabled = false;
      startBtn.textContent = 'Reîncearcă conectarea';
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
      },
      onComplete: async (payload) => {
        shadow.getElementById('bm-hint').textContent = 'Serverul evaluează bucla vizual-motorie...';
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
    startBtn.textContent = 'Pornește (5s)';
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