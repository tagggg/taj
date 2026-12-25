(() => {
  if (!document.body || window.top !== window || location.origin === "http://127.0.0.1:17654") return;

  const GROUPS = {
    Video: "mp4 mkv webm avi mov wmv flv m4v mpg mpeg ts 3gp m3u8 mpd",
    Music: "mp3 m4a wav flac aac ogg opus wma",
    Documents: "pdf doc docx xls xlsx ppt pptx txt csv rtf odt ods odp epub dwg dxf",
    Programs: "exe msi apk dmg pkg deb rpm appimage iso img bat jar",
    Archives: "zip rar 7z tar gz bz2 xz tgz zst cab",
    Images: "jpg jpeg png gif webp svg bmp tif tiff heic psd",
  };
  const groupOf = {};
  for (const [group, list] of Object.entries(GROUPS)) for (const e of list.split(" ")) groupOf[e] = group;

  const el = (tag, props = {}, ...children) => {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children);
    return node;
  };
  const ask = async (message) => {
    let answer;
    try {
      answer = await chrome.runtime.sendMessage(message);
    } catch {
      throw new Error("The extension was updated. Reload this page.");
    }
    if (answer.error) throw new Error(answer.error);
    return answer.result;
  };
  const fileName = (url) => {
    const last = url.pathname.split("/").pop();
    try { return decodeURIComponent(last); } catch { return last; }
  };

  async function collect() {
    const found = new Map();
    const add = (raw, text = "", forced = false) => {
      let url;
      try { url = new URL(raw, document.baseURI); } catch { return; }
      if (!/^https?:$/.test(url.protocol)) return;
      url.hash = "";
      const name = fileName(url);
      const extension = name.includes(".") ? name.split(".").pop().toLowerCase() : "";
      const group = groupOf[extension];
      if ((group || forced) && !found.has(url.href)) {
        found.set(url.href, { url: url.href, name: name || url.href, text: text.trim().slice(0, 120), group: group || "Other" });
      }
    };
    for (const a of document.querySelectorAll("a[href]")) add(a.href, a.textContent, a.hasAttribute("download"));
    for (const m of document.querySelectorAll("video, audio")) if (m.currentSrc) add(m.currentSrc, "Playing on this page", true);
    for (const s of document.querySelectorAll("video source, audio source, embed")) if (s.src) add(s.src);
    for (const i of document.images) if (i.naturalWidth >= 100) add(i.currentSrc || i.src, i.alt);
    for (const s of await ask({ type: "streams" })) add(s, "Played by this page", true);
    return [...found.values()];
  }

  const host = el("div");
  host.style.cssText = "all:initial;position:fixed;z-index:2147483647;top:0;right:0";
  const root = host.attachShadow({ mode: "closed" });
  root.append(el("style", { textContent: `
    :host{color-scheme:light dark;--bg:#fff;--fg:#16211f;--dim:#5d6b68;--line:#d9e0de;--go:#0f766e;--on:#fff}
    @media(prefers-color-scheme:dark){:host{--bg:#17201e;--fg:#e8efed;--dim:#9aaba7;--line:#33423e;--go:#2dd4bf;--on:#062a26}}
    *{box-sizing:border-box;font:13px/1.4 system-ui,sans-serif}
    [hidden]{display:none!important}
    button,select{cursor:pointer;border:1px solid var(--line);border-radius:6px;background:var(--bg);color:var(--fg);padding:6px 10px}
    button.go{background:var(--go);border-color:var(--go);color:var(--on);font-weight:600}
    button:disabled{opacity:.5;cursor:default}
    :focus-visible{outline:2px solid var(--go);outline-offset:2px}
    #handle{position:fixed;right:0;width:30px;height:56px;padding:0;display:grid;place-items:center;border-radius:10px 0 0 10px;border:0;
      background:var(--go);color:var(--on);touch-action:none;cursor:grab;box-shadow:0 2px 8px #0004;opacity:.75}
    #handle:hover,#handle:focus-visible{opacity:1}
    #panel{position:fixed;right:40px;top:12px;width:min(400px,calc(100vw - 52px));max-height:calc(100vh - 24px);display:flex;flex-direction:column;
      background:var(--bg);color:var(--fg);border:1px solid var(--line);border-radius:10px;box-shadow:0 8px 32px #0005}
    section{padding:12px;border-bottom:1px solid var(--line)}
    .row{display:flex;gap:8px;align-items:center}.row>.grow{flex:1;min-width:0}
    b{font-weight:600}
    input[type=search]{border:1px solid var(--line);border-radius:6px;padding:6px 8px;background:var(--bg);color:var(--fg)}
    #list{overflow:auto;min-height:60px;flex:1}
    label.item{display:flex;gap:8px;padding:7px 12px;border-bottom:1px solid var(--line);cursor:pointer}
    label.item div{min-width:0}.name,.text{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
    .text,#empty{color:var(--dim)}#empty{padding:16px 12px}
    #note{padding:8px 12px;border-top:1px solid var(--line)}` }));

  const handle = el("button", { id: "handle", title: "Grab files from this page (drag to move)" });
  handle.setAttribute("aria-label", "Grab files from this page");
  handle.innerHTML = '<svg width="16" height="18" viewBox="0 0 16 18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 1v10M4 7l4 4 4-4M1 16h14"/></svg>';
  const quality = el("select", { ariaLabel: "Video quality" });
  for (const [value, label] of [["best", "Best"], ["1080", "1080p"], ["720", "720p"], ["480", "480p"], ["audio", "Sound only"]]) {
    quality.append(el("option", { value, textContent: label }));
  }
  const videoButton = el("button", { className: "go", textContent: "Download video" });
  const search = el("input", { type: "search", placeholder: "Filter, e.g. pdf", className: "grow" });
  const group = el("select", { ariaLabel: "File type" });
  const list = el("div", { id: "list" });
  const all = el("button", { textContent: "Select all" });
  const get = el("button", { className: "go grow" });
  const note = el("div", { id: "note", hidden: true });
  note.setAttribute("role", "status");
  const close = el("button", { textContent: "Close" });
  const panel = el("div", { id: "panel", hidden: true },
    el("section", { className: "row" }, el("b", { className: "grow", textContent: "Video on this page" }), quality, videoButton),
    el("section", { className: "row" }, search, group),
    list,
    el("section", { className: "row" }, all, get, close),
    note);
  root.append(handle, panel);

  let links = [];
  const chosen = new Set();
  const say = (text) => { note.textContent = text; note.hidden = !text; };
  const shown = () => links.filter((l) => (!group.value || l.group === group.value)
    && `${l.name} ${l.text} ${l.url}`.toLowerCase().includes(search.value.toLowerCase()));

  function count() {
    get.textContent = chosen.size ? `Download ${chosen.size} selected` : "Download selected";
    get.disabled = !chosen.size;
    const visible = shown();
    all.disabled = !visible.length;
    all.textContent = visible.length && visible.every((l) => chosen.has(l.url)) ? "Select none" : "Select all";
  }
  function draw() {
    list.replaceChildren(...shown().map((link) => {
      const box = el("input", { type: "checkbox", checked: chosen.has(link.url) });
      box.onchange = () => { box.checked ? chosen.add(link.url) : chosen.delete(link.url); count(); };
      return el("label", { className: "item", title: link.url }, box,
        el("div", {}, el("div", { className: "name", textContent: link.name }), el("div", { className: "text", textContent: link.text || link.group })));
    }));
    if (!list.children.length) list.append(el("div", { id: "empty", textContent: links.length ? "Nothing matches the filter." : "No direct file links on this page." }));
    count();
  }
  async function open() {
    panel.hidden = false;
    say("");
    chosen.clear();
    try { links = await collect(); } catch (error) { links = []; say(error.message); }
    const groups = [...new Set(links.map((l) => l.group))].sort();
    group.replaceChildren(el("option", { value: "", textContent: `All (${links.length})` }),
      ...groups.map((g) => el("option", { value: g, textContent: `${g} (${links.filter((l) => l.group === g).length})` })));
    draw();
  }

  search.oninput = group.onchange = draw;
  close.onclick = () => { panel.hidden = true; handle.focus(); };
  all.onclick = () => {
    const visible = shown();
    const clear = visible.every((l) => chosen.has(l.url));
    for (const l of visible) clear ? chosen.delete(l.url) : chosen.add(l.url);
    draw();
  };
  videoButton.onclick = async () => {
    videoButton.disabled = true;
    try {
      await ask({ type: "add", url: location.href, options: { kind: "video", quality: quality.value } });
      say("Sent to GrabDeck.");
    } catch (error) { say(error.message); }
    videoButton.disabled = false;
  };
  get.onclick = async () => {
    get.disabled = true;
    let sent = 0;
    try {
      for (const url of [...chosen]) {
        await ask({ type: "add", url, options: { referer: location.href } });
        chosen.delete(url);
        sent++;
      }
      say(`${sent} sent to GrabDeck.`);
    } catch (error) { say(`${sent} sent. ${error.message}`); }
    draw();
  };
  root.addEventListener("keydown", (event) => {
    event.stopPropagation(); // keep the page's own shortcuts out of our filter box
    if (event.key === "Escape") close.onclick();
  });

  // ---- drag up and down ----
  let position = 0.5, drag = null;
  const place = () => { handle.style.top = `${Math.round(position * (innerHeight - 56))}px`; };
  handle.onpointerdown = (event) => { drag = { y: event.clientY, from: position, moved: false }; handle.setPointerCapture(event.pointerId); };
  handle.onpointermove = (event) => {
    if (!drag) return;
    const distance = event.clientY - drag.y;
    if (Math.abs(distance) > 4) drag.moved = true;
    if (drag.moved) { position = Math.min(1, Math.max(0, drag.from + distance / (innerHeight - 56))); place(); }
  };
  let ignoreClick = false;
  handle.onpointerup = () => {
    ignoreClick = Boolean(drag?.moved);
    if (ignoreClick) chrome.storage.local.set({ position });
    drag = null;
  };
  handle.onpointercancel = () => { drag = null; };
  handle.onclick = () => {
    if (ignoreClick) { ignoreClick = false; return; }
    panel.hidden ? open() : (panel.hidden = true);
  };
  addEventListener("resize", place);

  // ---- hide on sites the user switched off ----
  const apply = ({ position: saved, hidden = [] }) => {
    if (typeof saved === "number") position = saved;
    host.style.display = hidden.includes(location.hostname) ? "none" : "";
    place();
  };
  chrome.storage.local.get(["position", "hidden"]).then(apply);
  chrome.storage.onChanged.addListener((_, area) => {
    if (area === "local") chrome.storage.local.get(["position", "hidden"]).then(apply);
  });
  const fullscreen = () => { host.style.visibility = document.fullscreenElement ? "hidden" : ""; };
  document.addEventListener("fullscreenchange", fullscreen);
  document.documentElement.append(host);
})();
