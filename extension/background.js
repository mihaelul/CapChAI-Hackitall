const API_BASE = 'http://127.0.0.1:8000';

chrome.runtime.onInstalled.addListener(() => {
  chrome.storage.local.set({
    shieldEnabled: true,
    preferredMode: 'visual',
    useBackendApi: false,
    stats: { humansVerified: 0, botsBlocked: 0 },
  });
});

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

  if (msg.type === 'API_FETCH_CHALLENGE') {
    fetch(`${API_BASE}/api/challenge`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ mode: msg.mode }),
    })
      .then((r) => r.json())
      .then((data) => sendResponse({ ok: true, data }))
      .catch((err) => sendResponse({ ok: false, error: err.message }));
    return true;
  }

  if (msg.type === 'API_SUBMIT_CHALLENGE') {
    fetch(`${API_BASE}/api/challenge/${msg.challengeId}/submit`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(msg.payload),
    })
      .then((r) => r.json())
      .then((data) => sendResponse({ ok: true, data }))
      .catch((err) => sendResponse({ ok: false, error: err.message }));
    return true;
  }
});

function updateBadge(blockedCount) {
  chrome.action.setBadgeText({ text: blockedCount > 0 ? String(blockedCount) : '' });
  chrome.action.setBadgeBackgroundColor({ color: '#f43f5e' });
}