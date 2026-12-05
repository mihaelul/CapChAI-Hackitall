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

function getManaged(keys) {
  return new Promise((resolve) => {
    if (!chrome.storage.managed) return resolve({});
    chrome.storage.managed.get(keys, (data) => resolve(chrome.runtime.lastError ? {} : data || {}));
  });
}

function getApiBase() {
  return new Promise(async (resolve) => {
    const managed = await getManaged(['apiBase']);
    if (typeof managed.apiBase === 'string' && managed.apiBase.trim()) return resolve(managed.apiBase.trim().replace(/\/+$/, ''));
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

const LOCKOUT_MS = 10 * 60 * 1000;

function siteOf(url) {
  try {
    const u = new URL(url);
    return { host: u.host, hostname: u.hostname, origin: u.origin, web: /^https?:$/.test(u.protocol) };
  } catch {
    return null;
  }
}

function blockedPageUrl(params) {
  return `${chrome.runtime.getURL('blocked.html')}?${new URLSearchParams(params)}`;
}

async function getLockouts() {
  const { lockouts = {} } = await chrome.storage.local.get('lockouts');
  return lockouts;
}

async function nextRuleId() {
  const rules = await chrome.declarativeNetRequest.getDynamicRules();
  return rules.reduce((max, r) => Math.max(max, r.id), 0) + 1;
}

async function lockSite(site) {
  const until = Date.now() + LOCKOUT_MS;
  const lockouts = await getLockouts();
  const previous = lockouts[site.host];
  const params = { reason: 'locked', site: site.host, origin: site.origin, until: String(until) };
  let ruleId = null;

  if (site.web) {
    ruleId = previous?.ruleId || (await nextRuleId());
    await chrome.declarativeNetRequest.updateDynamicRules({
      removeRuleIds: [ruleId],
      addRules: [
        {
          id: ruleId,
          priority: 1,
          action: { type: 'redirect', redirect: { extensionPath: `/blocked.html?${new URLSearchParams(params)}` } },
          condition: { requestDomains: [site.hostname], resourceTypes: ['main_frame', 'sub_frame'] },
        },
      ],
    });
  }

  lockouts[site.host] = { until, ruleId, origin: site.origin };
  await chrome.storage.local.set({ lockouts });
  chrome.alarms.create(`unlock:${site.host}`, { when: until });
  return blockedPageUrl(params);
}

async function unlockSite(host) {
  const lockouts = await getLockouts();
  const entry = lockouts[host];
  if (!entry) return;
  if (entry.ruleId) await chrome.declarativeNetRequest.updateDynamicRules({ removeRuleIds: [entry.ruleId] });
  delete lockouts[host];
  const { gateFailures = {} } = await chrome.storage.local.get('gateFailures');
  delete gateFailures[host];
  await chrome.storage.local.set({ lockouts, gateFailures });
  chrome.alarms.clear(`unlock:${host}`);
}

async function clearExpiredLockouts() {
  const lockouts = await getLockouts();
  for (const [host, entry] of Object.entries(lockouts)) {
    if (entry.until <= Date.now()) await unlockSite(host);
  }
}

async function clearAllLockouts() {
  const rules = await chrome.declarativeNetRequest.getDynamicRules();
  await chrome.declarativeNetRequest.updateDynamicRules({ removeRuleIds: rules.map((r) => r.id) });
  await chrome.alarms.clearAll();
  await chrome.storage.local.set({ lockouts: {}, gateFailures: {} });
}

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name.startsWith('unlock:')) unlockSite(alarm.name.slice('unlock:'.length));
});

chrome.runtime.onStartup.addListener(clearExpiredLockouts);

function updateBadge(blockedCount) {
  chrome.action.setBadgeText({ text: blockedCount > 0 ? String(blockedCount) : '' });
  chrome.action.setBadgeBackgroundColor({ color: '#cc4433' });
}

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg.type === 'GATE_LOCKOUT' || msg.type === 'GATE_LEAVE' || msg.type === 'GATE_ENFORCE_LOCKOUT') {
    const site = siteOf(sender.url || sender.tab?.url);
    const tabId = sender.tab?.id;
    if (!site || tabId == null) return false;
    (async () => {
      if (msg.type === 'GATE_LOCKOUT') {
        chrome.tabs.update(tabId, { url: await lockSite(site) });
      } else if (msg.type === 'GATE_LEAVE') {
        chrome.tabs.update(tabId, { url: blockedPageUrl({ reason: 'left', site: site.host, origin: site.origin }) });
      } else {
        await clearExpiredLockouts();
        const entry = (await getLockouts())[site.host];
        if (entry) {
          chrome.tabs.update(tabId, {
            url: blockedPageUrl({ reason: 'locked', site: site.host, origin: site.origin, until: String(entry.until) }),
          });
        }
      }
    })();
    return false;
  }

  if (msg.type === 'CLEAR_LOCKOUTS') {
    getManaged(['lockSettings']).then((managed) => {
      if (managed.lockSettings === true) return sendResponse({ ok: false, error: 'managed' });
      clearAllLockouts().then(() => sendResponse({ ok: true }));
    });
    return true;
  }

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
