(async () => {
  const VERDICT_DISPLAY_MS = 6000;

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
  let preferredVisualMode = 'standard';

  function loadSettings() {
    return new Promise((resolve) => {
      chrome.storage.local.get(['shieldEnabled', 'preferredMode'], (data) => {
        preferredVisualMode = data.preferredMode === 'accessible' ? 'accessible' : 'standard';
        currentMode = preferredVisualMode;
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
        <div class="bm-modal" role="dialog" aria-modal="true" aria-label="Quick human check">
          <button id="bm-close" type="button" class="bm-close" title="Close" aria-label="Close">&#x2715;</button>

          <div id="bm-screen-intro" class="bm-intro">
            <svg class="bm-robot" viewBox="0 0 120 120" aria-hidden="true" fill="none" stroke="#2d2a26" stroke-width="3" stroke-linecap="round" stroke-linejoin="round">
              <line x1="60" y1="20" x2="60" y2="32"/>
              <circle cx="60" cy="15" r="5"/>
              <rect x="24" y="32" width="72" height="62" rx="18"/>
              <path d="M24 56 h-6 v18 h6"/>
              <path d="M96 56 h6 v18 h-6"/>
              <circle cx="46" cy="60" r="3.5"/>
              <circle cx="74" cy="60" r="3.5"/>
              <path d="M48 82 Q60 74 72 82"/>
            </svg>
            <h2 class="bm-title">Oops, you seem a little robotic today</h2>
            <p class="bm-text">Something about this visit looked automated. It's probably nothing, so help us out with a quick check and you'll be on your way.</p>
            <div class="bm-choices">
              <button id="bm-choose-visual" data-testid="mode-visual" type="button" class="bm-choice">
                <svg viewBox="0 0 24 24"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>
                <span class="bm-choice-title">Visual check</span>
                <span class="bm-choice-desc">Follow a moving circle</span>
              </button>
              <button id="bm-mode-audio" data-testid="mode-audio" type="button" class="bm-choice">
                <svg viewBox="0 0 24 24"><path d="M6 9a6 6 0 0 1 12 0c0 3-2 4-3 5.5S14 18 12.5 19.5A2.5 2.5 0 0 1 8 18"/><path d="M9.5 9a2.5 2.5 0 0 1 5 0c0 1.5-1.5 2-1.5 3"/></svg>
                <span class="bm-choice-title">Audio check</span>
                <span class="bm-choice-desc">Listen and type a word</span>
              </button>
            </div>
            <p class="bm-small-print">Takes about 10 seconds.</p>
          </div>

          <div id="bm-screen-task" class="bm-hidden">
            <div class="bm-topbar">
              <button id="bm-back" type="button" class="bm-back">&larr; Back</button>
            </div>
            <h3 id="bm-step-title" class="bm-step-title"></h3>
            <p id="bm-step-text" class="bm-step-text"></p>

            <div id="bm-visual-panel">
              <div class="bm-canvas-wrap">
                <canvas id="bm-canvas" data-testid="loop-canvas" class="bm-canvas"></canvas>
                <div id="bm-start-overlay" class="bm-start-overlay">
                  <button id="bm-start-btn" data-testid="loop-start-btn" type="button" class="bm-button">
                    <span id="bm-start-label">Start</span>
                  </button>
                </div>
              </div>
              <div class="bm-progress-row">
                <div class="bm-progress-track"><div id="bm-progress" class="bm-progress-bar"></div></div>
                <div id="bm-timer" class="bm-timer"></div>
              </div>
              <div class="bm-links">
                <button id="bm-mode-accessible" data-testid="mode-accessible" type="button" class="bm-link">Use the keyboard instead</button>
                <button id="bm-mode-standard" data-testid="mode-standard" type="button" class="bm-link">Use the mouse instead</button>
                <button id="bm-reload" type="button" class="bm-link">Get a new one</button>
              </div>
            </div>

            <div id="bm-audio-panel" class="bm-audio-box bm-hidden">
              <audio id="bm-audio-player" controls></audio>
              <input id="bm-audio-input" class="bm-input" type="text" placeholder="What did you hear?" autocomplete="off" />
              <button id="bm-audio-submit" type="button" class="bm-button">Submit</button>
            </div>

            <div id="bm-hint" class="bm-hint"></div>

            <div id="bm-verdict" data-testid="loop-verdict" class="bm-verdict bm-hidden">
              <div class="bm-verdict-head">
                <span id="bm-verdict-title"></span>
                <span id="bm-verdict-score"></span>
              </div>
              <canvas id="bm-curve" class="bm-curve-canvas bm-hidden"></canvas>
              <ul id="bm-verdict-reasons"></ul>
              <div id="bm-retry-bar" class="bm-retry-bar bm-hidden">
                <button id="bm-retry-btn" data-testid="loop-retry-btn" type="button" class="bm-button">Try again</button>
              </div>
            </div>
          </div>
        </div>
      </div>
    `;

    document.documentElement.appendChild(hostEl);
    bindEvents();
    showIntro();
  }

  function showIntro() {
    if (player) {
      player.destroy();
      player = null;
    }
    cleanupAudio();
    currentChallenge = null;
    shadow.getElementById('bm-screen-intro').classList.remove('bm-hidden');
    shadow.getElementById('bm-screen-task').classList.add('bm-hidden');
  }

  function openTask(mode) {
    currentMode = mode;
    shadow.getElementById('bm-screen-intro').classList.add('bm-hidden');
    shadow.getElementById('bm-screen-task').classList.remove('bm-hidden');
    fetchNewChallenge();
  }

  function updateModeUI() {
    const isStd = currentMode === 'standard';
    const isAcc = currentMode === 'accessible';
    const isAud = currentMode === 'audio';
    shadow.getElementById('bm-mode-standard').classList.toggle('bm-hidden', isStd);
    shadow.getElementById('bm-mode-accessible').classList.toggle('bm-hidden', isAcc);
    shadow.getElementById('bm-visual-panel').classList.toggle('bm-hidden', isAud);
    shadow.getElementById('bm-audio-panel').classList.toggle('bm-hidden', !isAud);

    const texts = {
      standard: ['Follow the circle', "There's a circle hiding in the noise. You'll only spot it while it moves. Keep your cursor on it, and when it jumps, go after it."],
      accessible: ['Tap SPACE when it jumps', "There's a circle hiding in the noise. Each time it jumps somewhere new, press the space bar. No mouse needed."],
      audio: ['Have a listen', 'Play the recording and type the word you hear. Replay it as many times as you like.'],
    }[currentMode];
    shadow.getElementById('bm-step-title').textContent = texts[0];
    shadow.getElementById('bm-step-text').textContent = texts[1];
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

    if (currentMode === 'audio') {
      const submitBtn = shadow.getElementById('bm-audio-submit');
      const inputEl = shadow.getElementById('bm-audio-input');
      const audioEl = shadow.getElementById('bm-audio-player');

      inputEl.value = '';
      setTimer('');
      submitBtn.disabled = true;
      submitBtn.textContent = 'Loading...';

      const resp = await chrome.runtime.sendMessage({ type: 'AUDIO_FETCH_CHALLENGE' });
      if (!resp?.ok) {
        submitBtn.disabled = false;
        submitBtn.textContent = 'Try again';
        shadow.getElementById('bm-hint').textContent =
          `Couldn't load the audio (${resp?.error || 'offline'}).`;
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
      submitBtn.textContent = 'Submit';
      return;
    }

    shadow.getElementById('bm-start-overlay').classList.remove('bm-hidden');
    const startBtn = shadow.getElementById('bm-start-btn');
    const startLabel = shadow.getElementById('bm-start-label');
    startBtn.disabled = true;
    startLabel.textContent = 'Loading...';
    setTimer('');

    const resp = await chrome.runtime.sendMessage({
      type: 'LOOP_FETCH_CHALLENGE',
      mode: currentMode,
    });

    if (!resp?.ok) {
      startBtn.disabled = false;
      startLabel.textContent = 'Retry';
      shadow.getElementById('bm-hint').textContent =
        `The server isn't responding (${resp?.error || 'offline'}). Check the address in the popup.`;
      currentChallenge = null;
      return;
    }

    currentChallenge = resp.data;
    player = new LoopPlayer(shadow.getElementById('bm-canvas'), currentChallenge, {
      onProgress: (pct) => {
        const bar = shadow?.getElementById('bm-progress');
        if (bar) bar.style.width = `${pct}%`;
        const total = currentChallenge ? currentChallenge.frame_count / currentChallenge.fps : 5;
        setTimer(`${(((100 - pct) / 100) * total).toFixed(1)} s`);
      },
      onError: (message) => {
        if (player?.running) player.stop();
        const hint = shadow?.getElementById('bm-hint');
        if (hint) hint.textContent = `${message} Click "Get a new one" to try again.`;
        setTimer('Error', 'bot');
      },
      onComplete: async (payload) => {
        setTimer('Checking…');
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
            reasons: [`Connection error: ${verifyResp?.error || 'unknown'}`],
            curve: [],
          });
        }
      },
    });

    startBtn.disabled = false;
    startLabel.textContent = "I'm ready, start";
    setTimer(`${(currentChallenge.frame_count / currentChallenge.fps).toFixed(1)} s`);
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
      shadow.getElementById('bm-hint').textContent = 'Type what you heard first.';
      return;
    }

    submitBtn.disabled = true;
    submitBtn.textContent = 'Checking...';

    const verifyResp = await chrome.runtime.sendMessage({
      type: 'AUDIO_VERIFY',
      payload: {
        challenge_id: currentAudioChallengeId,
        answer,
      },
    });

    currentAudioChallengeId = null;
    submitBtn.disabled = false;
    submitBtn.textContent = 'Submit';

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
        reasons: [`Verification error: ${verifyResp?.error || 'unknown'}`],
        curve: [],
      });
    }
  }

  function showVerdict({ verdict, score, reasons = [], curve = [] }) {
    const box = shadow.getElementById('bm-verdict');
    box.className = `bm-verdict ${verdict}`;
    box.setAttribute('data-verdict', verdict);
    setTimer({ human: 'Done', retry: 'Almost', bot: 'Not quite' }[verdict] || 'Not quite', verdict);

    const titles = {
      human: "You're all set. Thanks for your patience!",
      retry: 'So close. Want to give it another go?',
      bot: "Hmm, that didn't look quite human.",
    };

    shadow.getElementById('bm-verdict-title').textContent = titles[verdict] || titles.bot;
    shadow.getElementById('bm-verdict-score').textContent = `${score}/100`;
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
      }, VERDICT_DISPLAY_MS);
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
      preferredVisualMode = 'standard';
      fetchNewChallenge();
    });

    shadow.getElementById('bm-mode-accessible').addEventListener('click', () => {
      if (currentMode === 'accessible') return;
      currentMode = 'accessible';
      preferredVisualMode = 'accessible';
      fetchNewChallenge();
    });

    shadow.getElementById('bm-choose-visual').addEventListener('click', () => {
      openTask(preferredVisualMode);
    });

    shadow.getElementById('bm-mode-audio').addEventListener('click', () => {
      openTask('audio');
    });

    shadow.getElementById('bm-back').addEventListener('click', () => showIntro());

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