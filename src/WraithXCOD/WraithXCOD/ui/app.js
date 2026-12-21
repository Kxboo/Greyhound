// Greyhound v2 front end. Talks to the C++ core through a small JSON bridge:
//   page -> host:  {id, cmd, args}            host -> page: {type:"reply", id, ok, result|error}
//   host -> page:  {type:"event", name, data} (state, row, job, ask, notice, toast)
// Outside WebView2 (plain browser preview) mock.js stands in for the host.
"use strict";

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const fmt = n => Number(n || 0).toLocaleString("en-US");
const PREVIEW_WINDOW = new URLSearchParams(location.search).get("previewWindow") === "1";
document.body.classList.toggle("preview-window", PREVIEW_WINDOW);

// ---------------------------------------------------------------- bridge

const Bridge = (() => {
  const wv = window.chrome && window.chrome.webview;
  const host = wv || window.GreyhoundMock;
  const pending = new Map();
  const handlers = {};
  let seq = 0;

  host.addEventListener("message", e => {
    const m = e.data;
    if (!m) return;
    if (m.type === "reply") {
      const p = pending.get(m.id);
      if (!p) return;
      pending.delete(m.id);
      m.ok ? p.resolve(m.result) : p.reject(new Error(m.error || "Failed"));
    } else if (m.type === "event") {
      (handlers[m.name] || []).forEach(fn => fn(m.data || {}));
    }
  });

  return {
    native: !!wv,
    webview: wv,
    call(cmd, args = {}) {
      const id = ++seq;
      return new Promise((resolve, reject) => {
        pending.set(id, { resolve, reject });
        host.postMessage({ id, cmd, args });
      });
    },
    // Only WebView2 can hand the host real file paths for dropped files.
    dropFiles(files) {
      if (wv && wv.postMessageWithAdditionalObjects) wv.postMessageWithAdditionalObjects({ id: ++seq, cmd: "game.dropFile", args: {} }, files);
      else if (host.dropFiles) host.dropFiles(files);
    },
    on(name, fn) { (handlers[name] ||= []).push(fn); },
  };
})();

async function run(cmd, args) {
  try { return await Bridge.call(cmd, args); }
  catch (e) { toast(e.message, "err"); throw e; }
}

// ---------------------------------------------------------------- constants

const TYPES = {
  model: { label: "Models", one: "Model", c: "var(--t-model)" },
  anim: { label: "Anims", one: "Anim", c: "var(--t-anim)" },
  image: { label: "Images", one: "Image", c: "var(--t-image)" },
  sound: { label: "Sounds", one: "Sound", c: "var(--t-sound)" },
  material: { label: "Materials", one: "Material", c: "var(--t-material)" },
  decal: { label: "Decals", one: "Decal", c: "var(--t-material)" },
  rawfile: { label: "Raw files", one: "Raw file", c: "var(--t-raw)" },
  effect: { label: "Effects", one: "Effect", c: "var(--t-effect)" },
  terrain: { label: "Terrain", one: "TerrainGfx", c: "var(--t-terrain)" },
};
const STATUS = {
  loaded: "Loaded", exported: "Exported", processing: "Exporting", placeholder: "Placeholder",
  error: "Error", notloaded: "Not loaded", unknown: "Unknown",
};
const GAMES_CW = ["black_ops_cw"], GAMES_BO4 = ["black_ops_4"];

// ---------------------------------------------------------------- app state

const S = {
  loaded: false, loading: false, game: null, total: 0, typeCounts: {},
  exportRoot: "", busy: false,
  type: "all", text: "", sort: { key: null, dir: 1 },
  view: 0, gen: 0, hostGeneration: 0, cache: new Map(), inflight: new Set(),
  sel: new Set(), selAll: false, anchor: -1, cursor: -1,
  settings: {},
};
let settingsLoaded;
const settingsReady = new Promise(resolve => { settingsLoaded = resolve; });          // (2026-12-21) plugin cards wait for app.init
const PAGE = 200;
let ROW_H = 34;

// ---------------------------------------------------------------- navigation

function showPage(name) {
  $$(".nav button").forEach(b => b.classList.toggle("active", b.dataset.page === name));
  $$(".page").forEach(p => p.classList.toggle("active", p.id === "page-" + name));
  if (name === "library") requestAnimationFrame(renderRows);
  if (name === "settings") requestAnimationFrame(() => $("#settingsScroll").dispatchEvent(new Event("scroll")));
  if (name === "server") openServerPage();
}

// The Server page: the Map Kit's own page inside Greyhound. Opening it starts the Map Kit server without a browser tab (a copy that is
// already running is used; an older copy from before an update is replaced by the command itself).
const SERVER_URL = "http://127.0.0.1:8770/";
// (2026-12-21) a plugin found by what it does: its plugin.json "provides" names the capability. A plugin from before "provides" (none
// listed) is still found by the command it has, for one release.
function pluginProviding(list, capability, command) {
  const usable = (list || []).filter(p => p && p.valid);
  return usable.find(p => (p.provides || []).includes(capability)) ||
    usable.find(p => !(p.provides || []).length && (p.commands || []).some(c => c.name === command)) || null;
}
// whether a plugin makes Black Ops 3 packages ("bo3.package"): the "For Black Ops 3" switch shows only then (unknown until the plugin list is
// read: shown, as before)
let bo3PackageMaker = true;
let serverStarting = false;
$("#serverHome")?.addEventListener("click", () => { const f = $("#serverFrame"); if (f) f.src = SERVER_URL + "?t=" + Date.now(); });
async function openServerPage() {
  const frame = $("#serverFrame"), state = $("#serverState"), note = $("#serverNote");
  if (!frame || serverStarting) return;
  serverStarting = true;
  try {
    let list = [];
    try { list = await Bridge.call("plugins.list"); } catch (e) { list = []; }
    const kit = pluginProviding(list, "greyhound.server", "serve-quiet");
    if (!kit) {
      state.textContent = "not available"; state.className = "tag muted";
      note.textContent = "No plugin that serves this page is in the plugins folder beside Greyhound (the Cold War Map Kit does), so there is no server to show.";
      return;
    }
    state.textContent = "starting…";
    const r = await run("plugins.run", { id: kit.id, command: "serve-quiet" });
    if (!r || !r.ok) {
      state.textContent = "NOT STARTED"; state.className = "tag"; state.style.color = "var(--err)";
      note.textContent = kit.name + " could not start its server: " + ((r && r.message) || "unknown error");
      return;
    }
    await new Promise(done => setTimeout(done, frame.dataset.loaded ? 300 : 2500));          // the first start needs a moment before it answers
    frame.src = SERVER_URL + "?t=" + Date.now();
    frame.dataset.loaded = "1";
    state.textContent = "running · 127.0.0.1:8770"; state.className = "tag"; state.style.color = "";
  } finally { serverStarting = false; }
}
$$(".nav button").forEach(b => b.addEventListener("click", () => showPage(b.dataset.page)));
$$("[data-click]").forEach(b => b.addEventListener("click", () => $("#" + b.dataset.click).click()));

// ---------------------------------------------------------------- state from host

Bridge.on("state", applyState);

function applyState(st) {
  if (st.generation !== undefined) S.hostGeneration = st.generation;
  Object.assign(S, {
    loaded: !!st.loaded, loading: !!st.loading, game: st.game || null,
    total: st.total || 0, typeCounts: st.typeCounts || {}, busy: !!st.busy,
  });
  if (st.exportRoot !== undefined) setExportRoot(st.exportRoot);

  const chip = $("#gameChip");
  chip.classList.toggle("live", S.loaded);
  chip.dataset.state = S.loaded ? "loaded" : S.loading ? "loading" : "idle";
  $("#gameName").textContent = S.game ? S.game.name : (S.loading ? "Loading…" : "No game loaded");
  $("#gameMeta").innerHTML = S.loaded
    ? `<span class="dot"></span>${fmt(S.total)} assets${S.game && S.game.file ? " · file" : S.game && S.game.offline ? " · from files" : ""}`
    : `<span class="dot"></span>${S.loading ? "Reading asset pools" : "Idle"}`;
  const gameStatus = `${$("#gameName").textContent} · ${$("#gameMeta").textContent}`;
  chip.setAttribute("aria-label", gameStatus);
  chip.title = gameStatus + (S.game?.path ? `\n${S.game.path}` : "") +
    (S.game?.offline ? `\nZones read: ${S.game.offline.zones.map(z => z.zone).join(", ")}` : "");
  if (Offline) Offline.sync();
  $("#gameIcon").innerHTML = S.game && S.game.icon
    ? `<img alt="" src="${S.game.icon}">`
    : `<svg width="18" height="18"><use href="#i-cube"/></svg>`;

  $("#libEmpty").classList.toggle("hidden", S.loaded || S.loading);
  $("#libLoading").classList.toggle("hidden", !S.loading);
  $("#libTable").classList.toggle("hidden", !S.loaded || S.loading);
  $("#libBar").classList.toggle("hidden", !S.loaded || S.loading);
  $("#filters").classList.toggle("hidden", !S.loaded || S.loading);
  $("#libraryWorkspace").classList.toggle("hidden", !S.loaded || S.loading);
  $("#layoutBar").classList.toggle("hidden", !S.loaded || S.loading);
  if (st.loadingText) $("#loadingText").textContent = st.loadingText;

  // The empty state carries its own Load / Open buttons; don't show them twice.
  $(".toolbar").classList.toggle("hidden", !S.loaded && !S.loading);
  $("#search").disabled = !S.loaded;
  $("#btnLoad").disabled = S.loading || S.busy;
  $("#btnOpenFile").disabled = S.loading || S.busy;
  $("#btnClear").disabled = !S.loaded || S.busy;
  $("#btnLoad").classList.toggle("primary", !S.loaded);
  $("#btnLoad").innerHTML = S.loaded
    ? `<svg><use href="#i-refresh"/></svg>Reload`
    : `<svg><use href="#i-play"/></svg>Load game`;

  if (st.reset) {
    // A fresh load or unload: the host's view is the whole list again.
    S.text = ""; $("#search").value = "";
    S.type = "all"; S.sort = { key: null, dir: 1 };
    $$(".thead .th .arrow").forEach(a => a.textContent = "");
    S.view = S.total;
    if (S.loaded && Preview.isGrid() && S.typeCounts.model) { S.type = "model"; query(); }
    else resetView();
  }
  renderFilters();
  updateGates();
  refreshSettingsUI();
  updateBar();
  Library.refresh();
}

// ---------------------------------------------------------------- library: filters, query

function renderFilters() {
  const f = $("#filters");
  const present = Object.keys(TYPES).filter(t => S.typeCounts[t]);
  if (!present.includes(S.type) && S.type !== "all") S.type = "all";
  f.innerHTML = [`<button class="filter ${S.type === "all" ? "on" : ""}" data-type="all">All <span class="n">${fmt(S.total)}</span></button>`]
    .concat(present.map(t => `<button class="filter ${S.type === t ? "on" : ""}" data-type="${t}" style="--c:${TYPES[t].c}"><span class="sw"></span>${TYPES[t].label} <span class="n">${fmt(S.typeCounts[t])}</span></button>`))
    .join("");
  $$(".filter", f).forEach(b => b.addEventListener("click", () => {
    S.type = b.dataset.type; renderFilters(); query();
  }));
}

let searchTimer = 0, querySerial = 0;
$("#search").addEventListener("input", e => {
  S.text = e.target.value;
  clearTimeout(searchTimer);
  searchTimer = setTimeout(query, 160);
});
$("#search").addEventListener("keydown", e => {
  if (e.key === "Enter") { clearTimeout(searchTimer); query(); }
  if (e.key === "Escape") { e.target.value = ""; S.text = ""; query(); }
  if (e.key === "ArrowDown") { e.preventDefault(); if (Preview.isGrid()) Library.focus(); else { $("#tbody").focus(); moveCursor(1, false); } }
});
$("#searchHelp").addEventListener("click", e => { e.stopPropagation(); $("#searchPop").classList.toggle("show"); });
document.addEventListener("click", e => { if (!e.target.closest(".popover")) $("#searchPop").classList.remove("show"); });

$$(".thead .th").forEach(th => th.addEventListener("click", () => {
  const k = th.dataset.sort;
  if (S.sort.key !== k) S.sort = { key: k, dir: 1 };
  else if (S.sort.dir === 1) S.sort.dir = -1;
  else S.sort = { key: null, dir: 1 };
  $$(".thead .th .arrow").forEach(a => a.textContent = "");
  if (S.sort.key) th.querySelector(".arrow").textContent = S.sort.dir === 1 ? "↑" : "↓";
  query();
}));

async function query() {
  if (!S.loaded || PREVIEW_WINDOW) return;
  const queryId = ++querySerial;
  Library.reset(true);
  Preview.cancelPending();
  const res = await run("assets.query", { text: S.text, type: S.type, sort: S.sort.key || "", desc: S.sort.dir < 0 });
  if (queryId !== querySerial || !S.loaded) return;
  S.view = res.count;
  if (res.generation !== undefined) S.hostGeneration = res.generation;
  resetView();
}

function resetView() {
  S.gen++;
  Preview.cancelPending();
  Library.reset();
  S.cache.clear(); S.inflight.clear();
  S.sel.clear(); S.selAll = false; S.anchor = -1; S.cursor = -1;
  if (!S.loaded) S.view = 0;
  $("#spacer").style.height = (S.view * ROW_H) + "px";
  $("#tbody").scrollTop = 0;
  renderRows();
  Library.refresh();
  updateBar();
}

// ---------------------------------------------------------------- library: virtual table

const tbody = $("#tbody");
let rowPool = [];
let rafQueued = false;
function scheduleRender() { if (!rafQueued) { rafQueued = true; requestAnimationFrame(() => { rafQueued = false; renderRows(); }); } }
tbody.addEventListener("scroll", scheduleRender);
new ResizeObserver(scheduleRender).observe(tbody);

function rowAt(i) {
  const page = S.cache.get(Math.floor(i / PAGE));
  return page ? page[i % PAGE] : null;
}

function fetchPage(p) {
  if (PREVIEW_WINDOW) return;
  if (S.cache.has(p) || S.inflight.has(p)) return;
  const gen = S.gen;
  S.inflight.add(p);
  Bridge.call("assets.rows", { start: p * PAGE, count: PAGE }).then(rows => {
    if (gen !== S.gen) return;
    S.inflight.delete(p);
    S.cache.set(p, rows);
    scheduleRender();
    Library.refresh();
    if (Math.floor(S.cursor / PAGE) === p) Preview.request();
  }).catch(error => { if (gen === S.gen) { S.inflight.delete(p); Library.rowsFailed(p, error); } });
}

function isSel(i) { return S.selAll || S.sel.has(i); }

function renderRows() {
  Library.refresh();
  if (!S.loaded || !tbody.clientHeight) return;
  const top = tbody.scrollTop, h = tbody.clientHeight;
  const first = Math.max(0, Math.floor(top / ROW_H) - 6);
  const last = Math.min(S.view - 1, Math.ceil((top + h) / ROW_H) + 6);
  for (let p = Math.floor(first / PAGE); p <= Math.floor(Math.max(first, last) / PAGE); p++) fetchPage(p);

  const need = Math.max(0, last - first + 1);
  while (rowPool.length < need) {
    const el = document.createElement("div");
    el.className = "trow";
    el.innerHTML = `<div class="name"></div><div><span class="tpill"><span class="sw"></span><span></span></span></div><div><span class="status"><span class="d"></span><span></span></span></div><div class="det"></div>`;
    tbody.appendChild(el);
    rowPool.push(el);
  }
  rowPool.forEach((el, k) => {
    const i = first + k;
    if (k >= need) { el.style.display = "none"; return; }
    el.style.display = "";
    el.style.top = (i * ROW_H) + "px";
    el.dataset.i = i;
    el.classList.toggle("alternate", i % 2 === 1);
    el.classList.toggle("sel", isSel(i));
    el.classList.toggle("focused", S.cursor === i);
    const r = rowAt(i);
    const [nameEl, typeEl, statusEl, detEl] = el.children;
    if (!r) {
      nameEl.textContent = "…"; nameEl.className = "name pending";
      typeEl.firstChild.style.visibility = "hidden";
      statusEl.firstChild.style.visibility = "hidden";
      detEl.textContent = "";
      return;
    }
    nameEl.className = "name"; nameEl.textContent = r.name; nameEl.title = r.name;
    const t = TYPES[r.type] || { one: r.type, c: "var(--text-faint)" };
    typeEl.firstChild.style.visibility = "";
    typeEl.firstChild.style.setProperty("--c", t.c);
    typeEl.firstChild.lastChild.textContent = t.one;
    statusEl.firstChild.style.visibility = "";
    statusEl.firstChild.className = "status " + r.status;
    statusEl.firstChild.lastChild.textContent = STATUS[r.status] || r.status;
    detEl.textContent = r.details || "";
  });
  updatePreviewButton();
}

Bridge.on("row", d => {
  const r = rowAt(d.i);
  if (r && d.status) { r.status = d.status; scheduleRender(); }
});
Bridge.on("rows-dirty", () => { S.cache.clear(); scheduleRender(); });

// selection
tbody.addEventListener("mousedown", e => {
  const el = e.target.closest(".trow");
  if (!el) return;
  tbody.focus();
  select(+el.dataset.i, e.ctrlKey || e.metaKey, e.shiftKey, e.button === 2);
});
tbody.addEventListener("dblclick", e => {
  const el = e.target.closest(".trow");
  if (el) exportIndices([+el.dataset.i]);
});
tbody.addEventListener("contextmenu", e => {
  e.preventDefault();
  if (!e.target.closest(".trow")) return;
  const m = $("#rowMenu");
  m.classList.add("show");
  m.style.left = Math.min(e.clientX, innerWidth - m.offsetWidth - 8) + "px";
  m.style.top = Math.min(e.clientY, innerHeight - m.offsetHeight - 8) + "px";
});
document.addEventListener("mousedown", e => { if (!e.target.closest("#rowMenu")) $("#rowMenu").classList.remove("show"); });
$$("#rowMenu button").forEach(b => b.addEventListener("click", () => {
  $("#rowMenu").classList.remove("show");
  ({ preview: () => Preview.request(true), export: exportSelected, copy: () => copyNames("\n"), copycsv: () => copyNames(","), selectall: selectAll })[b.dataset.m]();
}));

function select(i, ctrl, shift, keepIfSelected) {
  if (S.cursor !== i && !Preview.isGrid()) Preview.cancelPending();
  if (keepIfSelected && isSel(i)) { S.cursor = i; renderRows(); updateBar(); Preview.request(); return; }
  if (S.selAll) { S.selAll = false; if (ctrl) for (let k = 0; k < S.view; k++) S.sel.add(k); }
  if (shift && S.anchor >= 0) {
    if (!ctrl) S.sel.clear();
    const [a, b] = S.anchor < i ? [S.anchor, i] : [i, S.anchor];
    for (let k = a; k <= b; k++) S.sel.add(k);
  } else if (ctrl) {
    S.sel.has(i) ? S.sel.delete(i) : S.sel.add(i);
    S.anchor = i;
  } else {
    S.sel.clear(); S.sel.add(i); S.anchor = i;
  }
  S.cursor = i;
  renderRows(); updateBar();
  Preview.request();
}
function selectAll() { if (!S.view) return; S.selAll = true; S.sel.clear(); if (S.cursor < 0) S.cursor = 0; renderRows(); updateBar(); }
function selectedCount() { return S.selAll ? S.view : S.sel.size; }

function moveCursor(d, shift) {
  if (!S.view) return;
  const i = Math.max(0, Math.min(S.view - 1, (S.cursor < 0 ? -1 : S.cursor) + d));
  select(i, false, shift, false);
  const top = i * ROW_H;
  if (top < tbody.scrollTop) tbody.scrollTop = top;
  else if (top + ROW_H > tbody.scrollTop + tbody.clientHeight) tbody.scrollTop = top + ROW_H - tbody.clientHeight;
}

tbody.addEventListener("keydown", e => {
  const page = Math.max(1, Math.floor(tbody.clientHeight / ROW_H) - 1);
  if (e.key === "ArrowDown") { e.preventDefault(); moveCursor(1, e.shiftKey); }
  else if (e.key === "ArrowUp") { e.preventDefault(); moveCursor(-1, e.shiftKey); }
  else if (e.key === "PageDown") { e.preventDefault(); moveCursor(page, e.shiftKey); }
  else if (e.key === "PageUp") { e.preventDefault(); moveCursor(-page, e.shiftKey); }
  else if (e.key === "Home") { e.preventDefault(); moveCursor(-S.view, e.shiftKey); }
  else if (e.key === "End") { e.preventDefault(); moveCursor(S.view, e.shiftKey); }
  else if (e.key === "Enter") { e.preventDefault(); exportSelected(); }
  else if (e.ctrlKey && e.key.toLowerCase() === "a") { e.preventDefault(); selectAll(); }
  else if (e.ctrlKey && e.key.toLowerCase() === "c") { e.preventDefault(); copyNames("\n"); }
  else if (e.ctrlKey && e.key.toLowerCase() === "x") { e.preventDefault(); copyNames(","); }
});

document.addEventListener("keydown", e => {
  if (e.ctrlKey && e.key.toLowerCase() === "f") { e.preventDefault(); showPage("library"); $("#search").focus(); $("#search").select(); }
  if (e.key === "F5" || (e.ctrlKey && e.key.toLowerCase() === "r")) e.preventDefault();
  if (e.key === "Escape") { $("#searchPop").classList.remove("show"); $("#rowMenu").classList.remove("show"); }
});

function selectionArgs() { return S.selAll ? { all: true } : { indices: [...S.sel].sort((a, b) => a - b) }; }

async function copyNames(sep) {
  if (!selectedCount()) return;
  const n = await run("assets.copyNames", { ...selectionArgs(), sep });
  toast(`Copied ${fmt(n)} name${n === 1 ? "" : "s"}`);
}

function updateBar() {
  updatePreviewButton();
  const n = selectedCount();
  const shown = S.view;
  const filtered = S.text || S.type !== "all";
  $("#countText").innerHTML = n
    ? `<b>${fmt(n)}</b> selected of <b>${fmt(shown)}</b>`
    : filtered ? `<b>${fmt(shown)}</b> of ${fmt(S.total)} shown` : `<b>${fmt(shown)}</b> assets`;
  $("#btnExportSel").disabled = !n || S.busy;
  $("#btnExportAll").disabled = !shown || S.busy;
  $("#btnExportAll").textContent = filtered ? `Export all ${fmt(shown)} shown` : "Export all";
  $("#btnExportSel").innerHTML = `<svg><use href="#i-export"/></svg>` + (n > 1 ? `Export ${fmt(n)}` : "Export selected");
}

// ---------------------------------------------------------------- actions

// With an offline map loaded the button reads "Reload": it re-reads that map (Unload first to go back to a running game).
$("#btnLoad").addEventListener("click", () => S.loaded && S.game?.offline ? run("offline.load", { map: S.game.offline.map }) : run("game.load"));
$("#btnOpenFile").addEventListener("click", () => run("game.loadFile"));
$("#btnClear").addEventListener("click", () => run("game.clear"));

// Offline maps: a Black Ops 4 map read from the install's files (host: games/black_ops_4/offline). The list is asked
// for the first time the drop box is approached, since listing opens the game's storage.
var Offline = (() => {   // var: applyState may run before this line
  const sel = $("#offlineMap");
  const GROUPS = [["zm", "Zombies"], ["mp", "Multiplayer"], ["wz", "Blackout"]];
  let info = null, asked = false, announced = "";
  const option = (value, text, disabled) => { const o = document.createElement("option"); o.value = value; o.textContent = text; o.disabled = !!disabled; return o; };
  function render() {
    const current = S.game?.offline?.map || "";
    sel.replaceChildren(option("", current ? "Offline: " + (S.game.offline.title || current) : "Offline map…"));
    if (!info) sel.append(option("__wait", asked ? "Opening the Black Ops 4 files…" : "Listing maps…", true));
    else {
      if (!info.ok) sel.append(option("__msg", info.message || "No maps found", true));
      for (const [kind, label] of GROUPS) {
        const maps = info.maps?.[kind] || [];
        if (!maps.length) continue;
        const group = document.createElement("optgroup"); group.label = label;
        for (const m of maps) group.append(option(m, info.names?.[m] ? `${info.names[m]} (${m})` : m));
        sel.append(group);
      }
      sel.append(option("__folder", info.install ? "Change Black Ops 4 folder…" : "Choose Black Ops 4 folder…"));
    }
    sel.value = "";
    sel.disabled = S.busy || S.loading;
  }
  async function refresh(force) {
    asked = true;
    if (force) info = null;
    render();
    try { const r = await Bridge.call("offline.maps", { refresh: !!force }); if (!r.pending) { info = r; render(); } }
    catch (e) { info = { ok: false, message: e.message, maps: {} }; render(); }
  }
  Bridge.on("offline.maps", d => { info = d; render(); });
  for (const type of ["pointerenter", "focus"]) sel.addEventListener(type, () => { if (!asked) refresh(false); });
  sel.addEventListener("change", async () => {
    const value = sel.value;
    sel.value = "";
    if (value === "__folder") { try { if (await run("offline.chooseInstall")) refresh(true); } catch (e) { /* toast shown by run */ } }
    else if (value && !value.startsWith("__")) run("offline.load", { map: value });
  });
  // Says what was read once a map has loaded: which zones, how many models, what is listed but not exportable.
  function sync() {
    render();
    const o = S.loaded && S.game?.offline;
    const key = o ? `${o.map}:${S.hostGeneration}` : "";
    if (!o) { announced = ""; return; }
    if (announced && announced.split(":")[0] === o.map) return;
    announced = key;
    toast(`Read ${o.title} from ${o.zones.length} zone files in ${o.seconds} s: ${fmt(o.models)} models, ${fmt(o.placements)} placements.` +
      (o.rigged ? ` ${fmt(o.rigged)} rigged models are listed but cannot be exported yet.` : ""));
  }
  return { sync, refresh };
})();
$("#btnExportSel").addEventListener("click", exportSelected);
$("#btnExportAll").addEventListener("click", () => run("export.selection", { all: true }));
$("#bo3Chip").addEventListener("click", () => { const v = bo3Ready(S.settings) ? "false" : "true"; setSettings({ export_bo3_ready: v, ...bo3ReadyChange(v) }); });
$("#btnPreview").addEventListener("click", () => Preview.request(true));

function exportSelected() { if (selectedCount()) run("export.selection", selectionArgs()); }
function exportIndices(indices) { run("export.selection", { indices }); }

$("#outChip").addEventListener("click", () => run("shell.openExportRoot"));
$$("[data-url]").forEach(a => a.addEventListener("click", () => run("shell.url", { which: a.dataset.url })));
$('[data-action="about"]').addEventListener("click", async () => {
  const info = await run("app.about");
  notice("About Greyhound", info.text);
});

function setExportRoot(p) {
  S.exportRoot = p;
  $("#outPath").textContent = p;
  $("#outChip").title = "Open " + p;
  $$("#exportRootPath, #mapExportRootPath").forEach(el => { el.textContent = p; el.title = p; });
}

// drag & drop package files
let dragDepth = 0;
document.addEventListener("dragenter", e => { if (hasFiles(e)) { dragDepth++; document.body.classList.add("dragging"); } });
document.addEventListener("dragleave", () => { if (--dragDepth <= 0) { dragDepth = 0; document.body.classList.remove("dragging"); } });
document.addEventListener("dragover", e => { e.preventDefault(); });
document.addEventListener("drop", e => {
  e.preventDefault();
  dragDepth = 0; document.body.classList.remove("dragging");
  if (e.dataTransfer.files.length) Bridge.dropFiles(e.dataTransfer.files);
});
function hasFiles(e) { return [...(e.dataTransfer?.types || [])].includes("Files"); }

// ---------------------------------------------------------------- jobs, dialogs, toasts

let jobShown = false;
Bridge.on("job", j => {
  const box = $("#job");
  jobShown = true;
  box.classList.add("show");
  box.classList.toggle("done", j.state === "done");
  box.classList.toggle("failed", j.state === "failed");
  $("#jobTitle").textContent = j.title || "Working";
  $("#jobStatus").textContent = j.status || "";
  const st = $("#jobState");
  st.className = "state tag " + ({ done: "ok", failed: "warn", cancelled: "muted" }[j.state] || "");
  st.textContent = { running: "Running", done: "Finished", failed: "Needs a look", cancelled: "Cancelled" }[j.state] || "Running";
  const bar = $("#jobBar");
  const indet = j.state === "running" && (j.progress == null || j.progress < 0);
  bar.classList.toggle("indet", indet);
  bar.firstElementChild.style.width = indet ? "" : Math.max(0, Math.min(100, j.state === "running" ? j.progress : 100)) + "%";
  const running = j.state === "running";
  $("#jobCancel").hidden = !running || !j.cancellable;
  $("#jobDone").hidden = running;
  $("#jobOpen").hidden = running || !j.path;
  $("#jobOpen").dataset.path = j.path || "";
});
$("#jobCancel").addEventListener("click", () => { run("job.cancel"); $("#jobStatus").textContent = "Cancelling after the current asset…"; });
$("#jobDone").addEventListener("click", () => { $("#job").classList.remove("show"); jobShown = false; });
$("#jobOpen").addEventListener("click", e => run("shell.openPath", { path: e.currentTarget.dataset.path }));

function dialog(title, text, buttons, field) {
  // (2026-12-10) field = { value, label }: a text box under the text; the answer is then { id, value }
  return new Promise(resolve => {
    $("#modalTitle").textContent = title;
    $("#modalText").textContent = text;
    let box = null;
    if (field) {
      const wrap = document.createElement("label");
      wrap.style.cssText = "display:block;margin-top:12px";
      wrap.textContent = field.label || "";
      box = document.createElement("input");
      box.type = "text";
      box.value = field.value || "";
      box.spellcheck = false;
      box.style.cssText = "display:block;width:100%;margin-top:6px;box-sizing:border-box";
      wrap.appendChild(box);
      $("#modalText").appendChild(wrap);
    }
    const mb = $("#modalButtons");
    mb.innerHTML = "";
    buttons.forEach(b => {
      const el = document.createElement("button");
      el.className = "btn" + (b.primary ? " primary" : "");
      el.textContent = b.label;
      el.addEventListener("click", () => { $("#modalBg").classList.remove("show"); resolve(field ? { id: b.id, value: box.value.trim().toLowerCase() } : b.id); });
      mb.appendChild(el);
    });
    $("#modalBg").classList.add("show");
    if (box) { box.focus(); box.select(); } else (mb.querySelector(".primary") || mb.lastChild).focus();
  });
}
function notice(title, text) { return dialog(title, text, [{ id: "ok", label: "OK", primary: true }]); }

Bridge.on("ask", async a => {
  const answer = await dialog(a.title, a.text, a.buttons);
  Bridge.call("ask.answer", { id: a.id, answer });
});
Bridge.on("notice", n => notice(n.title, n.text));
Bridge.on("toast", t => toast(t.text, t.kind));

function toast(text, kind) {
  const el = document.createElement("div");
  el.className = "toast" + (kind === "err" ? " err" : "");
  el.textContent = text;
  $("#toasts").appendChild(el);
  setTimeout(() => el.remove(), kind === "err" ? 5200 : 2600);
}

// ---------------------------------------------------------------- map tools + diagnostics gating

$$("[data-tool]").forEach(b => b.addEventListener("click", () => {
  if (b.disabled) return;
  const args = { tool: b.dataset.tool };
  if (b.dataset.profile) {
    if (gateText("bo4") || S.busy) return;
    args.profile = b.dataset.profile;
  }
  return run("tools.run", args);
}));

// ---------------------------------------------------------------- update (2026-12-13, Diagnostics > Check for updates; only on click)
// The plugin that provides "greyhound.update" (2026-12-21: its own plugin, plugins\greyhound-updater): update-check answers the card; update opens its own window
// (download the full release, check its SHA-256, put it in this Greyhound's place, move the user's files over, remove the old build, restart).
// (2026-12-14, the user: "the older version should no longer exist after an update") no Roll back button: there is no old version left.
async function updaterKit() {
  let list = [];
  try { list = await Bridge.call("plugins.list"); } catch (e) { list = []; }
  return pluginProviding(list, "greyhound.update", "update-check");
}
(function updateCard() {
  const card = $("#updateCard");
  if (!card) return;
  const state = $("#updState"), chk = $("#updCheck"), go = $("#updGo"), notes = $("#updNotes");          // by id: the UI tests' page knows ids only
  // (2026-12-21, the user: "why so wordy") one line; the release notes are the What's new page. "…-20261221-f" reads "December 21 (f)"
  const nice = l => { const m = /(\d{4})(\d\d)(\d\d)(?:-([a-z0-9]+))?$/i.exec(l || ""); return m ? new Date(+m[1], m[2] - 1, +m[3]).toLocaleDateString([], { month: "long", day: "numeric" }) + (m[4] ? " (" + m[4] + ")" : "") : l || ""; };
  // only what needs the user after an update: an old version left behind, copies of their files
  const lastLine = l => l ? [l.previous ? "The old version is still in " + l.previous + ": delete it when you like." : "", l.kept_from_old_version ? "Your copies of files the new version also has: " + l.kept_from_old_version : ""].filter(Boolean).join("\n") : "";
  chk.addEventListener("click", async () => {
    const kit = await updaterKit();
    if (!kit) { state.textContent = "No plugin that updates Greyhound is beside this Greyhound (the Greyhound Updater plugin does), so it cannot look for updates."; return; }
    chk.disabled = true; state.textContent = "Checking…"; go.hidden = notes.hidden = true;
    let r;
    try { r = await run("plugins.query", { id: kit.id, command: "update-check" }); } finally { chk.disabled = false; }
    const u = r && r.ok ? r.result : null;
    if (!u) { state.textContent = "Could not check: " + ((r && r.message) || "unknown error"); return; }
    state.textContent = [
      !u.latest ? "Could not check: " + (u.message || "no release was found")
        : !u.can_update ? "This copy can't update itself: it wasn't unzipped from a release. Newest: " + nice(u.latest) + "."
        : u.newer ? "New version: " + nice(u.latest) + " · " + Math.round(u.size_mb) + " MB"
        : "You're up to date · " + nice(u.current),
      lastLine(u.last)].filter(Boolean).join("\n");
    go.hidden = !(u.newer && u.can_update);
    notes.hidden = !(u.latest && u.page);
  });
  // Greyhound's window opens no web page itself: the plug-in opens it in the user's browser
  notes.addEventListener("click", async () => { const kit = await updaterKit(); if (kit) await run("plugins.query", { id: kit.id, command: "whats-new" }); });
  // (2026-12-14, the user: "put it next to about or have both options") both: the Updates link beside Wiki / About opens this card and checks
  $("#updatesLink").addEventListener("click", () => { showPage("diagnostics"); card.scrollIntoView?.({ block: "center" }); if (!chk.disabled) chk.click(); });
  go.addEventListener("click", async () => {
    const answer = await dialog("Update Greyhound?", "Greyhound closes, updates and opens again. Your settings, exports and caches stay.",
      [{ id: "cancel", label: "Cancel" }, { id: "go", label: "Update", primary: true }]);
    if (answer !== "go") return;
    const kit = await updaterKit();
    const r = kit ? await run("plugins.run", { id: kit.id, command: "update" }) : null;
    toast(r && r.ok ? "The update window opened" : "Could not start: " + ((r && r.message) || "no plugin that updates Greyhound is installed"), r && r.ok ? "ok" : "err");
  });
})();

// ---------------------------------------------------------------- plugins

const PLUGIN_GAME_NAMES = { black_ops_cw: "Cold War", black_ops_4: "Black Ops 4", black_ops_3: "Black Ops 3" };
const pluginGameName = id => PLUGIN_GAME_NAMES[id] || id;
let pluginGameFilter = "";          // "" = all games

// ---- plugin pages (2026-12-17, the user: "how do plugins work so they are intuitive and easy to add?"): a plugin whose plugin.json has
// "page": { "label", "after", "icon", "card" } gets its own button in the sidebar (after the page "after" names, default Map export) and a
// page drawn by its card module: an ES module in the plugin's own folder, export function mount(root, api). Greyhound never changes for a
// new page; the plugin is its folder. api: the plugin's id/name/folder, run(command, args) (a window of its own), query(command) (its
// JSON answer), settings() / setSettings(values) (page_settings.json in its data folder, which its Python side reads too), file(path),
// pickFolder, openPath, toast, dialog.
const pluginPagesMounted = new Set();
function pluginPages(list) {
  for (const p of list) {
    const pg = p && p.valid && p.page && typeof p.page === "object" ? p.page : null;
    if (!pg || !pg.card || pluginPagesMounted.has(p.id)) continue;
    pluginPagesMounted.add(p.id);
    const name = "plugin-" + String(p.id).replace(/[^a-z0-9_-]/gi, "_");
    const btn = document.createElement("button");
    btn.dataset.page = name;
    const icon = /^i-[a-z0-9-]+$/.test(pg.icon || "") && document.getElementById(pg.icon) ? pg.icon : "i-cube";
    btn.innerHTML = '<svg><use href="#' + icon + '"/></svg><span></span>';
    if (/\.svg$/i.test(pg.icon || "")) pluginIcon(p, btn);          // (2026-12-20) the plugin's own icon file: nothing of a plugin lives in index.html
    btn.querySelector("span").textContent = pg.label || p.name;
    btn.title = p.description || "";
    let after = $('.nav button[data-page="' + (pg.after || "tools") + '"]') || $('.nav button[data-page="tools"]');
    while (after && after.nextElementSibling && after.nextElementSibling.dataset && String(after.nextElementSibling.dataset.page || "").startsWith("plugin-")) after = after.nextElementSibling;
    after ? after.after(btn) : $("#nav").appendChild(btn);          // several plugin pages after the same page keep their order
    btn.addEventListener("click", () => showPage(name));
    const sec = document.createElement("section");
    sec.className = "page";
    sec.id = "page-" + name;
    sec.innerHTML = '<div class="scroll"><div class="doc"></div></div>';
    $("#page-tools").after(sec);
    mountPluginCard(p, sec.querySelector(".doc"));
  }
}

// a page icon from an SVG file in the plugin's own folder (page.icon "ui/icon.svg"); scripts, event handlers and links are taken out. Until it
// is read, or when it cannot be, the cube stays (said in the console).
async function pluginIcon(p, btn) {
  try {
    const r = await Bridge.call("plugins.file", { id: p.id, path: p.page.icon });
    const doc = r && r.ok ? new DOMParser().parseFromString(r.text, "image/svg+xml") : null;
    const svg = doc && doc.documentElement && doc.documentElement.nodeName.toLowerCase() === "svg" ? doc.documentElement : null;
    if (!svg) throw new Error((r && r.message) || "not an SVG file");
    svg.querySelectorAll("script, foreignObject").forEach(x => x.remove());
    for (const el of [svg, ...svg.querySelectorAll("*")]) for (const at of [...el.attributes]) if (/^on|href$/i.test(at.name)) el.removeAttribute(at.name);
    btn.querySelector("svg").replaceWith(document.importNode(svg, true));
  } catch (e) {
    console.warn("plugin " + p.id + ": its page icon " + p.page.icon + " could not be drawn (" + (e && e.message ? e.message : e) + "): a cube instead");
  }
}

function mountPluginCard(p, root) {
  root.innerHTML = '<p class="lede">Loading…</p>';
  return mountCard(p, { card: p.page.card, style: p.page.style }, root, p.page.label);
}

// (2026-12-21) cards a plugin brings: its page (above), a side of the Map export card ("cards" "where": "map-export") or a card under the
// plugin list on the Plugins page ("where": "plugins"). The module (an ES module in the plugin's own folder, export function mount(root, api)) is imported once
// per Greyhound run, so it keeps its own state between mounts; its optional style sheet is added once. When it cannot be loaded, the place
// says so: which plugin, which file, what went wrong.
function pluginCards(list, where) {
  return list.filter(p => p && p.valid && p.manifest && Array.isArray(p.manifest.cards))
    .flatMap(p => p.manifest.cards.filter(c => c && c.where === where && typeof c.card === "string").map(c => ({ p, c })));
}
const pluginModules = new Map(), pluginStyles = new Map();
function pluginFileOnce(cache, p, file, use) {
  const key = p.id + "|" + file;
  if (!cache.has(key)) cache.set(key, Bridge.call("plugins.file", { id: p.id, path: file }).then(r => {
    if (!r || !r.ok) throw new Error(file + ": " + ((r && r.message) || "the file was not given"));
    return use(r.text);
  }).catch(e => { cache.delete(key); throw e; }));
  return cache.get(key);
}
async function mountCard(p, entry, root, label) {
  try {
    await settingsReady;          // a card reads Greyhound's settings: never before they are loaded
    if (entry.style) await pluginFileOnce(pluginStyles, p, entry.style, text => {
      const st = document.createElement("style");
      st.dataset.plugin = p.id;
      st.textContent = text;
      document.head.appendChild(st);
    });
    const mod = await pluginFileOnce(pluginModules, p, entry.card, async text => {
      const url = URL.createObjectURL(new Blob([text], { type: "text/javascript" }));
      try { return await import(url); } finally { URL.revokeObjectURL(url); }
    });
    if (typeof mod.mount !== "function") throw new Error(entry.card + " has no mount(root, api) function");
    root.innerHTML = "";
    await mod.mount(root, pluginApi(p));
  } catch (e) {          // loud, in the card's own place
    root.innerHTML = '<div class="card tool"><div class="tool-head"><div class="tx"><div class="t"></div><div class="h"></div></div></div></div>';
    root.querySelector(".t").textContent = (label || p.name) + ": this could not be loaded";
    root.querySelector(".h").textContent = (e && e.message ? e.message : String(e)) + " (plugin " + p.id + ", " + p.folder + ")";
  }
}

// (2026-12-21) settings a plugin keeps in Greyhound's own greyhound.json (its Python side reads them there): plugin.json "app_settings"
// { "name": "default", ... }. Declared with Greyhound's own before app.init (boot), so Greyhound stores them; a name Greyhound itself uses
// is never the plugin's. Only these can be saved through its card's api.app.setSettings.
let coreSettingKeys = null;
function pluginAppSettings(p) {
  const a = p && p.valid && p.manifest && p.manifest.app_settings;
  if (!a || typeof a !== "object" || Array.isArray(a)) return {};
  coreSettingKeys ||= new Set(Object.keys(settingDefaults()));
  return Object.fromEntries(Object.entries(a).filter(([k, v]) => /^[a-z][a-z0-9_]{0,63}$/.test(k) && typeof v === "string" && !coreSettingKeys.has(k)));
}

function pluginApi(p) {
  let cached = null;
  const own = pluginAppSettings(p);
  return Object.freeze({
    app: Object.freeze({          // Greyhound's own settings: all readable (a copy), only the plugin's app_settings writable
      settings: () => ({ ...S.settings }),
      setSettings: values => {
        const bad = Object.keys(values || {}).filter(k => !(k in own));
        if (!bad.length) return setSettings(values);
        const m = p.name + " can only save the settings its plugin.json lists under app_settings, not " + bad.join(", ");
        toast(m, "err");
        return Promise.reject(new Error(m));
      },
      exportRoot: () => S.exportRoot || S.settings.exportroot || "",
    }),
    plugin: Object.freeze({ id: p.id, name: p.name, version: p.version, folder: p.folder, games: [...(p.games || [])] }),
    run: (command, args) => run("plugins.run", { id: p.id, command, args: (args || []).map(String) }),
    query: (command, args) => run("plugins.query", { id: p.id, command, args: (args || []).map(String) }),
    file: path => Bridge.call("plugins.file", { id: p.id, path }),
    settings: async () => {
      if (!cached) { const r = await run("plugins.settings", { id: p.id }); cached = (r && r.ok && r.values) || {}; }
      return { ...cached };
    },
    setSettings: async values => {
      const r = await run("plugins.settings", { id: p.id, values });
      if (r && r.ok) cached = r.values; else toast("Could not save: " + ((r && r.message) || "unknown error"), "err");
      return { ...(cached || {}) };
    },
    pickFolder: (title, initial) => run("dialog.folder", { title, initial }),
    openPath: path => run("shell.openPath", { path }),
    toast, dialog,
  });
}

async function loadPlugins() {
  let list = [];
  try { list = await Bridge.call("plugins.list"); } catch (e) { list = []; }
  pluginPages(list);
  // filter: one button per game any plugin supports; the game that is loaded is suggested by a dot, never forced
  const allGames = [...new Set(list.flatMap(p => p.games || []))];
  if (pluginGameFilter && !allGames.includes(pluginGameFilter)) pluginGameFilter = "";
  const filter = $("#pluginsFilter");
  if (filter) {
    filter.hidden = allGames.length < 2;
    filter.innerHTML = "";
    for (const [id, label] of [["", "All games"], ...allGames.map(g => [g, pluginGameName(g)])]) {
      const b = document.createElement("button");
      b.textContent = label + (id && S.game && S.game.id === id ? " \u2022" : "");
      b.title = id ? "Show only the plugins for " + label + (S.game && S.game.id === id ? " (the game that is loaded)" : "") : "Show every plugin";
      b.className = pluginGameFilter === id ? "on" : "";
      b.addEventListener("click", () => { pluginGameFilter = id; loadPlugins(); });
      filter.appendChild(b);
    }
  }
  const shownList = list.filter(p => !pluginGameFilter || (p.games || []).includes(pluginGameFilter));
  mapExportCard(list);
  bo3PackageMaker = !!pluginProviding(list, "bo3.package", "auto");          // the "For Black Ops 3" switch only when a plugin makes the package
  refreshBo3Chip();
  const sec = $("#pluginsSection");
  if (!sec) return;
  // (2026-12-21, the user: "why is plugins under map export?") the list has its own page now; with no plugin it says so instead of hiding
  sec.hidden = false;
  $("#pluginsCount").textContent = list.length ? (shownList.length < list.length ? shownList.length + " of " : "") + list.length + (list.length === 1 ? " plugin" : " plugins") : "";
  const box = $("#pluginsList");
  box.innerHTML = "";
  if (!list.length) box.textContent = "No plugins are in the plugins folder beside Greyhound.";
  for (const p of shownList) {
    const card = document.createElement("div");
    card.className = "card tool";
    card.innerHTML = '<div class="tool-head"><div class="ic"><svg><use href="#i-map"/></svg></div><div class="tx"><div class="t"></div><div class="h"></div></div></div><div class="foot"></div>';
    card.querySelector(".t").textContent = p.name + " " + p.version;
    for (const g of p.games || []) {          // the games it supports, as tags beside the name
      const t = document.createElement("span");
      t.className = "tag muted";
      t.style.marginLeft = "6px";
      t.textContent = pluginGameName(g);
      card.querySelector(".t").appendChild(t);
    }
    card.querySelector(".h").textContent = p.valid ? (p.description || "") : "Not usable: " + p.error;
    // (2026-12-21) what it still lacks (optional plugins it needs), and other copies of it that are not used
    for (const line of [...(p.notes || []).map(n => "Note: " + n), ...(p.also_found || []).map(f => "Also in " + f + " (not used: the first copy wins)")]) {
      const n = document.createElement("div");
      n.className = "plugin-note";
      n.textContent = line;
      card.querySelector(".tx").appendChild(n);
    }
    const foot = card.querySelector(".foot");
    if (p.valid && p.menu && p.menu.command) {
      const open = document.createElement("button");
      open.className = "btn primary";
      open.textContent = p.menu.label || "Open";
      open.addEventListener("click", async () => {
        const r = await run("plugins.run", { id: p.id, command: p.menu.command });
        toast(r && r.ok ? (p.menu.label || p.name) + " started" : "Could not start: " + ((r && r.message) || "unknown error"), r && r.ok ? "ok" : "err");
      });
      foot.appendChild(open);
    }
    const folder = document.createElement("button");
    folder.className = "btn";
    folder.textContent = "Open folder";
    folder.addEventListener("click", () => run("shell.openPath", { path: p.folder }));
    foot.appendChild(folder);
    // (2026-12-21) "Check": the plugin's own doctor (what it needs, whether this PC has it), one row each, a fix beside what is missing
    if (p.valid && (p.commands || []).some(c => c.name === "doctor")) {
      const check = document.createElement("button");
      check.className = "btn";
      check.textContent = "Check";
      const rows = document.createElement("div");
      rows.className = "plugin-doctor";
      check.addEventListener("click", async () => {
        check.disabled = true;
        rows.textContent = "Checking…";
        let r;
        try { r = await run("plugins.query", { id: p.id, command: "doctor" }); } finally { check.disabled = false; }
        rows.textContent = "";
        const d = r && r.ok ? r.result : null;
        if (!d || !Array.isArray(d.rows)) { rows.textContent = "Could not check: " + ((r && r.message) || "the plugin gave no answer"); return; }
        for (const row of d.rows) {
          const line = document.createElement("div");
          line.className = row.ok ? "ok" : "bad";
          line.textContent = (row.ok ? "\u2713 " : "\u2717 ") + row.name + (row.detail ? ": " + row.detail : "") + (!row.ok && row.fix ? " \u2014 " + row.fix : "");
          rows.appendChild(line);
        }
        if (!d.rows.length) rows.textContent = "Nothing to check.";
      });
      foot.appendChild(check);
      card.appendChild(rows);
    }
    box.appendChild(card);
  }
  // (2026-12-21) cards a plugin adds under this list (plugin.json "cards" with "where": "plugins", e.g. the Map Kit's offline card)
  for (const { p, c } of pluginCards(shownList, "plugins")) {
    const root = document.createElement("div");
    box.appendChild(root);
    mountCard(p, c, root, c.label);
  }
}

// "Export map to Black Ops 3": one card, one side per game. Black Ops 4 is Greyhound's own editable-map export; every other game's side is a
// card a plugin brings (2026-12-21: plugin.json "cards": [{ "where": "map-export", "label", "card", "style" }]; the Cold War side is the
// Map Kit's ui\export_card.js). The user picks the game; each side has the same rows (output destination, what is exported, limitations,
// the export button). A card may hold an element with data-slot="game-switch": the game switch then sits there instead of its own row.
let mapExportGen = 0;
async function mapExportCard(list) {
  const plugPane = $("#mapExportPanePlugin"), bo4Pane = $("#mapExportPaneBo4"), seg = $("#mapExportGame");
  if (!plugPane) return;
  const gen = ++mapExportGen;
  if (!bo4Pane.dataset.built) {          // once: the Black Ops 4 export's rows and button move in from its old card
    const old = $("#editableMapCard");
    const status = document.createElement("div");
    status.className = "opts rows";
    status.style.borderBottom = "0";
    status.innerHTML = '<div class="row"><div class="lbl"><div class="t">Editable map <span class="tag" style="color:#fff;background:var(--err);border-color:var(--err)">EXPERIMENTAL</span></div><div class="h" id="mapExportBo4Status"></div></div></div>';
    bo4Pane.appendChild(status);
    const ctx = $("#editableMapContext");
    ctx.className = ""; $("#mapExportBo4Status").appendChild(ctx);
    for (const part of [$(".opts", old), $(".foot", old)]) if (part) bo4Pane.appendChild(part);
    old.hidden = true; old.style.display = "none";
    bo4Pane.dataset.built = "1";
  }
  // (2026-12-19, B) a card's game switch sits at the end of its tab row and its own row is hidden; it goes back to its own row before the
  // pane is rebuilt, and for Black Ops 4
  const gameRow = $("#mapExportGameRow"), gameHome = gameRow && gameRow.querySelector(".row");
  if (gameHome && seg.parentElement !== gameHome) gameHome.appendChild(seg);
  await settingsReady;
  if (gen !== mapExportGen) return;
  const cards = pluginCards(list, "map-export");
  const saved = S.settings.mapexportgame || "";
  const chosen = saved === "bo4" ? null : cards.find(x => x.p.id === saved) || cards[0] || null;          // "cw" (before 12-21) = the first card
  plugPane.innerHTML = "";
  if (chosen) {
    const root = document.createElement("div");
    plugPane.appendChild(root);
    await mountCard(chosen.p, chosen.c, root, chosen.c.label);
    if (gen !== mapExportGen) return;          // the page was shown again meanwhile: the newer call draws it
  }
  const game = chosen ? chosen.p.id : "bo4";
  seg.innerHTML = "";
  for (const [id, label] of [...cards.map(x => [x.p.id, x.c.label || x.p.name]), ["bo4", "Black Ops 4 (experimental)"]]) {
    const b = document.createElement("button");
    b.textContent = label;
    b.className = game === id ? "on" : "";
    b.addEventListener("click", async () => { await setSettings({ mapexportgame: id }); mapExportCard(list); });
    seg.appendChild(b);
  }
  $("#mapExportNoPlugin").hidden = cards.length > 0;          // loud: where the other games went
  plugPane.hidden = !chosen;
  bo4Pane.hidden = !!chosen;
  const slot = chosen ? plugPane.querySelector('[data-slot="game-switch"]') : null;
  if (slot) slot.appendChild(seg);
  if (gameRow) gameRow.style.display = slot ? "none" : "";
}

loadPlugins();
$$('.nav button[data-page="tools"], .nav button[data-page="plugins"]').forEach(b => b.addEventListener("click", loadPlugins));

async function pickExportRoot() {
  const p = await run("dialog.folder", { title: "Choose where Greyhound writes exports", initial: S.exportRoot });
  if (p) { await setSettings({ exportroot: p }); setExportRoot((await run("app.exportRoot")).path); }
}
$("#mapExportRootPick").addEventListener("click", pickExportRoot);

// The map tools that work on a map read from files; the rest read the running game's memory.
const OFFLINE_TOOLS = ["placements", "modelsFromJson"];
function gateText(need, tool) {
  const id = S.game && S.game.id;
  const ok = {
    bo4cw: GAMES_CW.includes(id) || GAMES_BO4.includes(id),
    cw: GAMES_CW.includes(id),
    bo4: GAMES_BO4.includes(id),
  }[need];
  if (ok && S.loaded && S.game.offline && !OFFLINE_TOOLS.includes(tool)) return "Needs the running game (an offline map is loaded)";
  if (ok && S.loaded && !S.game.file) return "";
  return { bo4cw: "Load a Black Ops 4 or Cold War map first", cw: "Load a Cold War map first", bo4: "Load a Black Ops 4 map first" }[need];
}
function updateGates() {
  $$("[data-need]").forEach(n => {
    const btn = n.parentElement.querySelector("[data-tool]");
    const text = gateText(n.dataset.need, btn?.dataset.tool);
    n.textContent = text;
    if (btn) btn.disabled = !!text || S.busy;
  });
  const tag = $("#toolsGameTag");
  tag.textContent = S.loaded && S.game ? S.game.name : "No map";
  tag.className = "tag" + (S.loaded ? "" : " muted");
  const cw = GAMES_CW.includes(S.game?.id);
  $("#editableMapContext").textContent = gateText("bo4", "brushes")
    ? "No live BO4 map loaded."
    : `${S.game.name} · Exports the map currently loaded in game.`;
  $("#mapExportRootPick").disabled = S.busy;
  $("#mapToolsTitle").textContent = "Map export";
  $("#mapToolsIntro").textContent = "Pick the game on the card, load the map in that game, then press Export.";
  const advanced = $("#mapAdvanced");
  const diag = $("#page-diagnostics .doc");
  if (diag && advanced.parentElement !== diag) {          // moved once: these are single steps for troubleshooting, not the way to export a map
    advanced.open = false;
    advanced.style.marginTop = "34px";
    diag.appendChild(advanced);
  }
  $$('[data-tool="verifyRuntime"],[data-tool="verifyExport"]').forEach(b => b.disabled = S.busy);
}

// ---------------------------------------------------------------- settings

const CHECK = `<svg><use href="#i-check"/></svg>`;
const MODEL_FORMATS = [
  ["export_castmdl", "CAST", "Blender · Maya"], ["export_semodel", "SEModel", "Maya plugin"],
  ["export_gltf", "glTF", "text + bin"], ["export_glb", "GLB", "single file"],
  ["export_obj", "OBJ", "static mesh"], ["export_ma", "Maya", ".ma scene"],
  ["export_smd", "SMD", "Valve"], ["export_xna", "XNALara", ".mesh.ascii"],
  ["export_xmexport", "XMODEL_EXPORT", "CoD modtools"], ["export_xmbin", "XMODEL_BIN", "CoD modtools"],
];

// "Export for Black Ops 3" (Cold War): one switch for a package that installs into the BO3 mod tools. It sets what the
// cold-war-bo3-materials plugin needs - model text (XMODEL_EXPORT, which the plugin fixes and turns into XMODEL_BIN with BO3's own
// converter), every LOD, PNG textures beside each model, material data -
// and locks those options while it is on. Turning it off puts back what was selected before.
const BO3_READY = {
  export_xmbin: "false", export_xmexport: "true", export_castmdl: "false", export_semodel: "false", export_gltf: "false", export_glb: "false",
  export_obj: "false", export_ma: "false", export_smd: "false", export_xna: "false",
  exportalllods: "true", exportmodelimg: "true", global_images: "false", exportimgnames: "true", exportimg: "PNG", exportgdt_bo3: "true",
  exportvtxcolor: "true",   // decal layers blend by vertex alpha: without the colours every layer shows at full strength
};
const bo3Ready = s => s.export_bo3_ready === "true";
function bo3ReadyChange(v) {
  if (v === "true") return { ...BO3_READY, bo3_ready_restore: JSON.stringify(Object.fromEntries(Object.keys(BO3_READY).map(k => [k, S.settings[k] ?? ""]))) };
  let before = {};
  try { before = JSON.parse(S.settings.bo3_ready_restore || "{}"); } catch { before = {}; }
  return { ...Object.fromEntries(Object.entries(before).filter(([k, val]) => k in BO3_READY && k !== "exportgdt_bo3" && typeof val === "string" && val)), bo3_ready_restore: "" };
}
const BO3_LOCK_NOTE = "Set by Export for Black Ops 3.";

// Mirrors GeneralSettings' combo: map data wins, then probe depth.
function cwMode(s) {
  if (s.cwmapdata === "true") return "mapdata";
  if (s.cwprobepayloads === "true") return s.cwdeepProbe === "true" ? "deep" : "probe";
  return "headers";
}

// Every row maps to settings keys. get/set allow one control to drive several keys.
const SCHEMA = [
  {
    id: "output", title: "Output", sub: "Where exports are written.",
    rows: [
      { type: "exportRoot", label: "Export folder", hint: "Each game gets its own folder inside, e.g. black_ops_cw\\xmodels." },
      { type: "folder", key: "bo3root", label: "Black Ops III folder",
        hint: "The folder that contains BlackOps3.exe (with the mod tools). One setting for everything that installs into Black Ops 3: map packages, terrain, the Map Kit's Install and Remove.",
        empty: "Not chosen: packages are still made, and their install.bat asks where to install" },
    ],
  },
  {
    id: "library", title: "Library", sub: "Choose which asset types to read. Fewer types load faster. Reload the game to apply changes.",
    rows: [
      {
        type: "chips", label: "Asset types to load", items: [
          ["showxmodel", "Models", "", true], ["showxanim", "Animations", "", true], ["showximage", "Images", "", false],
          ["showxsounds", "Sounds", "", false], ["showxmtl", "Materials", "", false], ["showxrawfiles", "Raw files", "", false],
          ["showxterrain", "TerrainGfx", "BO4 · CW", true],
          ["showxdecals", "Decals", "BO4", false],
        ]
      },
      { type: "seg", key: "assetsortmethod", def: "Name", label: "Initial sort", hint: "Order after loading. Click a column header to re-sort any time.", options: [["Name", "Name"], ["Details", "Details"], ["None", "Game order"]] },
    ],
  },
  {
    id: "models", title: "Models", sub: "Choose model formats, detail levels and how textures are saved.",
    rows: [
      {
        type: "toggle", key: "export_bo3_ready", def: "false", label: "Export for Black Ops 3", badge: "Cold War",
        hint: "One switch for a ready-to-install package: BO3 model files with every LOD, PNG textures, converted materials and a gallery prefab. When the export finishes, Open folder shows the package: run install.bat in it.",
        also: bo3ReadyChange, keys: { bo3_ready_restore: "", exportgdt_bo3: "true" },
      },
      { type: "chips", label: "Formats", hint: "Every selected format is written for each model.", items: MODEL_FORMATS.map(([k, l, s]) => [k, l, s, k === "export_semodel"]), lock: bo3Ready },
      { type: "seg", key: "exportalllods", def: "true", label: "Level of detail", hint: "All LODs preserves the lower-detail meshes for the final port.", options: [["false", "Highest detail only"], ["true", "All LODs"]], lock: bo3Ready },
      {
        type: "seg", label: "Textures", hint: "Use textures beside each model for porting. BO4 PNG exports automatically reuse matching conversions within a batch.",
        options: [["off", "Don't export"], ["model", "Beside each model"], ["global", "Shared folder"]],
        get: s => s.exportmodelimg !== "true" ? "off" : s.global_images === "true" ? "global" : "model",
        set: v => ({ exportmodelimg: v === "off" ? "false" : "true", global_images: v === "global" ? "true" : "false" }),
        keys: { exportmodelimg: "true", global_images: "false" }, lock: bo3Ready,
      },
      {
        type: "more", label: "More model options", rows: [
          { type: "toggle", key: "exportimgnames", def: "true", label: "Material data", hint: "Keeps source techsets, image assignments and decoded constants, including available color tints.", lock: bo3Ready },
          { type: "toggle", key: "mdlmtlfolders", def: "true", label: "Group textures by material", hint: "One folder per material instead of one flat folder." },
          { type: "toggle", key: "skipprevmodel", def: "true", label: "Skip models already exported", hint: "Checks the export folder and skips existing files." },
          { type: "toggle", key: "exportvtxcolor", def: "true", label: "Vertex colors", hint: "Preserves source colors and material blend weights.", lock: bo3Ready },
          { type: "toggle", key: "reverse_lod_numbering", def: "false", label: "Number LODs from the highest detail", hint: "BO4 / Cold War: LOD0 is the most detailed." },
          { type: "toggle", key: "exporthitbox", def: "false", label: "Hitbox", hint: "Black Ops 1 and 3 only." },
        ]
      },
    ],
  },
  {
    id: "anims", title: "Animations", sub: "Choose one or more formats. Each selected format is written for every animation.",
    rows: [
      { type: "chips", label: "Formats", items: [["export_seanim", "SEAnim", "Maya plugin", true], ["export_castanim", "CAST", "Blender · Maya", false], ["export_directxanim", "Direct XAnim", "WaW / BO1 modtools", false]] },
      { type: "seg", key: "directxanim_ver", def: "17", label: "Direct XAnim target", hint: "Only used when Direct XAnim is selected.", options: [["17", "World at War"], ["19", "Black Ops 1"]], when: s => s.export_directxanim === "true" },
      { type: "toggle", key: "skipprevanim", def: "true", label: "Skip animations already exported" },
    ],
  },
  {
    id: "images", title: "Images", sub: "Image format and processing options for texture exports.",
    rows: [
      { type: "seg", key: "exportimg", def: "PNG", label: "Format", hint: "PNG for Black Ops 3 modtools, TGA for older modtools. Some DDS formats need editor plugins.", options: [["PNG", "PNG"], ["TGA", "TGA"], ["TIFF", "TIFF"], ["DDS", "DDS"]], lock: bo3Ready },
      { type: "toggle", key: "patchnormals", def: "true", label: "Rebuild normal maps", hint: "Restores the blue channel the game strips from packed normals." },
      { type: "toggle", key: "patchcolor", def: "true", label: "Clean color maps", hint: "Removes specular data packed into the alpha channel." },
      { type: "toggle", key: "skipprevimg", def: "true", label: "Skip images already exported" },
    ],
  },
  {
    id: "sounds", title: "Sounds", sub: "Audio format, folder structure and options for existing files.",
    rows: [
      { type: "seg", key: "exportsnd", def: "WAV", label: "Format", hint: "FLAC is lossless and smaller, but modtools can't read it.", options: [["WAV", "WAV"], ["FLAC", "FLAC"]] },
      { type: "toggle", key: "keepsndpath", def: "true", label: "Keep the game's folder structure", hint: "Recommended: many sounds share a file name." },
      { type: "toggle", key: "skipprevsound", def: "true", label: "Skip sounds already exported" },
      { type: "toggle", key: "skipblankaudio", def: "false", label: "Skip silent audio in SAB files" },
      { type: "toggle", key: "usesabindexbo4", def: "false", label: "Name BO4 sounds by SAB name + index" },
    ],
  },
  {
    id: "terrain", title: "Terrain",
    sub: "Terrain for Black Ops 3. Choose what to export and your Black Ops III folder, then select the Terrain asset in the Library and export it.",
    rows: [
      { type: "seg", key: "terrainbo3mode", def: "tin", label: "What to export", options: [["tin", "TIN for Black Ops 3"], ["source", "Source"]],
        hintFn: s => (s.terrainbo3mode || "tin") === "source"
          ? "Source: the game's own terrain data, unchanged, for Terrain Reconstructor. Nothing is installed into Black Ops III."
          : GAMES_BO4.includes(S.game?.id)
            ? "TIN from Black Ops 4 is NOT EXPORTABLE YET: the export writes the Source package instead and says so. TIN works for Cold War."
            : "TIN: terrain patches that Radiant opens directly, made as an install package. It is the only method for now: the shape is an approximation and the export reports its height error. NOT EXPORTABLE YET: the terrain's own textures and blending (plain materials are written)." },
      { type: "folder", key: "bo3root", label: "Black Ops III folder", when: s => (s.terrainbo3mode || "tin") !== "source",
        hint: "The folder that contains BlackOps3.exe. After a TIN export the installer opens on this folder in its own window and shows its progress. Close Radiant first.",
        empty: "Not chosen: the package is made, and its install.bat asks where to install" },
      { type: "folder", key: "terrainoutputroot", label: "Terrain output folder", when: s => !!s.terrainoutputroot,
        hint: "Set earlier: terrain exports are written here instead of the export folder. Reset to use the export folder.", empty: "Same as export folder" },
    ],
  },
  {
    id: "decals", title: "Decals", badge: "EXPERIMENTAL",
    sub: "Experimental: check the result before relying on it. Select a decal in the Library and export a folder to copy into Black Ops 3 Mod Tools. Enable Decals under Library, then reload the game.",
    rows: [
      { type: "note", label: "Supported decals", hint: "BO4 color/reveal grunge materials are supported. Other shader families are listed with their support status. Cold War decals use a different format and are not converted yet." },
      { type: "seg", key: "decalplacements", def: "false", label: "Decal output", options: [["false", "Reusable asset"], ["true", "Asset + original placements"]], hint: "Placements add a Radiant prefab at the source map coordinates. Unsupported placements are reported; terrain export stays independent." },
    ],
  },
  {
    id: "names", title: "Asset names",
    sub: "Black Ops 4, Cold War and newer games store many names as hashes. A name database turns them back into readable names.",
    rows: [{ type: "saluki" }],
  },
  {
    id: "appearance", title: "Appearance",
    sub: "Your colors, your layout. Personalize the entire workspace.",
    rows: [{ type: "appearance" }],
  },
  {
    id: "research", title: "Cold War research", badge: "Advanced",
    sub: "Adds raw Cold War pools to the Library as cw_pool rows. Export them like any other asset. None of these are needed for normal exports.",
    rows: [
      {
        type: "chips", label: "Pool groups to load", items: [
          ["showcwworld", "Map worlds"], ["showcwnav", "Navigation"], ["showcwcollision", "Collision"], ["showcwentities", "Entities / dynamic models"],
          ["showcwtriggers", "Triggers"], ["showcwfx", "Effects"], ["showcwai", "AI / animation tables"],
        ].map(([k, l]) => [k, l, "", false])
      },
      {
        type: "select", label: "Pool export mode",
        options: [["headers", "Headers only"], ["mapdata", "Map data + readback verification"], ["probe", "Probe referenced bytes"], ["deep", "Deep probe (experimental)"]],
        get: cwMode,
        set: v => ({ cwmapdata: v === "mapdata" ? "true" : "false", cwprobepayloads: v === "probe" || v === "deep" ? "true" : "false", cwdeepProbe: v === "deep" ? "true" : "false" }),
        keys: { cwmapdata: "false", cwprobepayloads: "false", cwdeepProbe: "false" },
        hintFn: s => ({
          headers: "Pool headers only. Referenced geometry and entity properties are not collected.",
          mapdata: "Captures the sections chosen below and verifies them by reading them back.",
          probe: "Headers plus small samples of referenced memory. Samples may be incomplete.",
          deep: "Bounded reference probes plus the sections below. Collision topology is experimental.",
        })[cwMode(s)],
      },
      {
        type: "chips", label: "Map data sections", hint: "Used by the Map data and Deep probe modes.",
        when: s => s.cwmapdata === "true" || s.cwdeepProbe === "true",
        items: [["cwcaptureplacements", "Placements", "", true], ["cwcaptureentities", "Entities / triggers", "", true], ["cwcapturecollision", "Collision payloads", "", true], ["cwcapturesplines", "Splined model inputs", "", false]],
      },
      { type: "toggle", key: "cwcollisioncodeprobe", def: "false", label: "Capture collision reader code instead of pool data", hint: "Research only. Needs the researched CW build." },
    ],
  },
];

const SETTINGS_GROUPS = [
  { title: "Workspace", ids: ["output", "library", "appearance", "names"] },
  { title: "Export options", ids: ["models", "anims", "images", "sounds", "terrain", "decals"] },
];
const settingsOrder = SETTINGS_GROUPS.flatMap(group => group.ids);
SCHEMA.sort((a, b) => settingsOrder.indexOf(a.id) - settingsOrder.indexOf(b.id));

// Map-tool option groups rendered into the tool cards.
const GROUPS = {
  placements: [
    { type: "toggle", key: "cwnonstaticplacements", def: "false", label: "Include non-static placements and entity classes", hint: "Cold War." },
    { type: "toggle", key: "cwproxyfilter", def: "false", label: "Drop combined building proxies", hint: "Removes proxies that duplicate captured detail models. Removals are recorded." },
    { type: "toggle", key: "cworganizeplacements", def: "false", label: "Sort into per-category folders", hint: "Makes a sorted copy of the export.", requires: "cwnonstaticplacements" },
    { type: "toggle", key: "cwverifyplacements", def: "false", label: "Verify against the captured bytes", requires: "cwnonstaticplacements" },
  ],
  brushes: [
    { type: "toggle", key: "cwradiantbrushes", def: "false", label: "Also build brushes during Cold War pool exports", hint: "Optional Cold War shortcut. The Export brushes button supports both BO4 and Cold War.", also: v => v === "true" ? { showcwcollision: "true" } : {} },
    { type: "toggle", key: "cwradianttypes", def: "true", label: "Assign stock tool materials for Cold War", hint: "BO4 always uses verified stock tool assignments. Substitutions and differences are listed in the export report." },
    { type: "toggle", key: "cwradiantvolumes", def: "true", label: "Include triggers, volumes and entity JSON" },
    { type: "toggle", key: "cwfloattriangles", def: "false", label: "Also write collision triangles as OBJ", hint: "Cold War reference geometry; does not create triangle brushes." },
    { type: "toggle", key: "cwmodeltriangles", def: "false", label: "Include BO4 triangle collision surfaces", hint: "Decoded JSON." },
  ],
};

function allRows(rows, out = []) {
  rows.forEach(r => { out.push(r); if (r.rows) allRows(r.rows, out); });
  return out;
}
function settingDefaults() {
  const d = { exportroot: "", salukinamefolder: "", salukiautoupdate: "false", salukirevision: "", bo4capturemode: "0", previewlayout: "grid", previewlibraryversion: "0", previewdivider: "0.5",
    mapexportgame: "" };          // the game side of the Map export card: "bo4" or a plugin id ("" = the first plugin card); a plugin's own settings come from its plugin.json app_settings
  const rows = allRows(SCHEMA.flatMap(s => s.rows).concat(GROUPS.placements, GROUPS.brushes));
  rows.forEach(r => {
    if (r.key) d[r.key] = r.def ?? "";
    if (r.keys) Object.assign(d, r.keys);
    if (r.items) r.items.forEach(([k, , , def]) => d[k] = def ? "true" : "false");
  });
  return { ...d, ...Appearance.defaults() };
}

// Serialize writes so dragging/changing controls cannot let an older save win.
let settingsWrite = Promise.resolve();
let settingsRevision = 0;
const settingsVersions = new Map();
async function setSettings(changes) {
  const revision = ++settingsRevision;
  const previous = Object.fromEntries(Object.keys(changes).map(key => [key, S.settings[key]]));
  Object.keys(changes).forEach(key => settingsVersions.set(key, revision));
  Object.assign(S.settings, changes);
  refreshSettingsUI();
  if ("previewlayout" in changes || "previewdivider" in changes) Preview.restore();
  const write = settingsWrite.then(async () => {
    await run("settings.set", { values: changes });
    const appearance = Object.fromEntries(Object.entries(changes).filter(([key]) => key in Appearance.defaults()));
    if (Object.keys(appearance).length) appearanceChannel?.postMessage(appearance);
  }).catch(error => {
    Object.keys(changes).forEach(key => { if (settingsVersions.get(key) === revision) S.settings[key] = previous[key]; });
    refreshSettingsUI();
    if ("previewlayout" in changes || "previewdivider" in changes) Preview.restore();
    throw error;
  });
  settingsWrite = write.catch(() => {});
  return write;
}

function rowHTML(r, i) {
  const id = `r${i}`;
  const lbl = `<div class="lbl"><div class="t" id="label-${id}">${esc(r.label)}${r.badge ? ` <span class="tag muted">${esc(r.badge)}</span>` : ""}</div>${r.hint || r.hintFn ? `<div class="h" id="hint-${id}" data-hint="${id}">${esc(r.hint || "")}</div>` : ""}</div>`;
  switch (r.type) {
    case "appearance":
      return Appearance.html();
    case "note":
      return `<div class="row" data-row="${id}">${lbl}</div>`;
    case "toggle":
      return `<div class="row" data-row="${id}">${lbl}<label class="switch"><input type="checkbox" id="control-${id}" data-id="${id}" aria-labelledby="label-${id}" ${r.hint || r.hintFn ? `aria-describedby="hint-${id}"` : ""}><span class="track"></span></label></div>`;
    case "seg":
      return `<div class="row" data-row="${id}">${lbl}<div class="seg" role="group" aria-labelledby="label-${id}" data-id="${id}">${r.options.map(([v, l]) => `<button data-v="${esc(v)}">${esc(l)}</button>`).join("")}</div></div>`;
    case "select":
      return `<div class="row" data-row="${id}">${lbl}<select aria-labelledby="label-${id}" data-id="${id}">${r.options.map(([v, l]) => `<option value="${esc(v)}">${esc(l)}</option>`).join("")}</select></div>`;
    case "chips":
      return `<div class="row stack" data-row="${id}">${lbl}<div class="chips" role="group" aria-labelledby="label-${id}" data-id="${id}">${r.items.map(([k, l, sub]) => `<button class="chip" data-k="${k}"><span class="box">${CHECK}</span>${esc(l)}${sub ? ` <span class="sub">${esc(sub)}</span>` : ""}</button>`).join("")}</div></div>`;
    case "folder":
      return `<div class="row stack" data-row="${id}">${lbl}<div class="path-controls"><div class="path" data-path="${id}"></div><button class="btn sm" data-pick="${id}">Choose…</button><button class="btn sm ghost" data-clear="${id}">Reset</button></div></div>`;
    case "exportRoot":
      return `<div class="row stack">${lbl}<div class="path-controls"><div class="path" id="exportRootPath"></div><button class="btn sm" id="exportRootPick">Choose…</button><button class="btn sm ghost" id="exportRootOpen" aria-label="Open export folder in Explorer" title="Open in Explorer"><svg><use href="#i-folder"/></svg></button><button class="btn sm ghost" id="exportRootReset" title="Use the default exported_files folder beside Greyhound">Use default</button></div></div>`;
    case "saluki":
      return `<div class="row stack"><div class="lbl"><div class="t">Name database <span class="tag muted" id="salukiState"></span></div><div class="h" id="salukiHint"></div></div>
        <div style="display:flex;gap:8px;flex-wrap:wrap"><button class="btn sm primary" id="salukiDownload">Download / update</button><button class="btn sm" id="salukiFolder">Use a local folder…</button><button class="btn sm ghost" id="salukiLink">cod-name-db on GitHub</button><button class="btn sm ghost danger" id="salukiDisable">Turn off</button></div></div>
        <div class="row"><div class="lbl"><div class="t">Update automatically</div><div class="h">Checks once a day when loading assets.</div></div><label class="switch"><input type="checkbox" id="salukiAuto" aria-label="Update name database automatically"><span class="track"></span></label></div>`;
    case "more":
      return `<details class="more"><summary>${esc(r.label)}</summary><div class="rows">${r.rows.map((x, k) => rowHTML(x, `${i}_${k}`)).join("")}</div></details>`;
  }
  return "";
}

const ROWS = new Map();
function indexRows(rows, prefix) {
  rows.forEach((r, k) => {
    const id = `${prefix}${k}`;
    ROWS.set(`r${id}`, r);
    if (r.rows) indexRows(r.rows, `${id}_`);
  });
}

function renderSettings() {
  const body = $("#settingsBody");
  SCHEMA.forEach((sec, si) => {
    const el = document.createElement("div");
    el.className = "section";
    el.id = "set-" + sec.id;
    const normal = sec.rows.filter(r => r.type !== "more");
    const more = sec.rows.filter(r => r.type === "more");
    el.innerHTML = `<h3>${esc(sec.title)}${sec.badge ? (sec.badge === "EXPERIMENTAL" ? ` <span class="tag" style="color:#fff;background:var(--err);border-color:var(--err)">EXPERIMENTAL</span>` : ` <span class="tag muted">${esc(sec.badge)}</span>`) : ""}</h3>${sec.sub ? `<p class="sub">${esc(sec.sub)}</p>` : ""}
      <div class="card"><div class="rows">${normal.map(r => rowHTML(r, `${si}_${sec.rows.indexOf(r)}`)).join("")}</div>${more.map(r => rowHTML(r, `${si}_${sec.rows.indexOf(r)}`)).join("")}</div>`;
    // "Cold War research" is for troubleshooting, not for normal exports: it lives on the Diagnostics page
    (sec.id === "research" ? ($("#page-diagnostics .doc") || body) : body).appendChild(el);
    if (sec.id === "research") el.style.marginTop = "34px";
    indexRows(sec.rows, `${si}_`);
  });
  Object.entries(GROUPS).forEach(([g, rows]) => {
    $(`[data-group="${g}"]`).innerHTML = rows.map((r, k) => rowHTML(r, `${g}_${k}`)).join("");
    indexRows(rows, `${g}_`);
  });
  $("#toc").innerHTML = SETTINGS_GROUPS.map(group => `<div class="toc-group"><span class="toc-heading">${group.title}</span>${group.ids.map(id => `<a href="#set-${id}" data-to="set-${id}">${esc(SCHEMA.find(s => s.id === id).title)}</a>`).join("")}</div>`).join("");
  $("#settingsJump").innerHTML = SETTINGS_GROUPS.map(group => `<optgroup label="${group.title}">${group.ids.map(id => `<option value="set-${id}">${esc(SCHEMA.find(s => s.id === id).title)}</option>`).join("")}</optgroup>`).join("");
  function jumpTo(id) {
    const section = $("#" + id);
    section.scrollIntoView({ behavior: S.settings.uireducedmotion === "true" || matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth", block: "start" });
    const heading = section.querySelector("h3");
    heading.tabIndex = -1;
    heading.focus({ preventScroll: true });
  }
  $$("#toc a").forEach(a => a.addEventListener("click", e => { e.preventDefault(); jumpTo(a.dataset.to); }));
  $("#settingsJump").addEventListener("change", e => jumpTo(e.target.value));
  const sc = $("#settingsScroll");
  sc.addEventListener("scroll", () => {
    let cur = SCHEMA[0].id;
    const top = sc.getBoundingClientRect().top;
    SCHEMA.filter(s => settingsOrder.includes(s.id)).forEach(s => { if ($("#set-" + s.id).getBoundingClientRect().top - top <= 120) cur = s.id; });
    if (sc.scrollTop + sc.clientHeight >= sc.scrollHeight - 4) cur = SCHEMA[SCHEMA.length - 1].id;
    $$("#toc a").forEach(a => { const active = a.dataset.to === "set-" + cur; a.classList.toggle("on", active); if (active) a.setAttribute("aria-current", "location"); else a.removeAttribute("aria-current"); });
    $("#settingsJump").value = "set-" + cur;
  });
  wireSettings();
  ROWS.forEach((r, id) => {
    if (r.type !== "toggle") return;
    const text = $("#label-" + id);
    const label = document.createElement("label");
    label.htmlFor = "control-" + id;
    label.innerHTML = text.innerHTML;
    text.replaceChildren(label);
  });
  Appearance.mount($("#set-appearance"), setSettings);
  $$(".nav button").forEach(button => { button.title = button.textContent.trim(); button.setAttribute("aria-label", button.textContent.trim()); });
}

function wireSettings() {
  document.addEventListener("change", e => {
    const id = e.target.dataset && e.target.dataset.id;
    const r = id && ROWS.get(id);
    if (!r) return;
    if (r.type === "toggle") {
      const v = e.target.checked ? "true" : "false";
      setSettings({ [r.key]: v, ...(r.also ? r.also(v) : {}) });
    } else if (r.type === "select") {
      setSettings(r.set ? r.set(e.target.value) : { [r.key]: e.target.value });
    }
  });
  document.addEventListener("click", e => {
    const segBtn = e.target.closest(".seg button");
    if (segBtn) {
      const r = ROWS.get(segBtn.parentElement.dataset.id);
      if (r) setSettings(r.set ? r.set(segBtn.dataset.v) : { [r.key]: segBtn.dataset.v });
      return;
    }
    const chip = e.target.closest(".chip");
    if (chip && chip.parentElement.dataset.id) {
      const k = chip.dataset.k;
      setSettings({ [k]: S.settings[k] === "true" ? "false" : "true" });
      return;
    }
    const pick = e.target.closest("[data-pick]");
    if (pick) {
      const r = ROWS.get(pick.dataset.pick);
      run("dialog.folder", { title: r.label, initial: S.settings[r.key] || S.exportRoot }).then(p => p && setSettings({ [r.key]: p }));
      return;
    }
    const clr = e.target.closest("[data-clear]");
    if (clr) { setSettings({ [ROWS.get(clr.dataset.clear).key]: "" }); return; }
  });

  $("#exportRootPick").addEventListener("click", pickExportRoot);
  $("#exportRootReset").addEventListener("click", async () => { await setSettings({ exportroot: "" }); setExportRoot((await run("app.exportRoot")).path); });
  $("#exportRootOpen").addEventListener("click", () => run("shell.openExportRoot"));

  $("#salukiDownload").addEventListener("click", () => run("names.download"));
  $("#salukiFolder").addEventListener("click", () => run("names.folder"));
  $("#salukiDisable").addEventListener("click", () => run("names.disable"));
  $("#salukiLink").addEventListener("click", () => run("shell.url", { which: "saluki" }));
  $("#salukiAuto").addEventListener("change", e => e.target.checked ? run("names.download") : setSettings({ salukiautoupdate: "false" }));
}

function refreshSettingsUI() {
  const s = S.settings;
  ROWS.forEach((r, id) => {
    const rowEl = $(`[data-row="${id}"]`);
    if (rowEl && r.when) rowEl.classList.toggle("hidden", !r.when(s));
    if (rowEl && r.requires) {
      const on = s[r.requires] === "true";
      rowEl.classList.toggle("disabled", !on);
      const inp = rowEl.querySelector("input");
      if (inp) inp.disabled = !on;
    }
    if (rowEl && r.lock) {          // an option another switch controls: shown, greyed, not clickable
      const locked = r.lock(s);
      rowEl.classList.toggle("locked", locked);
      rowEl.querySelectorAll("input, button, select").forEach(el => { el.disabled = locked; });
      const t = rowEl.querySelector(".lbl .t");
      let note = t && t.querySelector(".lock-note");
      if (locked && t && !note) { note = document.createElement("span"); note.className = "tag muted lock-note"; note.textContent = BO3_LOCK_NOTE; t.appendChild(note); }
      if (!locked && note) note.remove();
    }
    const hint = $(`[data-hint="${id}"]`);
    if (hint && r.hintFn) hint.textContent = r.hintFn(s);
    if (r.type === "toggle") { const el = $(`input[data-id="${id}"]`); if (el) el.checked = s[r.key] === "true"; }
    if (r.type === "seg") {
      const v = r.get ? r.get(s) : s[r.key];
      $$(`.seg[data-id="${id}"] button`).forEach(b => { b.classList.toggle("on", b.dataset.v === v); b.setAttribute("aria-pressed", String(b.dataset.v === v)); });
    }
    if (r.type === "select") { const el = $(`select[data-id="${id}"]`); if (el) el.value = r.get ? r.get(s) : s[r.key]; }
    if (r.type === "chips") $$(`.chips[data-id="${id}"] .chip`).forEach(c => { c.classList.toggle("on", s[c.dataset.k] === "true"); c.setAttribute("aria-pressed", String(s[c.dataset.k] === "true")); });
    if (r.type === "folder") { const el = $(`[data-path="${id}"]`); if (el) { el.textContent = s[r.key] || r.empty; el.title = el.textContent; el.style.color = s[r.key] ? "" : "var(--text-faint)"; } }
  });
  const folder = s.salukinamefolder, auto = s.salukiautoupdate === "true";
  $("#salukiState").textContent = folder ? (auto ? "Downloaded" : "Local folder") : "Off";
  $("#salukiState").className = "tag " + (folder ? "ok" : "muted");
  $("#salukiHint").textContent = folder ? folder : "Optional. Only fills in names Greyhound couldn't resolve; existing names are kept.";
  $("#salukiAuto").checked = auto;
  $("#salukiDisable").disabled = !folder;
  refreshBo3Chip();
  applyTheme();
}

// The same switch beside the export buttons, for Cold War only, and (2026-12-21) only when a plugin provides "bo3.package" (bo3PackageMaker)
function refreshBo3Chip() {
  const chip = $("#bo3Chip");
  if (!chip) return;
  const on = bo3Ready(S.settings);
  chip.hidden = !GAMES_CW.includes(S.game?.id) || !bo3PackageMaker;
  chip.classList.toggle("on", on);
  chip.setAttribute("aria-pressed", String(on));
  chip.title = on ? "On: exports become a Black Ops 3 package (model files, textures, materials, install.bat). Click to turn off."
    : "Off. Click to make every export a ready-to-install Black Ops 3 package.";
}
Bridge.on("state", () => refreshBo3Chip());

Bridge.on("settings", vals => { Object.assign(S.settings, vals); refreshSettingsUI(); });

// ---------------------------------------------------------------- theme

const media = matchMedia("(prefers-color-scheme: dark)");
media.addEventListener("change", applyTheme);
const appearanceChannel = typeof BroadcastChannel === "function" ? new BroadcastChannel("greyhound-appearance") : null;
if (appearanceChannel) appearanceChannel.onmessage = e => {
  if (!e.data || typeof e.data !== "object") return;
  const values = Object.fromEntries(Object.entries(e.data).filter(([key, value]) => key in Appearance.defaults() && typeof value === "string"));
  Object.assign(S.settings, values);
  refreshSettingsUI();
};
let lastDark = null;
function applyTheme() {
  const pref = S.settings.uitheme || "system";
  const dark = pref === "dark" || (pref === "system" && media.matches);
  const rowHeight = Appearance.apply(S.settings, dark);
  if (rowHeight !== ROW_H) {
    const index = tbody.scrollTop / ROW_H;
    ROW_H = rowHeight;
    $("#spacer").style.height = (S.view * ROW_H) + "px";
    tbody.scrollTop = index * ROW_H;
    scheduleRender();
  }
  if (dark !== lastDark) { lastDark = dark; Bridge.call("app.theme", { dark }).catch(() => { }); }
}

// ---------------------------------------------------------------- BO4 diagnostic modes

async function loadBo4Modes() {
  const modes = await run("tools.bo4Modes");
  const sel = $("#bo4Mode");
  sel.innerHTML = modes.modes.map((m, i) => `<option value="${i}">${esc(m.label)}</option>`).join("");
  sel.value = String(modes.selected);
  const hint = () => { $("#bo4Hint").textContent = modes.modes[+sel.value]?.hint || ""; };
  hint();
  sel.disabled = modes.overridden;
  if (modes.overridden) $("#bo4Hint").textContent = "Set by the GREYHOUND_BO4_WORLD_PROBE environment variable.";
  sel.addEventListener("change", () => { hint(); setSettings({ bo4capturemode: sel.value }); });
}

// ---------------------------------------------------------------- boot

function updatePreviewButton() {
  const row = rowAt(S.cursor), available = S.loaded && !S.loading && row && ["model", "image", "terrain"].includes(row.type);
  $("#btnPreview").disabled = !available;
  $("#menuPreview").disabled = !available;
  $("#btnPreview").title = available ? `Preview ${row.name}` : "Focus a model, image, or terrain to preview it";
}

// A scrolling gallery. Every asset has a slot in one tall grid and the scroll bar spans the whole list, but only the
// cards near the viewport exist (two spacer rows stand in for the rows above and below; padding would not do: a flex
// item cannot shrink below its own padding, so the grid would grow to the full list height instead of scrolling). One reusable WebGL renderer draws
// each decoded asset into a 2D card, then releases its geometry and textures; finished thumbnails are kept in a small
// cache so scrolling back does not render them again.
const Library = (() => {
  const BUFFER_ROWS = 2, CACHE_MAX = 240, MAX_CARDS = 160, VISUAL = ["model", "image", "terrain"], grid = $("#libraryGrid");
  let signature = "", cards = [], loading = null, waiting = false, frame = 0;
  let canvas = null, renderer = null;
  const cache = new Map(); // asset index -> finished thumbnail canvas (this view only)
  const spacer = () => { const el = document.createElement("div"); el.className = "library-spacer"; el.setAttribute("aria-hidden", "true"); return el; };
  const spacerTop = spacer(), spacerBottom = spacer();
  const active = () => !PREVIEW_WINDOW && S.loaded && !S.loading && Preview.isGrid();
  function metrics() {
    const style = getComputedStyle(grid);
    const columns = Math.max(1, style.gridTemplateColumns.split(" ").filter(Boolean).length);
    const gap = parseFloat(style.rowGap) || 0;
    const rowH = (parseFloat(style.getPropertyValue("--library-row")) || 196) + gap;
    return { columns, rowH, gap, rows: Math.ceil(S.view / columns) };
  }
  function visible() {
    const { columns, rowH, gap, rows } = metrics();
    const top = Math.max(0, Math.min(rows - 1, Math.floor(grid.scrollTop / rowH)));
    const bottom = Math.max(top, Math.min(rows - 1, Math.ceil((grid.scrollTop + grid.clientHeight) / rowH) - 1));
    return { columns, rowH, gap, rows, top, bottom };
  }
  function progress() {
    const rendered = cards.filter(c => c.state === "ready").length;
    const total = cards.filter(c => c.row && VISUAL.includes(c.row.type)).length;
    const errors = cards.filter(c => c.state === "error").length;
    $("#libraryProgress").textContent = S.busy ? "Previews paused during export" :
      `${rendered} of ${total} previews in view${loading ? " · Loading…" : ""}${errors ? ` · ${errors} unavailable` : ""} · Scroll to browse`;
  }
  function state(card, value, text = "") {
    card.state = value; card.el.dataset.state = value;
    const message = $(".library-card-message", card.el);
    message.textContent = text; message.classList.toggle("hidden", !text);
    const action = $("button", card.el);
    action.textContent = value === "error" ? "Retry" : "Inspect";
    action.disabled = value !== "error" && (!card.row || !VISUAL.includes(card.row.type));
  }
  function drop() {
    if (loading) { Preview.cancelPending(); loading = null; }
    renderer?.clear();
  }
  function reset(suspend = false) {
    waiting = suspend; signature = ""; loading = null; cards = []; cache.clear();
    grid.replaceChildren(); grid.scrollTop = 0; renderer?.clear();
  }
  function pause() {
    if (loading) { state(loading, "queued", "Waiting for preview…"); loading = null; }
    renderer?.clear();
  }
  function make(index) {
    const el = document.createElement("article"); el.className = "library-card"; el.dataset.i = index; el.tabIndex = 0;
    el.setAttribute("role", "group");
    el.innerHTML = `<div class="library-card-stage"><canvas aria-hidden="true"></canvas><span class="library-card-message">Loading asset…</span><span class="library-card-select" aria-hidden="true">✓</span></div><div class="library-card-caption"><div class="library-card-name">Loading…</div><div class="library-card-details"><span></span><button class="btn sm" disabled>Inspect</button></div></div>`;
    return { index, el, state: "waiting", row: null };
  }
  // Materialise the cards of the rows in view (plus a margin) and stand in for the rest with padding.
  function layout() {
    const { columns, rowH, gap, rows, top, bottom } = visible();
    const first = Math.max(0, top - BUFFER_ROWS), last = Math.min(rows - 1, bottom + BUFFER_ROWS);
    const start = S.view ? first * columns : 0, end = S.view ? Math.min(S.view, (last + 1) * columns, start + MAX_CARDS) : 0;
    const after = Math.max(0, rows - 1 - last);
    spacerTop.style.display = first ? "" : "none"; spacerTop.style.height = `${Math.max(0, first * rowH - gap)}px`;
    spacerBottom.style.display = after ? "" : "none"; spacerBottom.style.height = `${Math.max(0, after * rowH - gap)}px`;
    if (grid.firstChild !== spacerTop) grid.prepend(spacerTop);
    const keep = [];
    for (const card of cards) {
      if (card.index >= start && card.index < end) { keep.push(card); continue; }
      if (loading === card) drop();
      card.el.remove();
    }
    cards = keep;
    const have = new Set(cards.map(c => c.index));
    for (let index = start; index < end; index++) if (!have.has(index)) cards.push(make(index));
    cards.sort((a, b) => a.index - b.index);
    let previous = spacerTop;
    for (const card of cards) {
      if (card.el.parentNode !== grid || card.el.previousElementSibling !== previous) grid.insertBefore(card.el, previous.nextSibling);
      previous = card.el;
    }
    if (grid.lastChild !== spacerBottom) grid.append(spacerBottom);
    const from = Math.min(S.view, top * columns + 1), to = Math.min(S.view, (bottom + 1) * columns);
    $("#libraryRange").textContent = S.view ? `${fmt(from)}–${fmt(to)} of ${fmt(S.view)} ${S.type === "model" ? "models" : "assets"}` : "No results";
  }
  function refresh() {
    if (!active() || waiting) return;
    const key = `${S.gen}:${S.view}`;
    if (signature !== key) {
      Preview.cancelPending(); signature = key; loading = null; cards = []; cache.clear();
      grid.replaceChildren(); grid.scrollTop = 0;
      $("#libraryGridEmpty").classList.toggle("hidden", !!S.view);
      grid.classList.toggle("hidden", !S.view);
    }
    if (!grid.clientHeight && S.view) return; // not displayed yet: laid out when it is (ResizeObserver)
    layout();
    for (const card of cards) {
      card.el.classList.toggle("selected", isSel(card.index));
      if (card.state !== "waiting") {
        card.el.setAttribute("aria-label", `${card.row?.name || "Asset"}${isSel(card.index) ? ", selected" : ""}`);
        const row = rowAt(card.index);
        if (row) $(".library-card-details span", card.el).textContent = `${TYPES[row.type]?.one || row.type} · ${STATUS[row.status] || row.status}`;
        continue;
      }
      const row = rowAt(card.index);
      if (!row) { fetchPage(Math.floor(card.index / PAGE)); continue; }
      card.row = row;
      card.el.setAttribute("aria-label", row.name);
      $(".library-card-name", card.el).textContent = row.name;
      $(".library-card-name", card.el).title = row.name;
      $(".library-card-details span", card.el).textContent = `${TYPES[row.type]?.one || row.type} · ${STATUS[row.status] || row.status}`;
      $(".library-card-details span", card.el).title = row.details || "";
      $(".library-card-stage", card.el).classList.toggle("image", row.type === "image");
      const kept = cache.get(card.index);
      if (kept) {
        const target = $("canvas", card.el); target.width = kept.width; target.height = kept.height;
        target.getContext("2d").drawImage(kept, 0, 0);
        state(card, "ready");
      } else state(card, VISUAL.includes(row.type) ? "queued" : "unsupported",
        VISUAL.includes(row.type) ? "Waiting for preview…" : `${TYPES[row.type]?.one || row.type} · No visual preview`);
    }
    progress(); queueMicrotask(pump);
  }
  function pump() {
    if (!active() || waiting || S.busy || loading || Preview.detached()) return;
    // the cards actually in view first, top to bottom; then the margin rows
    const { columns, top, bottom } = visible();
    const queued = cards.filter(c => c.state === "queued");
    const card = queued.find(c => c.index >= top * columns && c.index < (bottom + 1) * columns) || queued[0];
    if (!card) return;
    loading = card; state(card, "loading", "Rendering…"); progress();
    Preview.thumbnail(card);
  }
  function finish(card, value, error) {
    if (loading !== card || !cards.includes(card)) return;
    try {
      if (error) throw error;
      if (!renderer) {
        canvas = document.createElement("canvas"); canvas.className = "library-thumbnail-renderer"; canvas.setAttribute("aria-hidden", "true"); document.body.append(canvas);
        renderer = new GreyhoundPreview.Renderer(canvas, e => { if (loading) Preview.thumbnailError(e); });
      }
      if (renderer.lost) throw Error("Graphics are recovering. Retry this preview.");
      renderer.load(value); renderer.draw();
      const target = $("canvas", card.el); target.width = canvas.width; target.height = canvas.height;
      target.getContext("2d").drawImage(canvas, 0, 0);
      const kept = document.createElement("canvas"); kept.width = canvas.width; kept.height = canvas.height;
      kept.getContext("2d").drawImage(canvas, 0, 0);
      cache.delete(card.index); cache.set(card.index, kept);
      while (cache.size > CACHE_MAX) cache.delete(cache.keys().next().value);
      state(card, "ready");
    } catch (e) { state(card, "error", e.message || "Preview unavailable"); }
    finally { renderer?.clear(); loading = null; progress(); queueMicrotask(pump); }
  }
  // Scroll just far enough for an asset's row to be in view (keyboard navigation).
  function reveal(index) {
    const { columns, rowH } = metrics();
    const y = Math.floor(index / columns) * rowH;
    if (y < grid.scrollTop) grid.scrollTop = y;
    else if (y + rowH > grid.scrollTop + grid.clientHeight) grid.scrollTop = y + rowH - grid.clientHeight;
    refresh();
  }
  function focus(index) {
    if (index === undefined) { const v = visible(); index = v.top * v.columns; }
    cards.find(c => c.index === index)?.el.focus();
  }
  function choose(card, event) { select(card.index, event.ctrlKey || event.metaKey, event.shiftKey, false); }
  // One refresh per frame while scrolling. The timer covers a window that is not painting (minimised, covered),
  // where animation frames do not fire.
  function schedule() {
    if (frame) return;
    frame = 1;
    const run = () => { if (!frame) return; frame = 0; refresh(); };
    requestAnimationFrame(run); setTimeout(run, 120);
  }
  grid.addEventListener("scroll", schedule, { passive: true });
  // (only a real change of the grid's box relays out: our own padding updates must not feed the observer)
  let boxW = 0, boxH = 0;
  if (window.ResizeObserver) new ResizeObserver(() => {
    const w = grid.offsetWidth, h = grid.offsetHeight;
    if (w === boxW && h === boxH) return;
    boxW = w; boxH = h; schedule();
  }).observe(grid);
  grid.addEventListener("click", e => {
    const card = cards.find(c => c.el === e.target.closest(".library-card"));
    if (!card) return;
    if (e.target.closest("button") && card.state === "error") {
      if (!card.row) { state(card, "waiting", "Loading asset…"); refresh(); return; }
      state(card, "queued", "Waiting for preview…"); pump(); return;
    }
    choose(card, e);
    if (e.target.closest("button")) Preview.request(true);
  });
  grid.addEventListener("dblclick", e => { if (e.target.closest(".library-card") && !e.target.closest("button")) Preview.request(true); });
  grid.addEventListener("keydown", e => {
    if (e.target.closest("button")) return;
    const card = cards.find(c => c.el === e.target.closest(".library-card"));
    if (!card) return;
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "a") { e.preventDefault(); selectAll(); return; }
    if (e.key === " " || e.key === "Enter") { e.preventDefault(); choose(card, e); if (e.key === "Enter") Preview.request(true); return; }
    const v = visible(), screen = Math.max(1, v.bottom - v.top) * v.columns;
    const offsets = { ArrowRight: 1, ArrowLeft: -1, ArrowDown: v.columns, ArrowUp: -v.columns, PageDown: screen, PageUp: -screen, Home: -S.view, End: S.view };
    if (!(e.key in offsets)) return;
    e.preventDefault(); const next = Math.max(0, Math.min(S.view - 1, card.index + offsets[e.key]));
    reveal(next); select(next, false, e.shiftKey, false); focus(next);
  });
  return { refresh, reset, pause, finish, focus,
    rowsFailed(p, error) { cards.filter(c => c.state === "waiting" && Math.floor(c.index / PAGE) === p).forEach(c => state(c, "error", error.message || "Could not read asset")); progress(); }
  };
})();

const Preview = (() => {
  let renderer = null, serial = 0, pending = null, retained = null, layout = "grid", share = .5, poppedOut = false, thumbnailTimer = 0;
  const workspace = $("#libraryWorkspace"), search = $("#search").closest(".search"), toolbar = $("#page-library>.toolbar");
  const message = (text, error = false) => {
    const el = $("#previewMessage"); el.classList.toggle("hidden", !text); el.classList.toggle("error", error);
    el.querySelector("span").textContent = text;
  };
  const error = e => {
    const card = pending?.card; pending = null; clearTimeout(thumbnailTimer); assembler.cancel();
    if (card) { Library.finish(card, null, e); return; }
    message(e.message, true); $("#previewInfo").textContent = "Preview unavailable";
  };
  const ensureRenderer = () => renderer || (renderer = new GreyhoundPreview.Renderer($("#previewCanvas"), error));
  const assembler = new GreyhoundPreview.Assembler(value => {
    if (pending?.card) {
      const card = pending.card; pending = null; clearTimeout(thumbnailTimer);
      Library.finish(card, value); return;
    }
    try {
      ensureRenderer().load(value);
      const m = value.meta; retained = { requestId: m.requestId, generation: m.generation }; pending = null;
      $("#previewName").textContent = m.name || "Asset preview"; $("#previewName").title = m.name || "";
      $("#previewStage").classList.toggle("image", m.kind === "image");
      $("#previewInfo").textContent = m.kind === "image" ? `${fmt(m.textures[0].width)} × ${fmt(m.textures[0].height)}${m.textures[0].firstSlice ? " · first slice" : ""}` :
        m.kind === "terrain" ? `${fmt(m.triangleCount)} triangles · coarse preview · ${m.sectorCount ? "BO4 layer colors" : "source color"}` :
        `${fmt(m.triangleCount ?? m.meshes.reduce((n, p) => n + p.indexCount / 3, 0))} triangles · LOD ${m.lod ?? 0} · ${fmt(m.missingTextures || 0)} missing textures`;
      $("#previewHint").textContent = m.kind === "image" ? "Drag to pan · Scroll to zoom · Checkerboard shows transparency" : "Drag to orbit · Shift-drag or right-drag to pan · Scroll to zoom";
      message("");
    } catch (e) { error(e); }
  }, error);
  const same = (a, b) => a && a.requestId === b.requestId && a.generation === b.generation;
  function clear() {
    pending = null; retained = null; clearTimeout(thumbnailTimer); assembler.cancel(); renderer?.clear(); Library.reset(true);
    $("#previewName").textContent = "Asset preview"; $("#previewInfo").textContent = "Preview loads automatically on selection.";
    $("#previewStage").classList.remove("image"); message("Select a model, image, or terrain to preview it.");
  }
  function cancelPending() {
    if (!pending) return;
    if (pending.card) Library.pause();
    pending = null; clearTimeout(thumbnailTimer); assembler.cancel(); Bridge.call("preview.cancel").catch(() => {});
    if (retained) message(""); else message("Select a model, image, or terrain to preview it.");
  }
  function setLayout(value, persist = true) {
    const next = ["grid", "list", "split", "viewer"].includes(value) ? value : "grid";
    if (next !== layout) { cancelPending(); Library.pause(); }
    layout = next;
    workspace.dataset.layout = layout;
    $$("[data-layout]", $("#layoutBar")).forEach(b => b.setAttribute("aria-pressed", String(b.dataset.layout === layout)));
    if (layout === "viewer") $("#viewerSearchSlot").append(search); else toolbar.prepend(search);
    $("#previewDivider").tabIndex = layout === "split" ? 0 : -1;
    if (layout === "grid" && !PREVIEW_WINDOW) {
      retained = null; renderer?.clear();
      if (poppedOut) Bridge.call("preview.dock").catch(error);
    }
    if (persist && !PREVIEW_WINDOW) setSettings({ previewlayout: layout }).catch(() => {});
    scheduleRender(); renderer?.schedule(); Library.refresh();
  }
  function setShare(value, persist = false) {
    share = GreyhoundPreview.clamp(Number.isFinite(value) ? value : .5, .2, .75);
    workspace.style.setProperty("--list-share", `${share * 100}%`);
    $("#previewDivider").setAttribute("aria-valuenow", String(Math.round(share * 100)));
    if (persist && !PREVIEW_WINDOW) setSettings({ previewdivider: String(share) }).catch(() => {});
    scheduleRender(); renderer?.schedule();
  }
  async function request(inspect = false) {
    if (!S.loaded || S.loading || PREVIEW_WINDOW || S.cursor < 0) return;
    if (layout === "grid" && !inspect) return;
    const row = rowAt(S.cursor);
    // Keyboard navigation or a click can focus a row before its page arrives.
    if (!row) { fetchPage(Math.floor(S.cursor / PAGE)); return; }
    if (!["model", "image", "terrain"].includes(row.type)) return;
    cancelPending(); if (layout === "grid") setLayout("viewer"); else if (layout === "list") setLayout("split");
    const key = { requestId: ++serial, generation: S.hostGeneration }; pending = key; assembler.expect(key.requestId, key.generation);
    message(`Loading ${row.name}…`); $("#previewInfo").textContent = "Reading preview…";
    try { const result = await Bridge.call("preview.request", { ...key, index: S.cursor }); if (same(pending, key) && result?.status !== "loading") error(Error(result.message || (result?.status === "stale" ? "The asset list changed. Choose Preview again." : "This asset is not available for preview."))); }
    catch (e) { if (same(pending, key)) error(e); }
  }
  async function thumbnail(card) {
    if (layout !== "grid" || poppedOut || PREVIEW_WINDOW) return;
    cancelPending(); retained = null;
    const key = { requestId: ++serial, generation: S.hostGeneration };
    pending = { ...key, card }; assembler.expect(key.requestId, key.generation);
    thumbnailTimer = setTimeout(() => {
      if (!same(pending, key)) return;
      Bridge.call("preview.cancel").catch(() => {}); error(Error("Preview timed out. Retry this asset."));
    }, 60000);
    try {
      const result = await Bridge.call("preview.request", { ...key, index: card.index });
      if (same(pending, key) && result?.status !== "loading") error(Error(result?.message || "Preview unavailable. Retry this asset."));
    } catch (e) { if (same(pending, key)) error(e); }
  }
  function begin(meta) {
    if (!same(pending, meta) && !same(retained, meta)) return false;
    assembler.expect(meta.requestId, meta.generation); assembler.accept("begin", meta); return true;
  }
  Bridge.on("preview.status", data => {
    if (data.status === "cleared") { clear(); return; }
    if (PREVIEW_WINDOW && data.status === "loading" && data.generation >= S.hostGeneration) { pending = data; assembler.expect(data.requestId, data.generation); }
    if (!same(pending, data)) return;
    if (data.status === "loading" && !pending.card) message(data.message || `Loading ${data.name || "preview"}…`);
    if (data.status === "error") error(Error(data.message || data.error || "Preview unavailable"));
    if (data.status === "cancelled") {
      if (pending?.card) { error(Error("Preview interrupted. Retry after the current job.")); return; }
      pending = null; assembler.cancel(); message(retained ? "" : "Select a model, image, or terrain to preview it.");
    }
  });
  Bridge.on("preview.begin", begin);
  Bridge.on("preview.chunk", d => assembler.accept("chunk", d));
  Bridge.on("preview.end", d => assembler.accept("end", d));
  Bridge.on("preview.dockState", d => {
    poppedOut = !!d.poppedOut;
    // A newer asset may have completed entirely in the separate window.
    if (d.retained && (PREVIEW_WINDOW || layout !== "grid")) retained = d.retained;
    if (poppedOut && !PREVIEW_WINDOW) renderer?.clear();
    $("#previewDetached").classList.toggle("hidden", PREVIEW_WINDOW || !poppedOut);
    $("#previewPopout").textContent = PREVIEW_WINDOW || poppedOut ? "Dock" : "Pop out";
    renderer?.schedule();
    Library.refresh();
  });
  if (Bridge.webview) Bridge.webview.addEventListener("sharedbufferreceived", e => {
    let buffer;
    try {
      const extra = typeof e.additionalData === "string" ? JSON.parse(e.additionalData) : e.additionalData;
      if (extra?.type !== "preview") return;
      const m = extra.manifest; buffer = e.getBuffer();
      if (same(pending, m) || same(retained, m)) { assembler.expect(m.requestId, m.generation); assembler.shared(m, buffer); }
    } catch (e) { error(e); }
    finally { if (buffer) Bridge.webview.releaseBuffer(buffer); }
  });
  $$("#layoutBar [data-layout]").forEach(b => b.addEventListener("click", () => setLayout(b.dataset.layout)));
  const divider = $("#previewDivider"); let dragging = false;
  divider.addEventListener("pointerdown", e => { if (layout !== "split") return; dragging = true; divider.setPointerCapture(e.pointerId); e.preventDefault(); });
  divider.addEventListener("pointermove", e => { if (!dragging) return; const r = workspace.getBoundingClientRect(); setShare((S.settings.uipreviewside === "left" ? r.right - e.clientX : e.clientX - r.left) / Math.max(1, r.width - 12)); });
  divider.addEventListener("pointerup", () => { if (dragging) { dragging = false; setShare(share, true); } });
  divider.addEventListener("pointercancel", () => { dragging = false; });
  divider.addEventListener("keydown", e => { if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) return; e.preventDefault(); setShare(e.key === "Home" ? .2 : e.key === "End" ? .75 : share + (e.key === "ArrowRight" ? .025 : -.025) * (S.settings.uipreviewside === "left" ? -1 : 1), true); });
  $("#previewFit").addEventListener("click", () => renderer?.fit());
  $("#previewLibrary").addEventListener("click", () => setLayout("grid"));
  $("#previewCanvas").addEventListener("previewrestore", () => Bridge.call("preview.ready").catch(error));
  $("#previewZoomIn").addEventListener("click", () => renderer?.zoom(1.25));
  $("#previewZoomOut").addEventListener("click", () => renderer?.zoom(.8));
  $("#previewPopout").addEventListener("click", () => Bridge.call(PREVIEW_WINDOW || poppedOut ? "preview.dock" : "preview.popout").catch(error));
  $("#previewDock").addEventListener("click", () => Bridge.call("preview.dock").catch(error));
  return { request, thumbnail, thumbnailError: error, cancelPending, clear, setLayout, setShare,
    isGrid: () => layout === "grid", detached: () => poppedOut,
    restore() { setLayout(S.settings.previewlayout || "grid", false); setShare(Number(S.settings.previewdivider ?? .5)); }
  };
})();

(async function boot() {
  renderSettings();
  // (2026-12-21) the plugins' own settings (plugin.json app_settings) are declared together with Greyhound's; Greyhound's defaults win
  let plugins = [];
  try { plugins = await Bridge.call("plugins.list"); } catch (e) { plugins = []; }
  const init = await run("app.init", { defaults: { ...Object.assign({}, ...plugins.map(pluginAppSettings)), ...settingDefaults() } });
  $("#ver").textContent = init.version;
  S.settings = init.settings;
  settingsLoaded();
  if (!PREVIEW_WINDOW && S.settings.previewlibraryversion !== "1") {
    await setSettings({ previewlayout: "grid", previewlibraryversion: "1" });
  }
  refreshSettingsUI();
  Preview.restore();
  applyState(init.state);
  if (!PREVIEW_WINDOW) loadBo4Modes().catch(() => { });
  Bridge.call("app.ready").catch(() => { });
  Bridge.call("preview.ready").catch(() => { });
})();
