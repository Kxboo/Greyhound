// Stand-in for the C++ host when the UI is opened in a normal browser, so the
// design can be previewed and tested without a game. Inert inside WebView2.
(function () {
  "use strict";
  if (window.chrome && window.chrome.webview) return;

  const listeners = [];
  const emit = (name, data) => setTimeout(() => listeners.forEach(fn => fn({ data: { type: "event", name, data } })), 0);
  const reply = (id, result, error) => setTimeout(() => listeners.forEach(fn => fn({ data: { type: "reply", id, ok: !error, result, error } })), 8);

  let saved = {}; try { saved = JSON.parse(localStorage.getItem("greyhound-mock-settings") || "{}"); } catch (_) {}
  const settings = { exportroot: "", ...saved };
  const appDir = "C:\\Tools\\Greyhound";
  const exportRoot = () => settings.exportroot || appDir + "\\exported_files";

  // deterministic fake asset table
  const words = ["veh", "wpn", "p8", "p9", "fxanim", "ch", "mp", "zm", "t9", "c_t9", "env", "foliage", "rock", "tree", "wall", "door", "crate", "barrel", "fence", "lamp", "sign", "car", "truck", "debris", "concrete", "metal", "wood", "brick", "pipe", "cable", "roof", "window"];
  let seed = 7;
  const rnd = n => { // mulberry32
    seed = (seed + 0x6D2B79F5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return (((t ^ (t >>> 14)) >>> 0) % n);
  };
  const TYPES = ["model", "model", "model", "anim", "image", "image", "material", "sound", "rawfile"];
  const assets = [];
  for (let i = 0; i < 48213; i++) {
    const type = TYPES[rnd(TYPES.length)];
    const hashed = rnd(9) === 0;
    const name = hashed ? `xmodel_${(rnd(0x7fffffff) * 7919).toString(16)}` :
      [words[rnd(words.length)], words[rnd(words.length)], words[rnd(words.length)], String(rnd(40)).padStart(2, "0")].join("_");
    const status = rnd(30) === 0 ? "placeholder" : "loaded";
    let details = "";
    if (type === "model") details = `Bones: ${rnd(120)}, LODs: ${1 + rnd(5)}`;
    if (type === "anim") details = `Framerate: 30.00, Frames: ${rnd(300)}, Bones: ${rnd(90)}`;
    if (type === "image") { const s = 1 << (7 + rnd(6)); details = `Width: ${s}, Height: ${s}`; }
    if (type === "material") details = `Images: ${1 + rnd(9)}`;
    if (type === "sound") details = `${rnd(9)}s`;
    if (type === "rawfile") details = `Size: 0x${rnd(0xfffff).toString(16)}`;
    assets.push({ name, type, status, details });
  }
  let loaded = false;
  let view = [];
  let job = null;
  let generation = 1, previewToken = 0, retainedPreview = null, popup = null, transfer = 0;
  const calls = [];
  const child = new URLSearchParams(location.search).get("previewWindow") === "1";
  function emitPreview(name, data) {
    if (popup && !popup.closed && popup.GreyhoundMock) popup.GreyhoundMock.receive(name, data);
    else emit(name, data);
  }
  function replayPreview() {
    if (!retainedPreview) return;
    const { meta, buffer } = retainedPreview, transferId = ++transfer;
    emitPreview("preview.begin", { ...meta, transferId });
    const bytes = new Uint8Array(buffer);
    for (let offset = 0; offset < bytes.length; offset += 48 * 1024) {
      const part = bytes.subarray(offset, offset + 48 * 1024);
      emitPreview("preview.chunk", { requestId: meta.requestId, generation: meta.generation, transferId, offset, data: btoa(String.fromCharCode(...part)) });
    }
    emitPreview("preview.end", { requestId: meta.requestId, generation: meta.generation, transferId });
  }
  function clearPreview() { previewToken++; retainedPreview = null; emit("preview.status", { status: "cleared" }); if (popup?.GreyhoundMock) popup.GreyhoundMock.receive("preview.status", { status: "cleared" }); }
  function dockPreview() {
    if (popup && !popup.closed) popup.close(); popup = null;
    emit("preview.dockState", { poppedOut: false, retained: retainedPreview ? { requestId: retainedPreview.meta.requestId, generation: retainedPreview.meta.generation } : null }); replayPreview(); return true;
  }
  // Three independently bound pieces: duplicate material names intentionally
  // reference different color images, and the last piece has a missing image.
  function fixture(row, key) {
    const width = 64, height = 64, model = row.type === "model", meshes = [];
    const geometryBytes = model ? 3 * (4 * 36 + 6 * 4) : 0;
    const buffer = new ArrayBuffer(geometryBytes + (model ? 2 : 1) * width * height * 4), bytes = new Uint8Array(buffer), floats = new Float32Array(buffer);
    if (model) for (let piece = 0; piece < 3; piece++) {
      const vertexOffset = piece * 168, indexOffset = vertexOffset + 144, x = (piece - 1) * 1.8;
      [[x-.8,0,-.8,0,1],[x+.8,0,-.8,1,1],[x+.8,0,.8,1,0],[x-.8,0,.8,0,0]].forEach((v, i) => {
        floats.set([v[0],v[1],v[2],0,-1,0,v[3],v[4]], vertexOffset / 4 + i * 9);
        bytes.set([255,255,255,255], vertexOffset + i * 36 + 32);
      });
      new Uint32Array(buffer, indexOffset, 6).set([0,1,2,0,2,3]);
      meshes.push({ vertexOffset, vertexCount: 4, indexOffset, indexCount: 6, texture: piece < 2 ? piece : -1, materialName: "duplicate_name", sourceSubmesh: piece });
    }
    const textures = Array.from({ length: model ? 2 : 1 }, (_, t) => {
      const offset = geometryBytes + t * width * height * 4;
      for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) {
        const checker = ((x >> 3) + (y >> 3)) % 2 ? .6 : 1;
        bytes.set([Math.round((t ? 65 : 238) * checker), Math.round((t ? 178 : 137) * checker), Math.round((t ? 238 : 87) * checker), !model && Math.hypot(x-32,y-32)>29 ? 0 : 255], offset + (y * width + x) * 4);
      }
      return { offset, width, height, byteLength: width * height * 4, hasAlpha: !model, name: "color_" + t };
    });
    return { meta: { ...key, kind: row.type, name: row.name, byteLength: buffer.byteLength, vertexStride: 36, meshes, textures, lod: 0, missingTextures: model ? 1 : 0, vertexCount: 12, triangleCount: 6 }, buffer };
  }

  function counts() {
    const c = {};
    assets.forEach(a => c[a.type] = (c[a.type] || 0) + 1);
    return c;
  }
  function state(extra = {}) {
    return {
      loaded, generation, loading: false, busy: !!job, exportRoot: exportRoot(),
      game: loaded ? { id: "black_ops_cw", name: "Black Ops Cold War", path: "C:\\Games\\Call of Duty\\BlackOpsColdWar.exe", icon: "" } : null,
      total: loaded ? assets.length : 0, typeCounts: loaded ? counts() : {}, ...extra,
    };
  }

  function runJob(title, total, doneText) {
    let p = 0;
    job = { title };
    emit("state", state());
    const tick = setInterval(() => {
      p += 7;
      if (p >= 100 || !job) {
        clearInterval(tick);
        const cancelled = !job;
        job = null;
        emit("job", { title, state: cancelled ? "cancelled" : "done", status: cancelled ? "Stopped." : doneText, progress: 100, path: exportRoot() + "\\black_ops_cw" });
        emit("state", state());
        return;
      }
      emit("job", { title, state: "running", status: `Exporting ${Math.round(p * total / 100)} of ${total}…`, progress: p, cancellable: true });
    }, 180);
  }

  const handlers = {
    "app.init": a => { Object.keys(a.defaults).forEach(k => { if (!(k in settings)) settings[k] = a.defaults[k]; }); return { version: "v2.0 preview", settings: { ...settings }, state: state() }; },
    "app.ready": () => true,
    "app.theme": () => true,
    "app.exportRoot": () => ({ path: exportRoot() }),
    "app.about": () => ({ text: "Greyhound v2.0 (browser preview)\n\nThis is the mock host; no game is attached." }),
    "settings.set": a => { Object.assign(settings, a.values); localStorage.setItem("greyhound-mock-settings", JSON.stringify(settings)); return true; },
    "game.load": () => {
      emit("state", { ...state(), loading: true, loadingText: "Reading Black Ops Cold War asset pools…" });
      clearPreview();
      setTimeout(() => { loaded = true; generation++; view = assets.map((_, i) => i); emit("state", state({ reset: true })); }, 900);
      return true;
    },
    "game.loadFile": () => { emit("toast", { text: "File dialog opens here in the app" }); return true; },
    "offline.maps": () => ({ ok: true, install: "D:\\Games\\Call of Duty Black Ops 4", message: "", maps: { zm: ["zm_red", "zm_white", "zm_zodt8"], mp: ["mp_urban"], wz: ["wz_escape"] },
      names: { zm_red: "Ancient Evil", zm_white: "Alpha Omega", zm_zodt8: "Voyage of Despair" } }),
    "offline.chooseInstall": () => { emit("toast", { text: "Folder dialog opens here in the app" }); return false; },
    "offline.load": a => {
      emit("state", { ...state(), loading: true, loadingText: `Reading ${a.map} from the Black Ops 4 files (about a minute)…` });
      clearPreview();
      setTimeout(() => {
        loaded = true; generation++; view = assets.map((_, i) => i);
        const st = state({ reset: true });
        st.game = { ...st.game, id: "black_ops_4", name: "Black Ops 4: " + a.map + " (offline)",
          offline: { map: a.map, title: a.map, seconds: 58, models: view.length, placements: 31974, rigged: 12, zones: [{ zone: a.map, why: "the map" }, { zone: "zm_common", why: "needed by " + a.map }] } };
        emit("state", st);
      }, 900);
      return true;
    },
    "game.clear": () => { clearPreview(); generation++; loaded = false; view = []; emit("state", state({ reset: true })); return true; },
    "assets.query": a => {
      clearPreview(); generation++;
      const terms = (a.text || "").toLowerCase().split(",").map(s => s.trim()).filter(s => s && !s.includes(":"));
      view = [];
      assets.forEach((x, i) => {
        if (a.type !== "all" && x.type !== a.type) return;
        if (terms.length && !terms.some(t => t.startsWith("!") ? !x.name.includes(t.slice(1)) : x.name.includes(t))) return;
        view.push(i);
      });
      if (a.sort) view.sort((p, q) => (assets[p][a.sort] || "").localeCompare(assets[q][a.sort] || "") * (a.desc ? -1 : 1));
      return { count: view.length, generation };
    },
    "assets.rows": a => view.slice(a.start, a.start + a.count).map(i => assets[i]),
    "assets.copyNames": a => a.all ? view.length : a.indices.length,
    "preview.request": a => {
      if (!loaded || a.generation !== generation) throw Error("The asset list changed. Choose Preview again.");
      const row = assets[view[a.index]]; if (!row || !["model", "image"].includes(row.type)) throw Error("Choose a model or image.");
      const token = ++previewToken, key = { requestId: a.requestId, generation };
      emitPreview("preview.status", { ...key, status: "loading", name: row.name });
      setTimeout(() => { if (token !== previewToken || !loaded) return; retainedPreview = fixture(row, key); replayPreview(); }, 220);
      return { ...key, status: "loading" };
    },
    "preview.cancel": () => { previewToken++; return true; },
    "preview.ready": () => { if (child && opener?.GreyhoundMock) opener.GreyhoundMock.connect(window); else replayPreview(); return true; },
    "preview.popout": () => {
      if (popup && !popup.closed) { popup.focus(); return true; }
      popup = window.open(location.pathname + "?previewWindow=1", "greyhound-preview", "width=920,height=720,resizable=yes");
      if (!popup) throw Error("The browser blocked the preview window.");
      emit("preview.dockState", { poppedOut: true });
      const watch = setInterval(() => { if (!popup || popup.closed) { clearInterval(watch); if (popup) dockPreview(); } }, 150);
      return true;
    },
    "preview.dock": () => child && opener?.GreyhoundMock ? opener.GreyhoundMock.dock() : dockPreview(),
    "export.selection": a => {
      const n = a.all ? view.length : a.indices.length;
      runJob(n === 1 ? "Exporting 1 asset" : `Exporting ${n.toLocaleString()} assets`, n, `Exported ${n} assets.`);
      return true;
    },
    "job.cancel": () => { job = null; return true; },
    "dialog.folder": () => "D:\\greyhound_exports",
    "shell.openExportRoot": () => { emit("toast", { text: "Opens " + exportRoot() }); return true; },
    "shell.openPath": a => { emit("toast", { text: "Opens " + a.path }); return true; },
    "shell.url": () => true,
    "plugins.list": () => [{ id: "cold-war-mapkit", name: "Cold War Map Kit", version: "0.1.0", description: "Caches a Cold War map's models, terrain and collision (no images) for a fast viewer.", games: ["black_ops_cw"], runtime: "python", valid: true, error: "", folder: "C:\Tools\Greyhound\plugins\cold-war-mapkit", menu: { label: "Map Kit...", command: "serve" }, commands: [{ name: "serve", description: "", args: ["serve"], detached: true }, { name: "offline", description: "Prepare Cold War maps for offline use.", args: ["offline"], detached: true }, { name: "export-bo3", description: "", args: ["export-bo3"], detached: true }, { name: "open-exports", description: "", args: ["open-exports"], detached: true }, { name: "doctor", description: "", args: ["doctor"], detached: false }],
        provides: ["greyhound.server"], notes: [], also_found: [],
        // (2026-12-21) the Map Kit brings its own Map export side and offline card (its ui\ files) and declares the settings it keeps
        manifest: { cards: [{ where: "map-export", label: "Cold War", card: "ui/export_card.js", style: "ui/export_card.css" }, { where: "plugins", card: "ui/offline_card.js" }],
          app_settings: { cwinstallroot: "", cwofflinetoolkit: "", cwbo3exportkind: "", cwbo3mapname: "", cwbo3mapnamefor: "", cwbo3dest: "", cwbo3work: "", cwbo3resumefolder: "", cwbo3experimental: "", cwbo3template: "", cwbo3pkgaction: "", cwbo3pkgfolder: "", cwbo3pkgpart: "", cwbo3pkgmap: "", cwbo3pkginto: "", cwofflinemaps: "all", cwbo3skywidth: "2048", cwbo3playarea: "auto" } } },
      { id: "greyhound-updater", name: "Greyhound Updater", version: "0.1.0", description: "Diagnostics > Check for updates: the newest Greyhound release on GitHub.", games: [], runtime: "python", valid: true, error: "", folder: "C:\\Tools\\Greyhound\\plugins\\greyhound-updater",
        commands: [{ name: "update-check", description: "", args: ["update-check"], detached: false }, { name: "update", description: "", args: ["update"], detached: true }, { name: "doctor", description: "", args: ["doctor"], detached: false }], provides: ["greyhound.update"], notes: [], also_found: [] }, { id: "mock-two-games", name: "Mock plugin for two games", version: "0.0.1", description: "Only in this mock page: shows the game filter.", games: ["black_ops_4", "black_ops_cw"], runtime: "python", valid: true, error: "", folder: "plugins/mock-two-games", commands: [] }],
    // (2026-12-17) plugin pages: the card file is fetched from a "plugins" folder beside this page's folder (window.GREYHOUND_MOCK_PLUGINS overrides)
    "plugins.file": a => fetch(new URL((window.GREYHOUND_MOCK_PLUGINS || "../plugins/") + a.id + "/" + a.path, location.href)).then(r => r.ok ? r.text().then(text => ({ ok: true, text })) : { ok: false, message: "HTTP " + r.status }),
    "plugins.settings": a => { const k = "greyhound-mock-plugin-" + a.id; let v = {}; try { v = JSON.parse(localStorage.getItem(k) || "{}"); } catch (_) {} if (a.values) { Object.assign(v, a.values); localStorage.setItem(k, JSON.stringify(v)); } return { ok: true, values: v }; },
    // (2026-12-21) a doctor answer: what the Check button on a plugin card shows
    "plugins.query": a => a.command === "whats-new" ? { ok: true, result: { ok: true, page: "https://kxboo.github.io/Greyhound/" } }
      // (2026-12-21) Check for updates: window.GREYHOUND_MOCK_UPDATE overrides any field (e.g. { newer: false } = up to date)
      : a.command === "update-check" ? { ok: true, result: Object.assign({ ok: true, current: "Greyhound-cw-bo3-20261213-night", can_update: true, newer: true, latest: "Greyhound-cw-bo3-20261221-f", size_mb: 149, notes: "", message: "", page: "https://kxboo.github.io/Greyhound/", last: null }, window.GREYHOUND_MOCK_UPDATE || {}) }
      : a.command === "doctor" ? { ok: true, result: { schema: "greyhound-plugin-doctor-v1", ok: false, rows: [
        { name: "numpy", ok: true, detail: "2.1.3", fix: "" }, { name: "cold-war-bo3-materials", ok: true, detail: "0.4.0", fix: "" },
        { name: "bin\\cw_view.exe", ok: false, detail: "not found", fix: "Extract the release zip again (a source checkout: cargo build --release in viewer)" }] } }
      : ({ ok: true, result: { game_running: true, map_id: "cw_1139c7bf798a62b4", label: "map 1139c7bf", default_name: "mp_map_1139c7bf",
      map_templates: {"bo3": "C:\\Games\\Call of Duty Black Ops III", "templates": [{"name": "MP Mod Level", "kind": "mp", "default": true, "entities": 11, "extra_files": 0, "about": "the game's own; its starting map holds 11 entities"}, {"name": "ZM Mod Level", "kind": "zm", "default": true, "entities": 33, "extra_files": 0, "lighting": {"start_state": 2, "later_states": [], "read_from": "Black Ops III's shared zm_usermap.gsc"}, "about": "the game's own; its starting map holds 33 entities; starts in lighting State 2"}, {"name": "ZM Advanced Level", "kind": "zm", "default": false, "entities": 754, "extra_files": 5, "lighting": {"start_state": 1, "later_states": [3], "read_from": "its own zm_usermap.gsc"}, "about": "from a template pack on this PC: whoever installs the package needs it too, or gets ZM Mod Level; its starting map holds 754 entities (a whole example level: the Cold War map is placed into it); brings 5 more file(s) (sounds, music ...); starts in lighting State 1; its script switches to State 3 later"}, {"name": "ZM Basic Level", "kind": "zm", "default": false, "entities": 38, "extra_files": 3, "lighting": {"start_state": 2, "later_states": [3], "read_from": "its own zm_usermap.gsc"}, "about": "from a template pack on this PC: whoever installs the package needs it too, or gets ZM Mod Level; its starting map holds 38 entities; brings 3 more file(s) (sounds, music ...); starts in lighting State 2; its script switches to State 3 later"}], "default": {"zm": "ZM Mod Level", "mp": "MP Mod Level"}},          // (2026-12-05) the Map template row: as read on the PC it was made on (bo3 path made up)
      unfinished: { folder: "D:\\exports\\map_kit\\exports\\map_1139c7bf\\20261126_063340_bo3_map", name: "mp_gameshow", parts_made: ["models"], parts_left: ["world", "splines", "terrain"] },
      exports: [{ map: "map_1139c7bf", name: "mp_gameshow", kind: "map", state: "partly done", parts_made: ["models"], parts_left: ["world", "splines", "terrain"], folder: "D:\\exports\\map_kit\\exports\\map_1139c7bf\\20261126_063340_bo3_map", package: "", this_map: true, installed: "no package" },
                { map: "ubahn", name: "zm_ubahn", kind: "map", state: "done", parts_made: ["models", "world", "splines", "terrain"], parts_left: [], folder: "D:\\exports\\map_kit\\exports\\ubahn\\20261125_bo3_map", package: "D:\\exports\\map_kit\\exports\\ubahn\\20261125_bo3_map\\zm_ubahn_bo3_package", this_map: false, installed: "installed", collision: true },
                { map: "map_74e4b466", name: "mp_nuketown_cw", kind: "map", state: "done", parts_made: ["models", "world", "splines", "terrain"], parts_left: [], folder: "D:\\exports\\map_kit\\exports\\map_74e4b466\\20261203_bo3_map", package: "D:\\exports\\map_kit\\exports\\map_74e4b466\\20261203_bo3_map\\mp_nuketown_cw_bo3_package", this_map: false, installed: "not installed" },
                // (2026-12-21) installed in Black Ops III, its package folder gone (an old Greyhound folder deleted): only Inject world, by name
                { map: "", name: "mp_hijacked_rm", kind: "map", state: "done", parts_made: [], parts_left: [], folder: "C:\\Games\\Call of Duty Black Ops III\\map_source\\_prefabs\\cold_war\\mp_hijacked_rm\\world", package: "", this_map: false, installed: "installed", no_package: true, collision: false },
                // (2026-12-21) a Cold War map installed INTO a map of the user's own, package gone (found from that map's .map)
                { map: "", name: "mp_raid", into: "zm_mine", kind: "map", state: "done", parts_made: [], parts_left: [], folder: "C:\\Games\\Call of Duty Black Ops III\\map_source\\_prefabs\\cold_war\\mp_raid\\world", package: "", this_map: false, installed: "installed", no_package: true, collision: false }] } }),
    "plugins.run": a => { emit("toast", { text: "Would run plugin " + a.id + " " + a.command }); return { ok: true, message: "" }; },
    "tools.run": a => { runJob({ placements: "Placements", brushes: "Radiant brushes" }[a.tool] || a.tool, 40, "Saved to placements\\run_01"); return true; },
    "tools.bo4Modes": () => ({ selected: 0, overridden: false, modes: [{ label: "Off", hint: "Pick a capture mode." }, { label: "World probe", hint: "Captures world headers." }] }),
    "names.download": () => { settings.salukinamefolder = "C:\\Users\\you\\AppData\\Local\\Greyhound\\cod-name-db\\2026-09-20"; settings.salukiautoupdate = "true"; emit("settings", { ...settings }); return true; },
    "names.folder": () => true,
    "names.disable": () => { settings.salukinamefolder = ""; settings.salukiautoupdate = "false"; emit("settings", { ...settings }); return true; },
    "ask.answer": () => true,
  };

  window.GreyhoundMock = {
    calls,
    receive: emit,
    connect(win) { popup = win; popup.GreyhoundMock.receive("preview.dockState", { poppedOut: true, retained: retainedPreview ? { requestId: retainedPreview.meta.requestId, generation: retainedPreview.meta.generation } : null }); replayPreview(); },
    dock: dockPreview,
    addEventListener: (_, fn) => listeners.push(fn),
    postMessage(msg) {
      calls.push({ cmd: msg.cmd, args: msg.args });
      const h = handlers[msg.cmd];
      if (!h) return reply(msg.id, null, "Mock has no handler for " + msg.cmd);
      try { Promise.resolve(h(msg.args || {})).then(v => reply(msg.id, v), e => reply(msg.id, null, e.message)); } catch (e) { reply(msg.id, null, e.message); }
    },
    dropFiles(files) { emit("toast", { text: "Would open " + files[0].name }); },
  };
})();
