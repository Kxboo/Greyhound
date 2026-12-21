// Cold War Map Kit: "Prepare Cold War maps for offline use", one small card under Greyhound's plugin list (Map export > Plugins).
// (2026-12-21) moved here from Greyhound's ui\app.js; plugin.json "cards": [{ "where": "plugins", "card": "ui/offline_card.js" }].
// The folders are found by the offline command itself and asked for in a folder window only when they are not found.
export function mount(root, api) {
  const card = root;
  card.className = "card tool";
  card.innerHTML = '<div class="tool-head"><div class="ic"><svg><use href="#i-folder"/></svg></div><div class="tx"><div class="t">Prepare Cold War maps for offline use</div><div class="h">Recommended before your first export of a map. Reads the map files from your own Cold War install, once per PC (again after a Cold War update). Exports can then fill in models the game did not give.</div></div></div><div class="foot"></div>';
  const foot = card.querySelector(".foot");
  const start = async which => {
    await api.app.setSettings({ cwofflinemaps: which });
    const r = await api.run("offline");
    api.toast(r && r.ok ? "A window opened: it shows the progress" : "Could not start: " + ((r && r.message) || "unknown error"), r && r.ok ? "ok" : "err");
  };
  const button = (label, cls, title, fn) => { const b = document.createElement("button"); b.className = cls; b.textContent = label; b.title = title; b.addEventListener("click", fn); foot.appendChild(b); return b; };
  button("Prepare this map", "btn primary", "The map loaded in Cold War right now. Quick.", () => start("loaded"));
  const all = button("All maps · about 15 GB", "btn", "Every map, once: long the first time, about 15 GB of disk space.", async () => {
    const answer = await api.dialog("Prepare all maps: about 15 GB", "This reads every Cold War map out of your install and keeps the result on disk: about 15 GB, next to your Greyhound exports, and it takes a long time the first time. Maps that are already prepared are skipped and need no more space.",
      [{ id: "cancel", label: "Cancel" }, { id: "go", label: "Prepare all maps (15 GB)", primary: true }]);
    if (answer === "go") start("all");
  });
  all.style.background = "var(--err)"; all.style.borderColor = "var(--err)"; all.style.color = "#fff";
}
