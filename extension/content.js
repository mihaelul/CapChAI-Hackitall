(() => {
  const GATE_ID = 'bucla-2080-gate';
  const verifiedForms = new WeakSet();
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
    frameEl.src = `${chrome.runtime.getURL('gate.html')}?host=${encodeURIComponent(location.host)}`;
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
    watchGate();
  }

  function watchGate() {
    const observer = new MutationObserver(() => {
      if (!pendingForm && !frameEl) {
        observer.disconnect();
        return;
      }
      if (frameEl && !frameEl.isConnected) {
        observer.disconnect();
        openGate();
      }
    });
    observer.observe(document.documentElement, { childList: true, subtree: true });
  }

  function submitVerified(form) {
    verifiedForms.add(form);
    form.requestSubmit ? form.requestSubmit() : form.submit();
  }

  window.addEventListener('message', (e) => {
    if (!frameEl || e.source !== frameEl.contentWindow) return;
    if (e.data?.source !== 'bucla-gate') return;
    const form = pendingForm;
    pendingForm = null;
    closeGate();
    if (e.data.type === 'verified' && form) submitVerified(form);
    else if (e.data.type === 'lockout') chrome.runtime.sendMessage({ type: 'GATE_LOCKOUT' });
    else if (e.data.type === 'leave') chrome.runtime.sendMessage({ type: 'GATE_LEAVE' });
  });

  document.addEventListener(
    'submit',
    async (e) => {
      const form = e.target;
      if (!(form instanceof HTMLFormElement)) return;
      if (verifiedForms.has(form)) {
        verifiedForms.delete(form);
        return;
      }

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

  chrome.runtime.sendMessage({ type: 'GATE_ENFORCE_LOCKOUT' });
})();
