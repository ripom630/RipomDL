// RipomDL extension popup.
//
// Shows the current tab URL, sends it to the app, and shows whether
// the app is running. Also holds the "Intercept all downloads"
// switch (stored in chrome.storage, read by background.js).

const urlInput = document.getElementById("url");
const sendBtn = document.getElementById("send");
const statusEl = document.getElementById("status");
const interceptBox = document.getElementById("intercept");

function setStatus(text, ok) {
  statusEl.textContent = text;
  statusEl.className = ok === true ? "ok" : ok === false ? "bad" : "";
}

// Fill the box with the current tab's URL.
chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
  if (tabs && tabs[0] && tabs[0].url) urlInput.value = tabs[0].url;
});

// App status: is RipomDL running?
chrome.runtime.sendMessage({ type: "ping" }, (res) => {
  if (res && res.running) {
    setStatus("RipomDL is running.", true);
  } else {
    setStatus("RipomDL is not running — open the app first.", false);
  }
});

// Send button.
sendBtn.addEventListener("click", () => {
  const url = urlInput.value.trim();
  if (!url) {
    setStatus("Paste a link first.", false);
    return;
  }
  setStatus("Sending…");
  chrome.runtime.sendMessage({ type: "send-url", url }, (res) => {
    if (res && res.ok) {
      setStatus("Sent to RipomDL.", true);
    } else {
      setStatus((res && res.error) || "RipomDL is not running — open the app first.", false);
    }
  });
});

// "Intercept all downloads" switch.
chrome.storage.sync.get({ interceptAll: false }, (data) => {
  interceptBox.checked = !!data.interceptAll;
});
interceptBox.addEventListener("change", () => {
  chrome.storage.sync.set({ interceptAll: interceptBox.checked });
});
