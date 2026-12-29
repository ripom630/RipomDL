// RipomDL Chrome extension — background service worker.
//
// Sends URLs to the RipomDL desktop app, which runs a tiny local
// server on http://127.0.0.1:8765 (see server.py in the app).
// Nothing leaves this computer: the URL goes only to localhost.

const APP_URL = "http://127.0.0.1:8765/add";
const PING_URL = "http://127.0.0.1:8765/ping";

async function sendToRipomDL(url) {
  if (!url || !/^https?:\/\//i.test(url)) return { ok: false, error: "Not a web link." };
  try {
    const res = await fetch(APP_URL, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url })
    });
    const data = await res.json().catch(() => ({}));
    if (res.ok && data.ok) return { ok: true };
    return { ok: false, error: data.error || "RipomDL said no." };
  } catch (e) {
    // The app is not running, or its server did not answer.
    return { ok: false, error: "RipomDL is not running — open the app first." };
  }
}

async function pingApp() {
  try {
    const res = await fetch(PING_URL);
    const data = await res.json().catch(() => ({}));
    return res.ok && data.ok;
  } catch (e) {
    return false;
  }
}

// -- Right-click menu ----------------------------------------------------
chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({
    id: "ripomdl-download-link",
    title: "Download with RipomDL",
    contexts: ["link"]
  });
  chrome.contextMenus.create({
    id: "ripomdl-download-video",
    title: "Download video with RipomDL",
    contexts: ["video"]
  });
  chrome.contextMenus.create({
    id: "ripomdl-download-audio",
    title: "Download audio with RipomDL",
    contexts: ["audio"]
  });
  chrome.contextMenus.create({
    id: "ripomdl-download-page",
    title: "Download this page with RipomDL",
    contexts: ["page"]
  });
});

chrome.contextMenus.onClicked.addListener(async (info) => {
  let url = info.linkUrl || info.srcUrl || info.pageUrl;
  if (!url) return;
  const result = await sendToRipomDL(url);
  // Best-effort feedback: there is no toast API here, so a failed
  // send is logged; the popup shows the status on next open.
  if (!result.ok) console.warn("RipomDL:", result.error);
});

// -- Optional: intercept all Chrome downloads ---------------------------
// Default OFF. When on (set in the popup, stored in chrome.storage),
// cancel Chrome's own download and hand the URL to RipomDL instead.
chrome.downloads.onCreated.addListener(async (item) => {
  const { interceptAll } = await chrome.storage.sync.get({ interceptAll: false });
  if (!interceptAll) return;
  if (!item.url || item.url.startsWith("blob:") || item.url.startsWith("data:")) return;
  try {
    await chrome.downloads.cancel(item.id);
  } catch (e) {
    // Already finished / cannot cancel — leave it alone.
    return;
  }
  const result = await sendToRipomDL(item.url);
  if (!result.ok) console.warn("RipomDL:", result.error);
});

// -- Messages from the popup ---------------------------------------------
chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg && msg.type === "send-url") {
    sendToRipomDL(msg.url).then(sendResponse);
    return true; // async reply
  }
  if (msg && msg.type === "ping") {
    pingApp().then((running) => sendResponse({ running }));
    return true;
  }
  return false;
});
