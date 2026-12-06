const toggleShield = document.getElementById('toggle-shield');
const selectMode = document.getElementById('select-mode');
const inputApi = document.getElementById('input-api');
const statusDot = document.getElementById('status-dot');
const statHumans = document.getElementById('stat-humans');
const statBots = document.getElementById('stat-bots');
const serverList = document.getElementById('server-list');

const DEFAULT_GATEWAY = 'http://127.0.0.1:8080';

function serverRow(online, name, url) {
  const row = document.createElement('div');
  row.className = 'srv';
  const dot = document.createElement('span');
  dot.className = `dot ${online ? 'online' : 'offline'}`;
  const label = Object.assign(document.createElement('span'), { className: 'srv-name', textContent: name });
  const addr = Object.assign(document.createElement('span'), { className: 'srv-url', textContent: url });
  row.append(dot, label, addr);
  return row;
}

async function refreshServers(base) {
  serverList.replaceChildren();
  const short = base.replace(/^https?:\/\//, '');
  let gateway = null;
  try {
    const res = await fetch(`${base}/health`, { cache: 'no-store' });
    if (res.ok) gateway = await res.json();
  } catch (_) {}

  serverList.append(serverRow(Boolean(gateway), gateway ? 'Gateway (main)' : 'Gateway offline', short));
  if (!gateway) return;

  try {
    const res = await fetch(`${base}/api/servers`, { cache: 'no-store' });
    if (!res.ok) return;
    const { servers = [] } = await res.json();
    for (const s of servers) {
      serverList.append(serverRow(s.online, s.name || s.key, (s.url || '').replace(/^https?:\/\//, '')));
    }
  } catch (_) {}
}

chrome.storage.local.get(['shieldEnabled', 'preferredMode', 'apiBase', 'stats'], (data) => {
  const enabled = data.shieldEnabled !== false;
  toggleShield.checked = enabled;
  statusDot.classList.toggle('off', !enabled);
  selectMode.value = data.preferredMode === 'accessible' ? 'accessible' : 'standard';
  inputApi.value = data.apiBase || DEFAULT_GATEWAY;
  statHumans.textContent = data.stats?.humansVerified ?? 0;
  statBots.textContent = data.stats?.botsBlocked ?? 0;
  refreshServers(inputApi.value);
});

toggleShield.addEventListener('change', () => {
  const enabled = toggleShield.checked;
  statusDot.classList.toggle('off', !enabled);
  chrome.storage.local.set({ shieldEnabled: enabled });
});

selectMode.addEventListener('change', () => {
  chrome.storage.local.set({ preferredMode: selectMode.value });
});

inputApi.addEventListener('change', () => {
  const val = inputApi.value.trim().replace(/\/+$/, '') || DEFAULT_GATEWAY;
  inputApi.value = val;
  chrome.storage.local.set({ apiBase: val });
  refreshServers(val);
});

if (chrome.storage.managed) {
  chrome.storage.managed.get(['shieldEnabled', 'apiBase', 'lockSettings'], (managed) => {
    if (chrome.runtime.lastError || !managed) return;
    if (typeof managed.shieldEnabled === 'boolean') {
      toggleShield.checked = managed.shieldEnabled;
      toggleShield.disabled = true;
      toggleShield.title = 'Set by your administrator';
    }
    if (typeof managed.apiBase === 'string' && managed.apiBase) {
      inputApi.value = managed.apiBase;
      inputApi.disabled = true;
      inputApi.title = 'Set by your administrator';
      refreshServers(managed.apiBase);
    }
    if (managed.lockSettings === true) {
      const button = document.getElementById('btn-clear-lockouts');
      button.disabled = true;
      button.title = 'Set by your administrator';
    }
  });
}

document.getElementById('btn-open-portal').addEventListener('click', () => {
  chrome.tabs.create({ url: chrome.runtime.getURL('demo.html') });
  window.close();
});

document.getElementById('btn-trigger-now').addEventListener('click', async () => {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (tab?.id) {
    chrome.tabs.sendMessage(tab.id, { type: 'MANUAL_TRIGGER_GATE' });
    window.close();
  }
});
document.getElementById('btn-clear-lockouts').addEventListener('click', async () => {
  const button = document.getElementById('btn-clear-lockouts');
  await chrome.runtime.sendMessage({ type: 'CLEAR_LOCKOUTS' });
  button.textContent = 'All sites unlocked';
});
