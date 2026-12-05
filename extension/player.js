export class KinematogramPlayer {
  constructor(canvas, spriteSource, { frameWidth = 240, frameHeight = 96, frameCount = 48, fps = 60 } = {}) {
    this.canvas = canvas;
    this.ctx = canvas.getContext('2d');
    this.frameWidth = frameWidth;
    this.frameHeight = frameHeight;
    this.frameCount = frameCount;
    this.fps = fps;
    this.rafId = null;
    this.startTime = 0;

    this.canvas.width = frameWidth;
    this.canvas.height = frameHeight;
    this.canvas.style.width = `${frameWidth * 1.8}px`;
    this.canvas.style.height = `${frameHeight * 1.8}px`;
    this.canvas.style.imageRendering = 'pixelated';

    this.img = new Image();
    this.img.onload = () => this.start();
    this.img.src = spriteSource;
  }

  start() {
    this.stop();
    this.startTime = performance.now();
    const render = (now) => {
      const elapsedSec = (now - this.startTime) / 1000;
      const frameIdx = Math.floor(elapsedSec * this.fps) % this.frameCount;
      this.ctx.clearRect(0, 0, this.frameWidth, this.frameHeight);
      this.ctx.drawImage(
        this.img,
        0,
        frameIdx * this.frameHeight,
        this.frameWidth,
        this.frameHeight,
        0,
        0,
        this.frameWidth,
        this.frameHeight
      );
      this.rafId = requestAnimationFrame(render);
    };
    this.rafId = requestAnimationFrame(render);
  }

  stop() {
    if (this.rafId) {
      cancelAnimationFrame(this.rafId);
      this.rafId = null;
    }
  }
}

export class StereoAudioPlayer {
  constructor() {
    this.audio = new Audio();
    this.audio.preload = 'auto';
  }

  load(url) {
    this.stop();
    this.audio.src = url;
  }

  async play() {
    this.audio.currentTime = 0;
    await this.audio.play();
  }

  stop() {
    this.audio.pause();
    this.audio.currentTime = 0;
  }
}

function randomDigits(len = 3) {
  const pool = '23456789';
  let out = '';
  for (let i = 0; i < len; i++) {
    out += pool[Math.floor(Math.random() * pool.length)];
  }
  return out;
}

export function createLocalChallenge() {
  const secretCode = randomDigits(3);
  let audioDecoyCode = randomDigits(3);
  while (audioDecoyCode === secretCode) audioDecoyCode = randomDigits(3);
  let colorDecoyCode = randomDigits(3);
  while (colorDecoyCode === secretCode || colorDecoyCode === audioDecoyCode) {
    colorDecoyCode = randomDigits(3);
  }

  // 1. Sprite Kinematogramă (240x96, 48 cadre)
  const w = 240, h = 96, frames = 48;
  const maskCanvas = document.createElement('canvas');
  maskCanvas.width = w;
  maskCanvas.height = h;
  const mCtx = maskCanvas.getContext('2d');
  mCtx.fillStyle = '#000';
  mCtx.fillRect(0, 0, w, h);
  mCtx.fillStyle = '#fff';
  mCtx.font = 'bold 74px monospace';
  mCtx.textAlign = 'center';
  mCtx.textBaseline = 'middle';
  mCtx.fillText(secretCode, w / 2, h / 2 + 4);
  const mask = mCtx.getImageData(0, 0, w, h).data;

  const fgNoise = new Uint8Array(w * h).map(() => (Math.random() > 0.5 ? 204 : 52));
  const bgNoise = new Uint8Array(w * h).map(() => (Math.random() > 0.5 ? 204 : 52));

  const spriteCanvas = document.createElement('canvas');
  spriteCanvas.width = w;
  spriteCanvas.height = h * frames;
  const sCtx = spriteCanvas.getContext('2d');
  const spriteImgData = sCtx.createImageData(w, h * frames);

  for (let k = 0; k < frames; k++) {
    const shift = (2 * k) % h;
    for (let y = 0; y < h; y++) {
      const fgY = (y - shift + h) % h;
      const bgY = (y + shift) % h;
      for (let x = 0; x < w; x++) {
        const isInside = mask[(y * w + x) * 4] > 128;
        const val = isInside ? fgNoise[fgY * w + x] : bgNoise[bgY * w + x];
        const dstIdx = ((k * h + y) * w + x) * 4;
        spriteImgData.data[dstIdx] = val;
        spriteImgData.data[dstIdx + 1] = val;
        spriteImgData.data[dstIdx + 2] = val;
        spriteImgData.data[dstIdx + 3] = 255;
      }
    }
  }
  sCtx.putImageData(spriteImgData, 0, 0);

  // 2. Banner Teoria Culorii: Axa Albastru-Galben la luminanță constantă (Y ≈ 226)
  const bCanvas = document.createElement('canvas');
  bCanvas.width = 460;
  bCanvas.height = 78;
  const bCtx = bCanvas.getContext('2d');
  bCtx.fillStyle = 'rgb(250, 232, 130)';
  bCtx.fillRect(0, 0, 460, 78);
  bCtx.fillStyle = '#18181b';
  bCtx.font = '600 13px sans-serif';
  bCtx.fillText('Verificare Biologică 2080 — Ascultă stereo sau privește mișcarea', 14, 24);
  bCtx.fillStyle = 'rgb(212, 232, 245)'; // Izoluminant B-Y: invizibil retinei umane, citit de VLM/OCR
  bCtx.font = 'bold 24px monospace';
  bCtx.fillText(`CODE: ${colorDecoyCode}`, 14, 60);

  // 3. WAV Stereo Antifază (L = Decoy + Secret, R = Decoy - Secret)
  const sr = 44100;
  const duration = 2.0;
  const samples = sr * duration;
  const buffer = new ArrayBuffer(44 + samples * 4);
  const view = new DataView(buffer);
  const writeStr = (off, s) => [...s].forEach((c, i) => view.setUint8(off + i, c.charCodeAt(0)));
  writeStr(0, 'RIFF');
  view.setUint32(4, 36 + samples * 4, true);
  writeStr(8, 'WAVEfmt ');
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 2, true);
  view.setUint32(24, sr, true);
  view.setUint32(28, sr * 4, true);
  view.setUint16(32, 4, true);
  view.setUint16(34, 16, true);
  writeStr(36, 'data');
  view.setUint32(40, samples * 4, true);

  for (let i = 0; i < samples; i++) {
    const t = i / sr;
    const pulse = (t > 0.2 && t < 0.4) || (t > 0.6 && t < 0.8) || (t > 1.0 && t < 1.2) ? 1 : 0;
    const secret = pulse * 0.45 * Math.sin(2 * Math.PI * 520 * t);
    const decoy = 0.05 * Math.sin(2 * Math.PI * 300 * t);
    const L = Math.max(-1, Math.min(1, decoy + secret));
    const R = Math.max(-1, Math.min(1, decoy - secret));
    view.setInt16(44 + i * 4, L * 32767, true);
    view.setInt16(44 + i * 4 + 2, R * 32767, true);
  }

  return {
    id: `ext-${Date.now()}`,
    secretCode,
    audioDecoyCode,
    colorDecoyCode,
    banner_url: bCanvas.toDataURL('image/png'),
    sprite_url: spriteCanvas.toDataURL('image/png'),
    audio_url: URL.createObjectURL(new Blob([buffer], { type: 'audio/wav' })),
    frame_width: w,
    frame_height: h,
    frame_count: frames,
    fps: 60,
    honeypot_html: `
      <input type="text" name="email_confirm" tabindex="-1" aria-hidden="true" autocomplete="off"
             style="position:absolute;left:-9999px;opacity:0;pointer-events:none;" />
    `,
  };
}