const state = {
  pointer: [],
  keys: [],
  inputs: [],
  marks: { start: null, end: null, submit: null },
  env: {
    webdriver: Boolean(navigator.webdriver),
    touch: 'ontouchstart' in window || navigator.maxTouchPoints > 0,
    reducedMotion: window.matchMedia('(prefers-reduced-motion: reduce)').matches,
    refreshRate: 60,
  },
};

let isTracking = false;
let lastMoveTime = 0;

function onPointerMove(e) {
  if (!isTracking) return;
  const now = performance.now();
  if (now - lastMoveTime < 16) return;
  lastMoveTime = now;
  state.pointer.push({
    x: Math.round(e.clientX),
    y: Math.round(e.clientY),
    t: Math.round(now),
    type: 'move',
    device: e.pointerType || 'mouse',
  });
}

function onPointerDown(e) {
  if (!isTracking) return;
  state.pointer.push({
    x: Math.round(e.clientX),
    y: Math.round(e.clientY),
    t: Math.round(performance.now()),
    type: 'click',
    device: e.pointerType || 'mouse',
  });
}

function onKeyDown(e) {
  if (!isTracking) return;
  state.keys.push({
    t: Math.round(performance.now()),
    isChar: e.key.length === 1,
  });
}

function onInput(e) {
  if (!isTracking) return;
  state.inputs.push({
    t: Math.round(performance.now()),
    inputType: e.inputType || 'unknown',
    length: e.target?.value?.length ?? 0,
  });
}

export function startTracking(rootTarget = window) {
  resetTracking();
  isTracking = true;
  window.addEventListener('pointermove', onPointerMove, { passive: true });
  window.addEventListener('pointerdown', onPointerDown, { passive: true });
  rootTarget.addEventListener('keydown', onKeyDown, { passive: true });
  rootTarget.addEventListener('input', onInput, { passive: true });
}

export function stopTracking(rootTarget = window) {
  isTracking = false;
  window.removeEventListener('pointermove', onPointerMove);
  window.removeEventListener('pointerdown', onPointerDown);
  rootTarget.removeEventListener('keydown', onKeyDown);
  rootTarget.removeEventListener('input', onInput);
}

export function markStimulus(stage) {
  state.marks[stage] = Math.round(performance.now());
}

export function resetTracking() {
  state.pointer = [];
  state.keys = [];
  state.inputs = [];
  state.marks = { start: null, end: null, submit: null };
}

export function getTelemetry() {
  markStimulus('submit');
  return structuredClone(state);
}