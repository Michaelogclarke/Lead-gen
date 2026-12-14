// Sends captures to the local dashboard. Only runs when you click something.

const DEFAULT_SERVER = "http://localhost:8000";

async function config() {
  const { server, key } = await chrome.storage.sync.get({ server: DEFAULT_SERVER, key: "" });
  return { server: server.replace(/\/$/, ""), headers: key ? { "X-Capture-Key": key } : {} };
}

async function send(data) {
  const { server, headers } = await config();
  try {
    const resp = await fetch(`${server}/api/capture`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...headers },
      body: JSON.stringify(data),
    });
    const json = await resp.json();
    return json.ok ? { ok: true } : { ok: false, error: json.error || `HTTP ${resp.status}` };
  } catch (e) {
    return { ok: false, error: `Can't reach the dashboard at ${server}` };
  }
}

async function ping() {
  const { server, headers } = await config();
  try {
    // A sleeping Render free instance can take up to a minute to answer.
    const resp = await fetch(`${server}/api/ping`, { headers });
    const json = await resp.json();
    return { ok: resp.ok, key_ok: json.key_ok };
  } catch (e) {
    return { ok: false };
  }
}

chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  if (msg.type === "capture") {
    send(msg.data).then(reply);
    return true; // async reply
  }
  if (msg.type === "ping") {
    ping().then(reply);
    return true;
  }
});

function cleanTitle(title) {
  return (title || "").replace(/^\(\d+\+?\)\s*/, "").replace(/\s*\|\s*Facebook\s*$/, "").trim();
}

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({ id: "lg-selection", title: "Save selected text as a lead", contexts: ["selection"] });
  chrome.contextMenus.create({ id: "lg-page", title: "Save this page as a lead", contexts: ["page"] });
  chrome.contextMenus.create({ id: "lg-link", title: "Save linked profile as a lead", contexts: ["link"] });
});

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  let data;
  if (info.menuItemId === "lg-selection") {
    data = { author: "", post_text: info.selectionText, group: cleanTitle(tab.title), post_url: info.pageUrl };
  } else if (info.menuItemId === "lg-link") {
    data = { author: info.selectionText || "", post_text: "", group: cleanTitle(tab.title), profile_url: info.linkUrl };
    if (!data.author) data.post_text = `Profile link: ${info.linkUrl}`;
  } else {
    data = { author: cleanTitle(tab.title), post_text: "", group: null, profile_url: info.pageUrl };
  }
  const res = await send(data);
  if (tab && tab.id) {
    chrome.tabs.sendMessage(tab.id, { type: "toast", text: res.ok ? "Lead saved" : res.error }).catch(() => {});
  }
});
