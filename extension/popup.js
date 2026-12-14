const $ = (id) => document.getElementById(id);

chrome.storage.sync.get({ server: "http://localhost:8000" }, ({ server }) => {
  $("server").value = server;
  $("open").onclick = (e) => {
    e.preventDefault();
    chrome.tabs.create({ url: $("server").value });
  };
});

$("server").addEventListener("change", () => {
  chrome.storage.sync.set({ server: $("server").value.trim() }, ping);
});

function ping() {
  chrome.runtime.sendMessage({ type: "ping" }, (res) => {
    const ok = res && res.ok;
    $("status").textContent = ok ? "Dashboard running" : "Dashboard not running: uv run leadgen serve";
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
