const AUDIO_SERVER_OVERRIDE = "https://miniature-orbit-5gvx4ppq74xg27jrj-8000.app.github.dev";

async function getAudioBaseUrl() {
  if (AUDIO_SERVER_OVERRIDE) return AUDIO_SERVER_OVERRIDE.replace(/\/$/, "");
  const data = await chrome.storage.local.get(["serverUrl"]);
  return (data.serverUrl || "http://localhost:8000").replace(/\/$/, "");
}

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {

  if (msg.type === "AUDIO_FETCH_CHALLENGE") {
    (async () => {
      try {
        const baseUrl = await getAudioBaseUrl();
        const res = await fetch(`${baseUrl}/api/audio/challenge`, { method: "POST" });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        sendResponse({ ok: true, data });
      } catch (err) {
        sendResponse({ ok: false, error: err.message });
      }
    })();
    return true;
  }

  if (msg.type === "AUDIO_VERIFY") {
    (async () => {
      try {
        const baseUrl = await getAudioBaseUrl();
        const res = await fetch(`${baseUrl}/api/audio/verify`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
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