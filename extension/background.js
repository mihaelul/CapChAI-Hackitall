const DEFAULT_API_BASE = 'http://127.0.0.1:8000';
const AUDIO_SERVER_OVERRIDE = '';

chrome.runtime.onInstalled.addListener(() => {
  chrome.storage.local.set({
    shieldEnabled: true,
    preferredMode: 'standard',
    apiBase: DEFAULT_API_BASE,
    stats: { humansVerified: 0, botsBlocked: 0 },
  });
});

function getApiBase() {
  return new Promise((resolve) => {
    chrome.storage.local.get(['apiBase'], (data) => {
      const raw = (data.apiBase || DEFAULT_API_BASE).trim().replace(/\/+$/, '');
      resolve(raw || DEFAULT_API_BASE);
    });
  });
}

async function getAudioBaseUrl() {
  if (AUDIO_SERVER_OVERRIDE) return AUDIO_SERVER_OVERRIDE.replace(/\/$/, '');
  return getApiBase();
}

function updateBadge(blockedCount) {
  chrome.action.setBadgeText({ text: blockedCount > 0 ? String(blockedCount) : '' });
  chrome.action.setBadgeBackgroundColor({ color: '#f43f5e' });
}

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg.type === 'RECORD_VERDICT') {
    chrome.storage.local.get(['stats'], (data) => {
      const stats = data.stats || { humansVerified: 0, botsBlocked: 0 };
      if (msg.verdict === 'human') stats.humansVerified += 1;
      else if (msg.verdict === 'bot') stats.botsBlocked += 1;
      chrome.storage.local.set({ stats });
      updateBadge(stats.botsBlocked);
    });
    return false;
  }

  if (msg.type === 'LOOP_FETCH_CHALLENGE') {
    getApiBase()
      .then(async (base) => {
        const r = await fetch(`${base}/api/loop/challenge`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ mode: msg.mode || 'standard' }),
        });
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        const data = await r.json();
        data.stream_url = base.replace(/^http/, 'ws') + data.stream_path;
        return data;
      })
      .then((data) => sendResponse({ ok: true, data }))
      .catch((err) => sendResponse({ ok: false, error: err.message }));
    return true;
  }

  if (msg.type === 'LOOP_VERIFY') {
    getApiBase()
      .then((base) =>
        fetch(`${base}/api/loop/verify`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(msg.payload),
        })
      )
      .then(async (r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        return r.json();
      })
      .then((data) => sendResponse({ ok: true, data }))
      .catch((err) => sendResponse({ ok: false, error: err.message }));
    return true;
  }

  if (msg.type === 'AUDIO_FETCH_CHALLENGE') {
    (async () => {
      try {
        const baseUrl = await getAudioBaseUrl();
        const res = await fetch(`${baseUrl}/api/audio/challenge`, { method: 'POST' });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        sendResponse({ ok: true, data });
      } catch (err) {
        sendResponse({ ok: false, error: err.message });
      }
    })();
    return true;
  }

  if (msg.type === 'AUDIO_VERIFY') {
    (async () => {
      try {
        const baseUrl = await getAudioBaseUrl();
        const res = await fetch(`${baseUrl}/api/audio/verify`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(msg.payload),
        });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        sendResponse({ ok: true, data });
      } catch (err) {
        sendResponse({ ok: false, error: err.message });
      }
    })();
    return true;
  }
});
