import { LoopPlayer, renderResponseCurve } from './loop_player.js';

const VERDICT_DISPLAY_MS = 6000;
const LOCKOUT_NOTICE_MS = 4000;
const MAX_FAILURES = 3;
const SITE_HOST = new URLSearchParams(location.search).get('host') || 'unknown';
const PARENT_ORIGIN = (() => {
  const origin = new URLSearchParams(location.search).get('origin');
  return origin && /^https?:\/\//.test(origin) ? origin : '*';
})();

let player = null;
let currentChallenge = null;
let currentAudioChallengeId = null;
let currentAudioUrl = null;
let currentMode = 'standard';
let preferredVisualMode = 'standard';
let finished = false;

function notifyParent(type, extra = {}) {
  if (player) {
    player.destroy();
    player = null;
  }
  cleanupAudio();
  window.parent.postMessage({ source: 'bucla-gate', type, ...extra }, PARENT_ORIGIN);
}

async function getFailures() {
  const { gateFailures = {} } = await chrome.storage.local.get('gateFailures');
  return gateFailures[SITE_HOST] || 0;
}

async function setFailures(count) {
  const { gateFailures = {} } = await chrome.storage.local.get('gateFailures');
  if (count > 0) gateFailures[SITE_HOST] = count;
  else delete gateFailures[SITE_HOST];
  await chrome.storage.local.set({ gateFailures });
}

function triesLabel(left) {
  return left === 1 ? '1 try' : `${left} tries`;
}

async function refreshTriesLeft() {
  const left = Math.max(MAX_FAILURES - (await getFailures()), 0);
  document.getElementById('bm-tries-left').textContent = triesLabel(left);
}

function loadPreferredMode() {
  return new Promise((resolve) => {
    chrome.storage.local.get(['preferredMode'], (data) => {
      preferredVisualMode = data.preferredMode === 'accessible' ? 'accessible' : 'standard';
      currentMode = preferredVisualMode;
      resolve();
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

function showIntro() {
  if (player) {
    player.destroy();
    player = null;
  }
  cleanupAudio();
  currentChallenge = null;
  document.getElementById('bm-screen-intro').classList.remove('bm-hidden');
  document.getElementById('bm-screen-task').classList.add('bm-hidden');
}

function openTask(mode) {
  currentMode = mode;
  document.getElementById('bm-screen-intro').classList.add('bm-hidden');
  document.getElementById('bm-screen-task').classList.remove('bm-hidden');
  fetchNewChallenge();
}

function updateModeUI() {
  const isStd = currentMode === 'standard';
  const isAcc = currentMode === 'accessible';
  const isAud = currentMode === 'audio';
  document.getElementById('bm-mode-standard').classList.toggle('bm-hidden', isStd);
  document.getElementById('bm-mode-accessible').classList.toggle('bm-hidden', isAcc);
  document.getElementById('bm-visual-panel').classList.toggle('bm-hidden', isAud);
  document.getElementById('bm-audio-panel').classList.toggle('bm-hidden', !isAud);
  document.getElementById('bm-zone-grid').classList.toggle('bm-hidden', !isAcc);

  const texts = {
    standard: ['Follow the circle', "There's a circle hiding in the noise. You'll only spot it while it moves. Keep your cursor on it, and when it jumps, go after it."],
    accessible: ['Press the square it jumps to', "There's a circle hiding in the noise. Each time it jumps somewhere new, press the number (1-9) of the square it landed in. No mouse needed."],
    audio: ['Have a listen', 'Play the recording and type the loudest word you hear. Replay it as many times as you like.'],
  }[currentMode];
  document.getElementById('bm-step-title').textContent = texts[0];
  document.getElementById('bm-step-text').textContent = texts[1];
  document.getElementById('bm-hint').textContent = '';
}

function setTimer(text, cls = '') {
  const el = document.getElementById('bm-timer');
  if (!el) return;
  el.textContent = text;
  el.className = `bm-timer ${cls}`.trim();
}

async function fetchNewChallenge() {
  if (finished) return;
  if (player) {
    player.destroy();
    player = null;
  }
  cleanupAudio();
  updateModeUI();
  document.getElementById('bm-verdict').classList.add('bm-hidden');
  document.getElementById('bm-verdict-note').textContent = '';
  document.getElementById('bm-progress').style.width = '0%';

  if (currentMode === 'audio') {
    const submitBtn = document.getElementById('bm-audio-submit');
    const inputEl = document.getElementById('bm-audio-input');
    const audioEl = document.getElementById('bm-audio-player');

    inputEl.value = '';
    setTimer('');
    submitBtn.disabled = true;
    submitBtn.textContent = 'Loading...';

    const resp = await chrome.runtime.sendMessage({ type: 'AUDIO_FETCH_CHALLENGE' });
    if (!resp?.ok) {
      submitBtn.disabled = false;
      submitBtn.textContent = 'Try again';
      document.getElementById('bm-hint').textContent =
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
    inputEl.focus();

    submitBtn.disabled = false;
    submitBtn.textContent = 'Submit';
    return;
  }

  document.getElementById('bm-start-overlay').classList.remove('bm-hidden');
  const startBtn = document.getElementById('bm-start-btn');
  const startLabel = document.getElementById('bm-start-label');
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
    document.getElementById('bm-hint').textContent =
      `The server isn't responding (${resp?.error || 'offline'}). Check the address in the popup.`;
    currentChallenge = null;
    return;
  }

  currentChallenge = resp.data;
  player = new LoopPlayer(document.getElementById('bm-canvas'), currentChallenge, {
    onProgress: (pct) => {
      const bar = document.getElementById('bm-progress');
      if (bar) bar.style.width = `${pct}%`;
      const total = currentChallenge ? currentChallenge.frame_count / currentChallenge.fps : 5;
      setTimer(`${(((100 - pct) / 100) * total).toFixed(1)} s`);
    },
    onError: (message) => {
      if (player?.running) player.stop();
      const hint = document.getElementById('bm-hint');
      if (hint) hint.textContent = `${message} Click "Get a new one" to try again.`;
      setTimer('Error', 'bot');
    },
    onComplete: async (payload) => {
      setTimer('Checking…');
      payload.context = { host: SITE_HOST, action: 'form_submit' };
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
  const inputEl = document.getElementById('bm-audio-input');
  const submitBtn = document.getElementById('bm-audio-submit');
  const answer = inputEl.value.trim();

  if (!answer) {
    document.getElementById('bm-hint').textContent = 'Type what you heard first.';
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
      verdict: ok ? 'human' : 'retry',
      score: verifyResp.data.score ?? (ok ? 95 : 10),
      reasons: verifyResp.data.reasons || [],
      curve: [],
      token: verifyResp.data.token,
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

async function showVerdict({ verdict, score, reasons = [], curve = [], token = null }) {
  if (finished) return;
  const box = document.getElementById('bm-verdict');
  box.className = `bm-verdict ${verdict}`;
  box.setAttribute('data-verdict', verdict);
  setTimer({ human: 'Done', retry: 'Almost', bot: 'Not quite' }[verdict] || 'Not quite', verdict);

  const titles = {
    human: "You're all set. Thanks for your patience!",
    retry: 'So close. Want to give it another go?',
    bot: "Hmm, that didn't look quite human.",
  };

  document.getElementById('bm-verdict-title').textContent = titles[verdict] || titles.bot;
  document.getElementById('bm-verdict-score').textContent = `${score}/100`;
  const list = document.getElementById('bm-verdict-reasons');
  list.replaceChildren(...reasons.map((r) => Object.assign(document.createElement('li'), { textContent: r })));

  const curveCanvas = document.getElementById('bm-curve');
  if (curve && curve.length > 2) {
    curveCanvas.classList.remove('bm-hidden');
    renderResponseCurve(curveCanvas, curve, verdict);
  } else {
    curveCanvas.classList.add('bm-hidden');
  }

  chrome.runtime.sendMessage({ type: 'RECORD_VERDICT', verdict });
  const note = document.getElementById('bm-verdict-note');
  const retryBar = document.getElementById('bm-retry-bar');

  if (verdict === 'human') {
    finished = true;
    note.textContent = '';
    retryBar.classList.add('bm-hidden');
    await setFailures(0);
    setTimeout(() => notifyParent('verified', token ? { token } : {}), VERDICT_DISPLAY_MS);
    return;
  }

  const failures = (await getFailures()) + 1;
  await setFailures(failures);
  const left = MAX_FAILURES - failures;

  if (verdict === 'bot' || left <= 0) {
    finished = true;
    retryBar.classList.add('bm-hidden');
    document.getElementById('bm-back').classList.add('bm-hidden');
    document.getElementById('bm-leave').classList.add('bm-hidden');
    note.textContent = "We can't let you through this time, so we're taking you off this site for a little while.";
    setTimeout(() => notifyParent('lockout'), LOCKOUT_NOTICE_MS);
    return;
  }

  note.textContent = `You have ${triesLabel(left)} left.`;
  retryBar.classList.remove('bm-hidden');
}

function bindEvents() {
  document.getElementById('bm-leave').addEventListener('click', () => notifyParent('leave'));

  document.getElementById('bm-mode-standard').addEventListener('click', () => {
    if (currentMode === 'standard') return;
    currentMode = 'standard';
    preferredVisualMode = 'standard';
    fetchNewChallenge();
  });

  document.getElementById('bm-mode-accessible').addEventListener('click', () => {
    if (currentMode === 'accessible') return;
    currentMode = 'accessible';
    preferredVisualMode = 'accessible';
    fetchNewChallenge();
  });

  document.getElementById('bm-choose-visual').addEventListener('click', () => {
    openTask(preferredVisualMode);
  });

  document.getElementById('bm-mode-audio').addEventListener('click', () => {
    openTask('audio');
  });

  document.getElementById('bm-back').addEventListener('click', () => showIntro());

  document.getElementById('bm-audio-submit').addEventListener('click', () => {
    handleAudioSubmit();
  });

  document.getElementById('bm-audio-input').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') {
      e.preventDefault();
      handleAudioSubmit();
    }
  });

  document.getElementById('bm-start-btn').addEventListener('click', (e) => {
    if (!currentChallenge || !player) {
      fetchNewChallenge();
      return;
    }
    document.getElementById('bm-start-overlay').classList.add('bm-hidden');
    player.start({ x: e.clientX, y: e.clientY });
  });

  document.getElementById('bm-retry-btn').addEventListener('click', () => fetchNewChallenge());
  document.getElementById('bm-reload').addEventListener('click', () => fetchNewChallenge());
}

await loadPreferredMode();
if ((await getFailures()) >= MAX_FAILURES) notifyParent('lockout');
await refreshTriesLeft();
bindEvents();
showIntro();
document.getElementById('bm-choose-visual').focus();
