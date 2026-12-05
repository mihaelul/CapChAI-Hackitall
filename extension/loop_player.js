/**
 * Player 60 FPS pentru buffer-ul binar 1-bit generat exclusiv pe server.
 * Clientul nu cunoaște poziția nucleului și nici momentele salturilor.
 */

function decodeBase64ToBytes(b64) {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) {
    bytes[i] = bin.charCodeAt(i);
  }
  return bytes;
}

export class LoopPlayer {
  constructor(canvas, challenge, { onProgress, onComplete } = {}) {
    this.canvas = canvas;
    this.ctx = canvas.getContext('2d');
    this.challenge = challenge;
    this.onProgress = onProgress || (() => {});
    this.onComplete = onComplete || (() => {});

    this.gridW = challenge.grid_w;
    this.gridH = challenge.grid_h;
    this.scale = challenge.scale || 3;
    this.fps = challenge.fps || 60;
    this.frameCount = challenge.frame_count;
    this.mode = challenge.mode || 'standard';

    // Canvas nativ la rezoluția grilei, scalat crisp 3x via CSS
    this.canvas.width = this.gridW;
    this.canvas.height = this.gridH;
    this.canvas.style.width = `${this.gridW * this.scale}px`;
    this.canvas.style.height = `${this.gridH * this.scale}px`;
    this.canvas.style.imageRendering = 'pixelated';

    this.packed = decodeBase64ToBytes(challenge.frames_b64);
    this.bytesPerFrame = (this.gridW * this.gridH) >> 3;
    this.imgData = this.ctx.createImageData(this.gridW, this.gridH);

    this.rafId = null;
    this.running = false;
    this.startTime = 0;
    this.currentFrame = 0;

    this.hasPointer = false;
    this.lastX = 0;
    this.lastY = 0;
    this.samples = [];
    this.keyFrames = [];

    this._onPointerMove = this._handlePointer.bind(this);
    this._onKeyDown = this._handleKeyDown.bind(this);

    // Desenează primul cadru (zgomot pur static) înainte de pornire
    this._renderFrame(0);
  }

  _renderFrame(frameIdx) {
    const data = this.imgData.data;
    const baseOffset = frameIdx * this.bytesPerFrame;
    const totalPixels = this.gridW * this.gridH;

    // Contrast moderat, sigur vizual (slate închis vs. slate deschis, fără alb/negru strident)
    for (let p = 0; p < totalPixels; p++) {
      const byte = this.packed[baseOffset + (p >> 3)];
      const bit = (byte >> (7 - (p & 7))) & 1;
      const dst = p << 2;
      if (bit) {
        data[dst] = 165;
        data[dst + 1] = 186;
        data[dst + 2] = 204;
      } else {
        data[dst] = 24;
        data[dst + 1] = 35;
        data[dst + 2] = 52;
      }
      data[dst + 3] = 255;
    }
    this.ctx.putImageData(this.imgData, 0, 0);
  }

  _handlePointer(e) {
    if (!this.running || this.mode !== 'standard') return;
    const rect = this.canvas.getBoundingClientRect();
    const x = ((e.clientX - rect.left) / rect.width) * (this.gridW * this.scale);
    const y = ((e.clientY - rect.top) / rect.height) * (this.gridH * this.scale);
    this.hasPointer = true;
    this.lastX = x;
    this.lastY = y;
    this.samples.push({
      f: this.currentFrame,
      x: Math.round(x * 10) / 10,
      y: Math.round(y * 10) / 10,
    });
  }

  _handleKeyDown(e) {
    if (!this.running || this.mode !== 'accessible') return;
    if (e.code === 'Space' || e.key === ' ') {
      e.preventDefault();
      this.keyFrames.push(this.currentFrame);
    }
  }

  start(initialClientPos = null) {
    if (this.running) return;
    this.running = true;
    this.samples = [];
    this.keyFrames = [];
    this.currentFrame = 0;

    if (initialClientPos) {
      const rect = this.canvas.getBoundingClientRect();
      this.lastX = ((initialClientPos.x - rect.left) / rect.width) * (this.gridW * this.scale);
      this.lastY = ((initialClientPos.y - rect.top) / rect.height) * (this.gridH * this.scale);
      this.hasPointer = true;
    }

    this.canvas.addEventListener('pointermove', this._onPointerMove);
    this.canvas.addEventListener('pointerdown', this._onPointerMove);
    window.addEventListener('keydown', this._onKeyDown, true);

    this.startTime = performance.now();
    let lastRenderedFrame = -1;

    const tick = (now) => {
      if (!this.running) return;
      const elapsedSec = (now - this.startTime) / 1000;
      const frameIdx = Math.floor(elapsedSec * this.fps);

      if (frameIdx >= this.frameCount) {
        this.stop();
        this.onProgress(100);
        this.onComplete({
          challenge_id: this.challenge.challenge_id,
          mode: this.mode,
          samples: this.samples,
          key_frames: this.keyFrames,
          env: {
            webdriver: Boolean(navigator.webdriver),
            touch: 'ontouchstart' in window || navigator.maxTouchPoints > 0,
          },
        });
        return;
      }

      if (frameIdx !== lastRenderedFrame) {
        this.currentFrame = frameIdx;
        this._renderFrame(frameIdx);
        lastRenderedFrame = frameIdx;

        // Înregistrăm poziția cursorului pe fiecare cadru (inclusiv când mâna stă pe nucleu)
        if (this.mode === 'standard' && this.hasPointer) {
          this.samples.push({
            f: frameIdx,
            x: Math.round(this.lastX * 10) / 10,
            y: Math.round(this.lastY * 10) / 10,
          });
        }

        this.onProgress(Math.round((frameIdx / this.frameCount) * 100));
      }

      this.rafId = requestAnimationFrame(tick);
    };

    this.rafId = requestAnimationFrame(tick);
  }

  stop() {
    this.running = false;
    if (this.rafId) {
      cancelAnimationFrame(this.rafId);
      this.rafId = null;
    }
    this.canvas.removeEventListener('pointermove', this._onPointerMove);
    this.canvas.removeEventListener('pointerdown', this._onPointerMove);
    window.removeEventListener('keydown', this._onKeyDown, true);
  }
}

/**
 * Desenează curba distanței față de nucleu în timp + liniile verticale ale salturilor.
 */
export function renderResponseCurve(canvas, curve, verdict) {
  if (!canvas || !curve || curve.length < 2) return;
  const ctx = canvas.getContext('2d');
  const w = (canvas.width = 416);
  const h = (canvas.height = 86);

  ctx.clearRect(0, 0, w, h);
  ctx.fillStyle = '#050911';
  ctx.fillRect(0, 0, w, h);

  const maxT = 5000;
  const maxDist = 220;
  const padL = 8, padR = 8, padT = 12, padB = 14;
  const plotW = w - padL - padR;
  const plotH = h - padT - padB;

  // Zona de captură a țintei (dist <= 55px)
  const capY = padT + plotH * (1 - 55 / maxDist);
  ctx.fillStyle = 'rgba(16, 185, 129, 0.09)';
  ctx.fillRect(padL, capY, plotW, padT + plotH - capY);

  // Linii verticale pentru momentele salturilor secrete
  ctx.strokeStyle = 'rgba(244, 63, 94, 0.65)';
  ctx.setLineDash([3, 3]);
  ctx.lineWidth = 1;
  for (const pt of curve) {
    if (pt.jump) {
      const x = padL + (pt.t_ms / maxT) * plotW;
      ctx.beginPath();
      ctx.moveTo(x, padT);
      ctx.lineTo(x, padT + plotH);
      ctx.stroke();
    }
  }
  ctx.setLineDash([]);

  // Curba distanței față de nucleu
  ctx.strokeStyle = verdict === 'human' ? '#10b981' : verdict === 'retry' ? '#f59e0b' : '#f43f5e';
  ctx.lineWidth = 2;
  ctx.beginPath();
  let started = false;
  for (const pt of curve) {
    if (pt.dist_px === null || pt.dist_px === undefined) continue;
    const x = padL + (pt.t_ms / maxT) * plotW;
    const clamped = Math.min(maxDist, pt.dist_px);
    const y = padT + plotH * (1 - clamped / maxDist);
    if (!started) {
      ctx.moveTo(x, y);
      started = true;
    } else {
      ctx.lineTo(x, y);
    }
  }
  ctx.stroke();

  // Etichete discrete
  ctx.fillStyle = '#71717a';
  ctx.font = '9px monospace';
  ctx.fillText('0s', padL, h - 3);
  ctx.fillText('Salturi nucleu (roșu) vs. Răspuns cursor', padL + 75, 10);
  ctx.fillText('5s', w - 20, h - 3);
}