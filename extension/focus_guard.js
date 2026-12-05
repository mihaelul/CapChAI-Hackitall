(() => {
  const GATE_ID = 'bucla-2080-gate';
  const isGate = (node) => node instanceof HTMLIFrameElement && node.id === GATE_ID;

  for (const type of ['focusout', 'blur', 'focusin', 'focus']) {
    window.addEventListener(
      type,
      (e) => {
        if (isGate(e.target) || isGate(e.relatedTarget)) e.stopImmediatePropagation();
      },
      true
    );
  }
})();
