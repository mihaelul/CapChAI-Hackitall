(() => {
  const GATE_ID = 'bucla-2080-gate';
  const EXT_ORIGIN = chrome.runtime.getURL('').replace(/\/$/, '');
  const verifiedForms = new WeakSet();
  let frameEl = null;
  let pendingForm = null;

  function isShieldEnabled() {
    return new Promise((resolve) => {
      const local = () => chrome.storage.local.get(['shieldEnabled'], (data) => resolve(data.shieldEnabled !== false));
      if (!chrome.storage.managed) return local();
      chrome.storage.managed.get(['shieldEnabled'], (managed) => {
        if (!chrome.runtime.lastError && typeof managed?.shieldEnabled === 'boolean') resolve(managed.shieldEnabled);
        else local();
      });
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
    frameEl.src = `${chrome.runtime.getURL('gate.html')}?host=${encodeURIComponent(location.host)}&origin=${encodeURIComponent(location.origin)}`;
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

  function attachToken(form, token) {
    if (!token || !form.hasAttribute('data-bucla-token')) return;
    let input = form.querySelector('input[name="bucla_token"]');
    if (!input) {
      input = Object.assign(document.createElement('input'), { type: 'hidden', name: 'bucla_token' });
      form.appendChild(input);
    }
    input.value = token;
  }

  function submitVerified(form) {
    verifiedForms.add(form);
    form.requestSubmit ? form.requestSubmit() : form.submit();
  }

  window.addEventListener('message', (e) => {
    if (!frameEl || e.source !== frameEl.contentWindow || e.origin !== EXT_ORIGIN) return;
    if (e.data?.source !== 'bucla-gate') return;
    const form = pendingForm;
    pendingForm = null;
    closeGate();
    if (e.data.type === 'verified' && form) {
      attachToken(form, e.data.token);
      submitVerified(form);
    }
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
