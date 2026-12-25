const APP = "http://127.0.0.1:17654";
const $ = (id) => document.getElementById(id);

(async () => {
  const { capture = true, hidden = [] } = await chrome.storage.local.get(["capture", "hidden"]);
  $("capture").checked = capture;
  $("capture").onchange = () => chrome.storage.local.set({ capture: $("capture").checked });
  $("open").onclick = () => chrome.tabs.create({ url: APP });

  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (tab?.url?.startsWith("http")) {
    const site = new URL(tab.url).hostname;
    $("site").checked = !hidden.includes(site);
    $("site").onchange = () => chrome.storage.local.set({
      hidden: $("site").checked ? hidden.filter((h) => h !== site) : [...new Set([...hidden, site])],
    });
  } else {
    $("siteRow").hidden = true;
    $("siteRow").style.display = "none";
  }

  try {
    await (await fetch(`${APP}/api/ping`)).json();
    $("status").textContent = "The app is running.";
  } catch {
    $("status").textContent = "The app is not running. Open GrabDeck on your computer.";
  }
})();
