(async () => {
  const { KinematogramPlayer, StereoAudioPlayer, createLocalChallenge } = await import(
    chrome.runtime.getURL('player.js')
  );
  const { startTracking, stopTracking, markStimulus, getTelemetry } = await import(
    chrome.runtime.getURL('telemetry.js')
  );

  let hostEl = null;
  let shadow = null;
  let kinematogram = null;
  let audioPlayer = new StereoAudioPlayer();
  let timerInterval = null;
  let currentChallenge = null;
  let currentMode = 'visual';
  let useBackendApi = false;
  let pendingForm = null;

  function isShieldEnabled() {
    return new Promise((resolve) => {
      chrome.storage.local.get(['shieldEnabled', 'preferredMode', 'useBackendApi'], (data) => {
        currentMode = data.preferredMode || 'visual';
        useBackendApi = Boolean(data.useBackendApi);
        resolve(data.shieldEnabled !== false);
      });
    });
  }

  function destroyGate() {
    clearInterval(timerInterval);
    if (kinematogram) kinematogram.stop();
    audioPlayer.stop();
    if (shadow) stopTracking(shadow);
    if (hostEl) {
      hostEl.remove();
      hostEl = null;
      shadow = null;
    }
  }

  async function buildGateUI() {
    if (hostEl) destroyGate();

    hostEl = document.createElement('div');
    hostEl.id = 'bio-mirror-2080-gate';
    shadow = hostEl.attachShadow({ mode: 'open' });

    const cssUrl = chrome.runtime.getURL('overlay.css');
    shadow.innerHTML = `
      <link rel="stylesheet" href="${cssUrl}" />
      <div class="bm-backdrop">
        <div class="bm-modal" role="dialog" aria-modal="true" aria-label="Oglinda Biologică 2080">
          <div class="bm-header">
            <div>
              <span class="bm-badge">◈ BIO-SHIELD 2080 // ACTIVE INTERCEPT</span>
              <h2 class="bm-title">Oglinda <span>Biologică</span></h2>
            </div>
            <div class="bm-header-right">
              <span id="bm-timer" class="bm-timer">120s</span>
              <button id="bm-close" type="button" class="bm-close" title="Anulează">✕</button>
            </div>
          </div>

          <div class="bm-modes">
            <button id="bm-btn-visual" type="button" class="bm-mode-btn">👁️ Mod Silent (60 FPS)</button>
            <button id="bm-btn-audio" type="button" class="bm-mode-btn">🎧 Mod Audio (Stereo)</button>
          </div>

          <div class="bm-banner-wrap">
            <img id="bm-banner" alt="Instrucțiuni verificare" />
          </div>

          <div class="bm-chamber">
            <div id="bm-panel-visual">
              <canvas id="bm-canvas" class="bm-canvas"></canvas>
              <p class="bm-hint">Cifrele apar doar din mișcarea relativă la 60 FPS.<br/>Un screenshot static returnează zgomot pur.</p>
            </div>

            <div id="bm-panel-audio" class="bm-hidden">
              <p class="bm-hint">Folosește <strong>căști stereo</strong>. Semnalul în antifază se anulează în pipeline-urile AI mono.</p>
              <button id="bm-play-audio" type="button" class="bm-play-btn">▶ REDĂ SEMNALUL STEREO</button>
              <div id="bm-audio-status" class="bm-status-txt">READY // WAV 44.1 kHz STEREO</div>
            </div>
          </div>

          <div id="bm-honeypot"></div>

          <form id="bm-form" class="bm-form">
            <label for="bm-input" class="bm-label">&gt; Introdu codul perceput:</label>
            <input id="bm-input" type="text" autocomplete="off" required placeholder="_ _ _" class="bm-input" />
            <div class="bm-actions">
              <button id="bm-submit" type="submit" class="bm-submit">Validează Identitatea</button>
              <button id="bm-refresh" type="button" class="bm-refresh" title="Regenerează">↻</button>
            </div>
          </form>

          <div id="bm-verdict" class="bm-verdict bm-hidden">
            <div class="bm-verdict-head">
              <span id="bm-verdict-title"></span>
              <span id="bm-verdict-score"></span>
            </div>
            <ul id="bm-verdict-reasons"></ul>
          </div>
        </div>
      </div>
    `;

    document.documentElement.appendChild(hostEl);
    bindGateEvents();
    await loadChallenge();
  }

  function updateModeTabs() {
    const isAudio = currentMode === 'audio';
    shadow.getElementById('bm-panel-audio').classList.toggle('bm-hidden', !isAudio);
    shadow.getElementById('bm-panel-visual').classList.toggle('bm-hidden', isAudio);
    shadow.getElementById('bm-btn-audio').className = `bm-mode-btn ${isAudio ? 'active-audio' : ''}`;
    shadow.getElementById('bm-btn-visual').className = `bm-mode-btn ${!isAudio ? 'active-visual' : ''}`;
  }

  function startCountdown(seconds = 120) {
    clearInterval(timerInterval);
    let left = seconds;
    const timerEl = shadow.getElementById('bm-timer');
    timerEl.textContent = `${left}s`;
    timerInterval = setInterval(() => {
      left -= 1;
      timerEl.textContent = `${Math.max(0, left)}s`;
      if (left <= 0) {
        clearInterval(timerInterval);
        shadow.getElementById('bm-submit').disabled = true;
        timerEl.textContent = 'EXPIRAT';
      }
    }, 1000);
  }

  async function loadChallenge() {
    if (kinematogram) kinematogram.stop();
    audioPlayer.stop();
    shadow.getElementById('bm-verdict').classList.add('bm-hidden');
    shadow.getElementById('bm-input').value = '';
    shadow.getElementById('bm-submit').disabled = false;
    updateModeTabs();
    startTracking(shadow);

    if (useBackendApi) {
      const resp = await chrome.runtime.sendMessage({ type: 'API_FETCH_CHALLENGE', mode: currentMode });
      currentChallenge = resp?.ok ? resp.data : createLocalChallenge();
    } else {
      currentChallenge = createLocalChallenge();
    }

    shadow.getElementById('bm-banner').src = currentChallenge.banner_url;
    shadow.getElementById('bm-honeypot').innerHTML = currentChallenge.honeypot_html || '';
    startCountdown(currentChallenge.expires_in || 120);

    if (currentMode === 'visual' && currentChallenge.sprite_url) {
      kinematogram = new KinematogramPlayer(shadow.getElementById('bm-canvas'), currentChallenge.sprite_url, {
        frameWidth: currentChallenge.frame_width || 240,
        frameHeight: currentChallenge.frame_height || 96,
        frameCount: currentChallenge.frame_count || 48,
        fps: currentChallenge.fps || 60,
      });
      markStimulus('start');
    } else if (currentChallenge.audio_url) {
      audioPlayer.load(currentChallenge.audio_url);
    }
  }

  function showVerdict({ verdict, score, reasons = [] }) {
    clearInterval(timerInterval);
    shadow.getElementById('bm-submit').disabled = true;
    const box = shadow.getElementById('bm-verdict');
    box.className = `bm-verdict ${verdict === 'human' ? 'human' : 'bot'}`;
    shadow.getElementById('bm-verdict-title').textContent =
      verdict === 'human' ? '✓ OM VERIFICAT — ACCES PERMIS' : '✕ AGENT AI BLOCAT';
    shadow.getElementById('bm-verdict-score').textContent = `${score}/100`;
    shadow.getElementById('bm-verdict-reasons').innerHTML = reasons.map((r) => `<li>${r}</li>`).join('');

    chrome.runtime.sendMessage({ type: 'RECORD_VERDICT', verdict });

    if (verdict === 'human') {
      setTimeout(() => {
        const formToSubmit = pendingForm;
        pendingForm = null;
        destroyGate();
        if (formToSubmit) {
          formToSubmit.dataset.bioVerified = 'true';
          formToSubmit.requestSubmit ? formToSubmit.requestSubmit() : formToSubmit.submit();
        }
      }, 1100);
    }
  }

  function evaluateLocally(answer, honeypot, telemetry) {
    const cleanDigits = answer.replace(/\D/g, '');
    const hitColorTrap = cleanDigits === currentChallenge.colorDecoyCode;
    const hitAudioTrap = cleanDigits === currentChallenge.audioDecoyCode;
    const hitFieldTrap = honeypot.length > 0;

    if (hitColorTrap || hitAudioTrap || hitFieldTrap) {
      const reason = hitColorTrap
        ? `Tripwire Cromatic: AI-ul a citit momeala izoluminantă (${currentChallenge.colorDecoyCode}) pe axa albastru–galben.`
        : hitAudioTrap
        ? `Tripwire Audio: AI-ul a extras momeala mono (${currentChallenge.audioDecoyCode}) după anularea antifazei.`
        : 'Tripwire DOM: Câmpul ascuns (email_confirm) a fost completat automat.';
      return { verdict: 'bot', score: 2, reasons: [reason] };
    }

    if (telemetry.env.webdriver) {
      return { verdict: 'bot', score: 15, reasons: ['Automation flag detectat (navigator.webdriver = true).'] };
    }

    const correct = cleanDigits === currentChallenge.secretCode;
    if (!correct) {
      return {
        verdict: 'bot',
        score: 20,
        reasons: [`Cod incorect (perceput: ${cleanDigits || 'gol'}, așteptat: ${currentChallenge.secretCode}).`],
      };
    }

    return {
      verdict: 'human',
      score: 95,
      reasons: [
        `Semnătură biologică confirmată (${currentChallenge.secretCode})`,
        `Traiectorie pointer: ${telemetry.pointer.length} puncte · Taste: ${telemetry.keys.length}`,
      ],
    };
  }

  function bindGateEvents() {
    shadow.getElementById('bm-close').addEventListener('click', () => {
      pendingForm = null;
      destroyGate();
    });

    shadow.getElementById('bm-btn-visual').addEventListener('click', () => {
      if (currentMode === 'visual') return;
      currentMode = 'visual';
      loadChallenge();
    });

    shadow.getElementById('bm-btn-audio').addEventListener('click', () => {
      if (currentMode === 'audio') return;
      currentMode = 'audio';
      loadChallenge();
    });

    shadow.getElementById('bm-play-audio').addEventListener('click', async () => {
      markStimulus('start');
      const statusEl = shadow.getElementById('bm-audio-status');
      statusEl.textContent = 'PLAYING // STEREO ANTIPHASE (L = M+S, R = M−S)...';
      await audioPlayer.play();
      markStimulus('end');
      statusEl.textContent = 'COMPLETE // POȚI REASCULTA ORICÂND';
    });

    shadow.getElementById('bm-refresh').addEventListener('click', () => loadChallenge());

    shadow.getElementById('bm-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const answer = shadow.getElementById('bm-input').value.trim();
      const hpInput = shadow.getElementById('bm-honeypot').querySelector('input[name="email_confirm"]');
      const honeypot = hpInput ? hpInput.value : '';
      const telemetry = getTelemetry();

      if (useBackendApi) {
        const resp = await chrome.runtime.sendMessage({
          type: 'API_SUBMIT_CHALLENGE',
          challengeId: currentChallenge.id,
          payload: { answer, honeypot, telemetry },
        });
        if (resp?.ok) return showVerdict(resp.data);
      }

      showVerdict(evaluateLocally(answer, honeypot, telemetry));
    });
  }

  // Interceptează orice formular trimis pe pagină (Login, Checkout, Search, etc.)
  document.addEventListener(
    'submit',
    async (e) => {
      const form = e.target;
      if (!(form instanceof HTMLFormElement)) return;
      if (form.dataset.bioVerified === 'true') return;

      const enabled = await isShieldEnabled();
      if (!enabled) return;

      e.preventDefault();
      e.stopImmediatePropagation();
      pendingForm = form;
      await buildGateUI();
    },
    true
  );

  // Permite declanșarea manuală din popup-ul extensiei pe orice pagină
  chrome.runtime.onMessage.addListener((msg) => {
    if (msg.type === 'MANUAL_TRIGGER_GATE') {
      pendingForm = null;
      isShieldEnabled().then(() => buildGateUI());
    }
  });
})();