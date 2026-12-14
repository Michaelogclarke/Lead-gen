// Adds a small "+ Lead" button to Facebook posts. Reads only what is already on screen,
// and only when you click. No auto-scrolling, no background crawling, no messaging.

(() => {
  const MARK = "data-lg-done";

  function toast(text) {
    const el = document.createElement("div");
    el.className = "lg-toast";
    el.textContent = text;
    document.body.appendChild(el);
    setTimeout(() => el.remove(), 2600);
  }

  function cleanUrl(href) {
    if (!href) return null;
    try {
      const u = new URL(href, location.origin);
      const keep = ["story_fbid", "id", "multi_permalinks"];
      const params = new URLSearchParams();
      keep.forEach((k) => u.searchParams.has(k) && params.set(k, u.searchParams.get(k)));
      return u.origin + u.pathname + (params.toString() ? "?" + params : "");
    } catch {
      return href;
    }
  }

  function groupName() {
    const h1 = document.querySelector('[role="main"] h1') || document.querySelector("h1");
    return (h1 && h1.innerText.trim()) || document.title.replace(/^\(\d+\+?\)\s*/, "").replace(/\s*\|\s*Facebook$/, "");
  }

  function extract(post) {
    const authorLink =
      post.querySelector("h2 a, h3 a, h4 a") ||
      post.querySelector("strong a, a strong")?.closest("a") ||
      post.querySelector('a[role="link"][href*="/user/"], a[role="link"][href*="profile.php"]');
    const author = authorLink ? authorLink.innerText.trim().split("\n")[0] : "";

    const seen = new Set();
    const parts = [];
    post.querySelectorAll('div[dir="auto"], span[dir="auto"]').forEach((n) => {
      if (n.querySelector('div[dir="auto"]')) return; // innermost only
      const t = n.innerText.trim();
      if (t.length > 2 && !seen.has(t) && t !== author) {
        seen.add(t);
        parts.push(t);
      }
    });
    let text = parts.join("\n");
    if (text.length < 20) text = post.innerText;

    const postLink = post.querySelector(
      'a[href*="/posts/"], a[href*="/permalink/"], a[href*="story_fbid"], a[href*="/groups/"][href*="/posts/"]'
    );
    return {
      author,
      post_text: text.slice(0, 4000),
      group: groupName(),
      profile_url: cleanUrl(authorLink?.href),
      post_url: cleanUrl(postLink?.href),
    };
  }

  function addButton(post) {
    if (post.hasAttribute(MARK)) return;
    post.setAttribute(MARK, "1");
    const btn = document.createElement("button");
    btn.className = "lg-btn";
    btn.type = "button";
    btn.textContent = "+ Lead";
    btn.title = "Save to Lead-gen";
    btn.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      btn.disabled = true;
      btn.textContent = "Saving…";
      chrome.runtime.sendMessage({ type: "capture", data: extract(post) }, (res) => {
        if (res && res.ok) {
          btn.textContent = "✓ Saved";
          btn.classList.add("lg-saved");
        } else {
          btn.textContent = "+ Lead";
          btn.disabled = false;
          toast((res && res.error) || "Couldn't save");
        }
      });
    });
    if (getComputedStyle(post).position === "static") post.style.position = "relative";
    post.appendChild(btn);
  }

  function scan() {
    // Feed posts, and comments (people often ask for recommendations in comments).
    document.querySelectorAll('[role="feed"] > div, [role="article"]').forEach((el) => {
      if (el.innerText && el.innerText.length > 40 && el.offsetHeight > 60) addButton(el);
    });
  }

  let timer;
  new MutationObserver(() => {
    clearTimeout(timer);
    timer = setTimeout(scan, 600);
  }).observe(document.body, { childList: true, subtree: true });
  scan();

  chrome.runtime.onMessage.addListener((msg) => {
    if (msg.type === "toast") toast(msg.text);
  });
})();
