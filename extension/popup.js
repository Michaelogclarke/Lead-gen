const $ = (id) => document.getElementById(id);

chrome.storage.sync.get({ server: "http://localhost:8000", key: "" }, ({ server, key }) => {
  $("server").value = server;
  $("key").value = key;
  $("open").onclick = (e) => {
    e.preventDefault();
    chrome.tabs.create({ url: $("server").value });
  };
});

function saveSettings() {
  chrome.storage.sync.set({ server: $("server").value.trim(), key: $("key").value.trim() }, ping);
}
$("server").addEventListener("change", saveSettings);
$("key").addEventListener("change", saveSettings);

function ping() {
  $("status").textContent = "Checking dashboard…";
  $("status").className = "";
  chrome.runtime.sendMessage({ type: "ping" }, (res) => {
    let text, ok;
    if (!res || !res.ok) {
      text = "Can't reach the dashboard. Is it running, and is the address right?";
      ok = false;
    } else if (res.key_ok === false) {
      text = "Dashboard found, but the capture key is wrong";
      ok = false;
    } else {
      text = "Dashboard connected";
      ok = true;
    }
    $("status").textContent = text;
    $("status").className = ok ? "ok" : "bad";
  });
}
ping();

$("save").onclick = async () => {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  const data = {
    author: $("name").value.trim(),
    post_text: $("notes").value.trim(),
    group: tab ? tab.title : null,
    profile_url: tab && /facebook\.com/.test(tab.url) ? tab.url : null,
  };
  if (!data.author && !data.post_text) return;
  chrome.runtime.sendMessage({ type: "capture", data }, (res) => {
    $("msg").textContent = res && res.ok ? "Saved" : (res && res.error) || "Failed";
    $("msg").className = res && res.ok ? "ok" : "bad";
    if (res && res.ok) { $("name").value = ""; $("notes").value = ""; }
  });
};
