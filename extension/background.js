const APP = "http://127.0.0.1:17654";

async function app(path, body) {
  let response;
  try {
    response = await fetch(APP + path, body && { method: "POST", body: JSON.stringify(body) });
  } catch {
    throw new Error("GrabDeck is not running. Start the app, then try again.");
  }
  const result = await response.json();
  if (!response.ok) throw new Error(result.error);
  return result;
}

async function send(url, options = {}) {
  let cookies = "";
  if (options.kind !== "video") {
    // Lets the app fetch files from sites you are logged in to.
    const list = await chrome.cookies.getAll({ url });
    cookies = list.map((c) => `${c.name}=${c.value}`).join("; ");
  }
  return app("/api/add", { ...options, url, cookies });
}

// ---- streams a page plays (kept per tab until it moves to another page) ----
let writes = Promise.resolve();
const isMedia = (url) => /\.(m3u8|mpd|mp4|webm|m4a|mp3)$/i.test(new URL(url).pathname);

function remember(tabId, url) {
  writes = writes.then(async () => {
    const key = `tab${tabId}`;
    const list = (await chrome.storage.session.get(key))[key] || [];
    if (!list.includes(url) && list.length < 50) {
      await chrome.storage.session.set({ [key]: [...list, url] });
    }
  }).catch(console.warn);
}

chrome.webRequest.onBeforeRequest.addListener((request) => {
  if (request.tabId < 0) return;
  if (request.type === "main_frame") {
    writes = writes.then(() => chrome.storage.session.remove(`tab${request.tabId}`)).catch(console.warn);
  } else if (isMedia(request.url)) {
    remember(request.tabId, request.url);
  }
}, { urls: ["http://*/*", "https://*/*"] });
chrome.tabs.onRemoved.addListener((tabId) => chrome.storage.session.remove(`tab${tabId}`));

// ---- messages from the grab handle ----
chrome.runtime.onMessage.addListener((message, sender, reply) => {
  (async () => {
    if (message.type === "streams") {
      const key = `tab${sender.tab.id}`;
      return (await chrome.storage.session.get(key))[key] || [];
    }
    if (message.type === "add") return send(message.url, message.options);
  })().then((result) => reply({ result }), (error) => reply({ error: error.message }));
  return true;
});

// ---- right-click menu ----
chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({ id: "link", title: "Download with GrabDeck", contexts: ["link", "image", "video", "audio"] });
});
chrome.contextMenus.onClicked.addListener(async (info) => {
  const url = info.linkUrl || info.srcUrl;
  try {
    await send(url, { referer: info.pageUrl });
    badge("OK", "#0f766e");
  } catch (error) {
    console.warn(error.message);
    badge("!", "#b91c1c");
  }
});

function badge(text, color) {
  chrome.action.setBadgeBackgroundColor({ color });
  chrome.action.setBadgeText({ text });
  setTimeout(() => chrome.action.setBadgeText({ text: "" }), 4000);
}

// ---- take over normal browser downloads ----
chrome.downloads.onCreated.addListener(async (download) => {
  const url = download.finalUrl || download.url;
  const { capture = true } = await chrome.storage.local.get("capture");
  if (!capture || !/^https?:/.test(url) || download.state !== "in_progress" || download.byExtensionId) return;
  if (url.startsWith(APP)) return;
  try {
    // The browser keeps its copy unless the app proves it can fetch the same file.
    await chrome.downloads.pause(download.id);
    await send(url, { kind: "file", referer: download.referrer, check: true });
  } catch (error) {
    console.warn("Left to the browser:", error.message);
    chrome.downloads.resume(download.id).catch(() => {});
    return;
  }
  await chrome.downloads.cancel(download.id).catch(() => {});
  chrome.downloads.erase({ id: download.id });
  badge("OK", "#0f766e");
});
