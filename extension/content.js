(() => {
  const GATE_ID = 'bucla-2080-gate';
  let frameEl = null;
  let pendingForm = null;

  function isShieldEnabled() {
    return new Promise((resolve) => {
      chrome.storage.local.get(['shieldEnabled'], (data) => resolve(data.shieldEnabled !== false));
    });
  }

  function closeGate() {
    if (frameEl) {
      frameEl.remove();
      frameEl = null;
    }
  }

  function openGate() {
    closeGate();
    frameEl = document.createElement('iframe');
    frameEl.id = GATE_ID;
    frameEl.setAttribute('data-testid', 'bucla-gate');
    frameEl.setAttribute('allow', 'autoplay');
    frameEl.src = chrome.runtime.getURL('gate.html');
    Object.assign(frameEl.style, {
      position: 'fixed',
      inset: '0',
      width: '100vw',
      height: '100vh',
      border: '0',
      margin: '0',
      padding: '0',
      zIndex: '2147483647',
      background: 'transparent',
      colorScheme: 'light',
    });
    frameEl.addEventListener('load', () => frameEl?.focus());
    document.documentElement.appendChild(frameEl);
  }

  function submitVerified(form) {
    form.dataset.buclaVerified = 'true';
    form.requestSubmit ? form.requestSubmit() : form.submit();
  }

  window.addEventListener('message', (e) => {
    if (!frameEl || e.source !== frameEl.contentWindow) return;
    if (e.data?.source !== 'bucla-gate') return;
    const form = pendingForm;
    pendingForm = null;
    closeGate();
    if (e.data.type === 'verified' && form) submitVerified(form);
  });

  document.addEventListener(
    'submit',
    async (e) => {
      const form = e.target;
      if (!(form instanceof HTMLFormElement)) return;
      if (form.dataset.buclaVerified === 'true') return;

      e.preventDefault();
      e.stopImmediatePropagation();

      if (!(await isShieldEnabled())) {
        submitVerified(form);
        return;
      }

      pendingForm = form;
      openGate();
    },
    true
  );

  chrome.runtime.onMessage.addListener((msg) => {
    if (msg.type === 'MANUAL_TRIGGER_GATE') {
      pendingForm = null;
      openGate();
    }
  });
})();
