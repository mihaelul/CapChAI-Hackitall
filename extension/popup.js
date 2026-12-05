const toggleShield = document.getElementById('toggle-shield');
const selectMode = document.getElementById('select-mode');
const selectSource = document.getElementById('select-source');
const statusDot = document.getElementById('status-dot');
const statHumans = document.getElementById('stat-humans');
const statBots = document.getElementById('stat-bots');
const btnTriggerNow = document.getElementById('btn-trigger-now');

chrome.storage.local.get(['shieldEnabled', 'preferredMode', 'useBackendApi', 'stats'], (data) => {
  const enabled = data.shieldEnabled !== false;
  toggleShield.checked = enabled;
  statusDot.classList.toggle('off', !enabled);
  selectMode.value = data.preferredMode || 'visual';
  selectSource.value = data.useBackendApi ? 'api' : 'offline';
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

selectSource.addEventListener('change', () => {
  chrome.storage.local.set({ useBackendApi: selectSource.value === 'api' });
});

btnTriggerNow.addEventListener('click', async () => {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (tab?.id) {
    chrome.tabs.sendMessage(tab.id, { type: 'MANUAL_TRIGGER_GATE' });
    window.close();
  }
});