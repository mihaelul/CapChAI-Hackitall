const toggleShield = document.getElementById('toggle-shield');
const selectMode = document.getElementById('select-mode');
const inputApi = document.getElementById('input-api');
const statusDot = document.getElementById('status-dot');
const statHumans = document.getElementById('stat-humans');
const statBots = document.getElementById('stat-bots');

chrome.storage.local.get(['shieldEnabled', 'preferredMode', 'apiBase', 'stats'], (data) => {
  const enabled = data.shieldEnabled !== false;
  toggleShield.checked = enabled;
  statusDot.classList.toggle('off', !enabled);
  selectMode.value = data.preferredMode === 'accessible' ? 'accessible' : 'standard';
  inputApi.value = data.apiBase || 'http://127.0.0.1:8000';
  statHumans.textContent = data.stats?.humansVerified ?? 0;
  statBots.textContent = data.stats?.botsBlocked ?? 0;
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
  const val = inputApi.value.trim().replace(/\/+$/, '') || 'http://127.0.0.1:8000';
  inputApi.value = val;
  chrome.storage.local.set({ apiBase: val });
});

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
