import { LoopPlayer, renderResponseCurve } from '../extension/loop_player.js';

const params = new URLSearchParams(location.search);
const API = (params.get('api') || 'http://127.0.0.1:8000').replace(/\/+$/, '');
if (params.get('observer') === '0') document.body.classList.add('no-observer');

const $ = (id) => document.getElementById(id);
const canvas = $('cv');
const startBtn = $('start');
const ring = $('agent-cursor');
const trail = $('trail').getContext('2d');

let player = null;

const lab = {
  state: 'loading', // loading | ready | running | verifying | done | error
  error: null,
  result: null,
  challengeId: null,
  totalFrames: 300,
  fps: 60,
  get frame() {
    return player ? player.currentFrame : -1;
  },
  rects() {
    const r = (el) => {
      const b = el.getBoundingClientRect();
      return { x: b.left, y: b.top, w: b.width, h: b.height };
    };
    return { canvas: r(canvas), start: r(startBtn) };
  },
  log(entry) {
    const div = document.createElement('div');
    div.className = entry.kind || 'info';
    div.textContent = entry.text;
    $('log').appendChild(div);
    $('log').scrollTop = $('log').scrollHeight;
  },
  setMeta(text) {
    $('meta').textContent = text;
  },
};
window.__lab = lab;

function setState(s) {
  lab.state = s;
  $('st').textContent = s;
}

document.addEventListener('mousemove', (e) => {
  ring.style.display = 'block';
  ring.style.left = `${e.clientX}px`;
  ring.style.top = `${e.clientY}px`;
  const c = canvas.getBoundingClientRect();
  const x = e.clientX - c.left;
  const y = e.clientY - c.top;
  $('cur').textContent = `${Math.round(x)},${Math.round(y)}`;
  if (lab.state === 'running') {
    const t = Math.max(0, lab.frame) / lab.totalFrames;
    trail.fillStyle = `hsl(${120 - 120 * t}, 90%, 55%)`;
    trail.fillRect(x - 1.5, y - 1.5, 3, 3);
  }
});

async function loadChallenge() {
  setState('loading');
  try {
    const r = await fetch(`${API}/api/loop/challenge`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ mode: 'standard' }),
    });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const challenge = await r.json();
    challenge.stream_url = API.replace(/^http/, 'ws') + challenge.stream_path;
    lab.challengeId = challenge.challenge_id;
    lab.totalFrames = challenge.frame_count;
    lab.fps = challenge.fps;
    $('tf').textContent = String(challenge.frame_count);
    player = new LoopPlayer(canvas, challenge, {
      onProgress: (pct) => {
        $('progress').style.width = `${pct}%`;
        $('fr').textContent = String(player ? player.currentFrame : '-');
      },
      onComplete: verify,
      onError: (message) => {
        lab.error = message;
        $('hint').textContent = message;
        if (player?.running) player.stop();
        setState('error');
      },
    });
    startBtn.disabled = false;
    startBtn.textContent = `Pornește (${Math.round(challenge.frame_count / challenge.fps)}s)`;
    setState('ready');
  } catch (err) {
    lab.error = `Nu pot lua challenge de la ${API}: ${err.message}`;
    $('hint').textContent = lab.error;
    setState('error');
  }
}

async function verify(payload) {
  setState('verifying');
  $('hint').textContent = 'Serverul evaluează…';
  try {
    const r = await fetch(`${API}/api/loop/verify`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    lab.result = await r.json();
    lab.result.samples_sent = payload.samples.length;
    showVerdict(lab.result);
    $('hint').textContent = 'Gata.';
    setState('done');
  } catch (err) {
    lab.error = `Eroare la verificare: ${err.message}`;
    $('hint').textContent = lab.error;
    setState('error');
  }
}

function showVerdict({ verdict, score, reasons = [], curve = [] }) {
  const titles = { human: '✓ OM', retry: '⚠ LA LIMITĂ', bot: '✕ BOT' };
  $('verdict').className = verdict;
  $('v-title').textContent = `${titles[verdict] || verdict} — scor ${score}/100`;
  $('v-reasons').innerHTML = '';
  for (const r of reasons) {
    const li = document.createElement('li');
    li.textContent = r;
    $('v-reasons').appendChild(li);
  }
  if (curve.length > 2) renderResponseCurve($('curve'), curve, verdict);
}

startBtn.addEventListener('click', (e) => {
  if (!player || lab.state !== 'ready') return;
  $('start-overlay').classList.add('hidden');
  trail.clearRect(0, 0, 420, 240);
  setState('running');
  player.start({ x: e.clientX, y: e.clientY });
});

loadChallenge();
