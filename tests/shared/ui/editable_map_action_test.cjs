"use strict";
// Runs the real bridge, action listeners and gating in Node; no UI/game launch.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const root = path.resolve(__dirname, "../../../src/WraithXCOD/WraithXCOD/ui");
const source = fs.readFileSync(path.join(root, "app.js"), "utf8");
const html = fs.readFileSync(path.join(root, "index.html"), "utf8");
const nodes = new Map();
function element(dataset = {}) {
  const classes = new Set();
  return {
    dataset, disabled: false, hidden: false, open: false, textContent: "", title: "",
    listeners: {}, style: {}, firstElementChild: { style: {} },
    classList: { add(c) { classes.add(c); }, contains(c) { return classes.has(c); }, toggle(c, on) { on ? classes.add(c) : classes.delete(c); } },
    addEventListener(name, fn) { this.listeners[name] = fn; },
    click() { if (!this.disabled) return this.listeners.click(); },
  };
}
for (const [, id] of html.matchAll(/\bid="([^"]+)"/g)) nodes.set(id, element());
// This path display is normally created by renderSettings(), outside this fixture.
nodes.set("exportRootPath", element());
const tools = [...html.matchAll(/<button\b[^>]*\bdata-tool="([^"]+)"[^>]*>/g)].map(([tag, tool]) => element({ tool, ...(tag.includes('data-profile=') ? { profile: /data-profile="([^"]+)"/.exec(tag)[1] } : {}) }));
const notes = [...html.matchAll(/<div class="foot"><button\b([^>]*data-tool="([^"]+)"[^>]*)>(?:(?!<\/div>)[\s\S])*?<span class="note" data-need="([^"]+)"/g)].map(([, attrs, tool, need]) => {
  const button = tools.find(b => b.dataset.tool === tool && !!b.dataset.profile === attrs.includes("data-profile="));
  const note = element({ need }); note.parentElement = { querySelector: () => button }; return note;
});
const summary = element();
function $(selector) {
  if (selector === "summary") return summary;
  assert(selector.startsWith("#"), selector);
  assert(nodes.has(selector.slice(1)), selector);
  return nodes.get(selector.slice(1));
}
function $$(selector) {
  if (selector === "[data-tool]") return tools;
  if (selector === "[data-need]") return notes;
  if (selector === "#exportRootPath, #mapExportRootPath") return [$("#exportRootPath"), $("#mapExportRootPath")];
  if (selector.includes('data-tool="verifyRuntime"')) return tools.filter(b => selector.includes(`[data-tool="${b.dataset.tool}"]`));
  if (selector.startsWith('.nav button')) return [];          // (2026-12-14) the plugins code's nav hook: no nav in this fixture
  throw new Error(`Unexpected selector: ${selector}`);
}
const requests = [], writes = [], toasts = [];
let receive, failTool = false, picked = "D:\\exports";
const S = { loaded: false, game: null, busy: false, exportRoot: "C:\\exports", settings: { cwradiantbrushes: "false", cwradianttypes: "false", cwradiantvolumes: "false", cwmodeltriangles: "true", cwnonstaticplacements: "false", export_castmdl: "false", export_xmbin: "true" } };
const originalSettings = { ...S.settings };
const host = {
  addEventListener(name, fn) { receive = fn; },
  postMessage(message) {
    requests.push(JSON.parse(JSON.stringify(message)));
    const result = message.cmd === "dialog.folder" ? picked : message.cmd === "app.exportRoot" ? { path: S.settings.exportroot } : { accepted: true };
    queueMicrotask(() => receive({ data: { type: "reply", id: message.id, ok: !(failTool && message.cmd === "tools.run"), result, error: "Export rejected" } }));
  },
};
const context = vm.createContext({ $, $$, S, window: { GreyhoundMock: host }, GAMES_CW: ["black_ops_cw"], GAMES_BO4: ["black_ops_4"], toast: (...v) => toasts.push(v), setSettings: async changes => { writes.push(changes); Object.assign(S.settings, changes); } });
function section(start, end) { return source.slice(source.indexOf(start), source.indexOf(end, source.indexOf(start))); }
vm.runInContext(section("const Bridge =", "// ---------------------------------------------------------------- constants"), context);
vm.runInContext(section("function setExportRoot(p)", "// drag & drop"), context);
vm.runInContext(section('// ---------------------------------------------------------------- map tools + diagnostics gating', '// ---------------------------------------------------------------- settings'), context);
vm.runInContext(section('let jobShown = false;', '$("#jobCancel").addEventListener'), context);
const editable = tools.find(b => b.dataset.profile), raw = tools.find(b => b.dataset.tool === "brushes" && !b.dataset.profile);
function state(id, extra = {}) {
  Object.assign(S, { loaded: !!id, game: id ? { id, name: id } : null, busy: false }, extra);
  vm.runInContext("updateGates()", context);
}
function lastArgs() { return requests.at(-1).args; }
(async () => {
  assert(html.indexOf('data-profile="bo3_editable"') < html.indexOf('id="mapAdvanced"'));
  assert(html.indexOf('data-group="brushes"') > html.indexOf('id="mapAdvanced"'));
  assert.match(html, /<details class="map-advanced" id="mapAdvanced">\s*<summary>Advanced<\/summary>/);
  const help = /id="editableMapHelp">([\s\S]*?)<\/div>/.exec(html)[1];
  assert.match(help, /Editable brushes and connected surface patches/);
  assert.match(help, /Original material inputs/);
  assert.match(help, /Sorted model placement references/);
  assert.match(help, /Model meshes are not exported/);
  assert.equal((help.match(/<li>/g) || []).length, 3);
  const details = /<details class="map-export-details" id="editableMapDetails">([\s\S]*?)<\/details>/.exec(html)[1];
  assert.match(details, /Dynamic definitions are review JSON only/);
  assert.match(details, /Terrain is a separate export/);
  assert.match(details, /runtime activation and scripts are not included/);
  assert.match(details, /export report/);
  assert.match(help, /staged BO3 materials/);
  assert.match(details, /conflicts and unmapped materials/);
  assert.match(details, /Installed assets are never automatically overwritten/);
  assert.match(details, /Water\/glass shader parity is not verified/);
  assert.equal(tools.filter(b => b.dataset.profile === 'bo3_editable').length, 1);
  // (2026-12-14, the user: "remove this") the Review ported materials card is gone from the Tools page
  assert(!html.includes('data-tool="reviewPortMaterials"') && !html.includes("Review ported materials"), "the Review ported materials card is removed");
  state(null);

  state("black_ops_4");
  assert(!editable.disabled && !raw.disabled);
  assert.equal($("#mapAdvanced").open, false);
  assert.equal($("#editableMapCard").hidden, false);
  assert.match($("#editableMapContext").textContent, /currently loaded in game/);
  assert.equal((await editable.click()).accepted, true, "real bridge resolves existing tools.run reply");
  assert.equal(requests.at(-1).cmd, "tools.run");
  assert.deepEqual(lastArgs(), { tool: "brushes", profile: "bo3_editable" });
  assert.deepEqual(S.settings, originalSettings, "profile never rewrites legacy settings");
  assert.equal(writes.length, 0);
  $("#mapAdvanced").open = true; state("black_ops_4");
  assert.equal($("#mapAdvanced").open, true, "same-game state events preserve disclosure choice");
  await raw.click(); assert.deepEqual(lastArgs(), { tool: "brushes" });
  state("black_ops_cw");
  assert.equal($("#editableMapCard").hidden, true);
  assert(editable.disabled && !raw.disabled);
  assert.equal($("#mapAdvanced").open, true);
  assert.equal(summary.hidden, true, "Cold War tools stay directly accessible");
  await raw.click(); assert.deepEqual(lastArgs(), { tool: "brushes" }, "CW retains no-profile action");
  for (const tool of ["placements", "modelsFromJson", "splineModels"]) {
    await tools.find(b => b.dataset.tool === tool).click(); assert.deepEqual(lastArgs(), { tool });
  }
  for (const [id, extra] of [[null, {}], ["black_ops_3", {}], ["black_ops_4", { busy: true }], ["black_ops_4", { game: { id: "black_ops_4", file: true } }]]) {
    state(id, extra); assert(editable.disabled && raw.disabled);
    const count = requests.length; await editable.click(); await raw.click(); assert.equal(requests.length, count);
  }
  state("black_ops_4"); assert.equal($("#mapAdvanced").open, false);
  failTool = true; await assert.rejects(editable.click(), /Export rejected/); failTool = false;
  assert.equal(toasts.at(-1)[0], "Export rejected");
  receive({ data: { type: "event", name: "job", data: { title: "Editable map", state: "failed", status: "Conversion failed", path: "D:\\diagnostics" } } });
  assert($("#job").classList.contains("failed"));
  assert.equal($("#jobState").textContent, "Needs a look");
  assert.equal($("#jobOpen").dataset.path, "D:\\diagnostics");
  receive({ data: { type: "event", name: "job", data: { state: "done", path: "D:\\map" } } });
  assert($("#job").classList.contains("done"));
  assert.equal($("#jobOpen").dataset.path, "D:\\map");
  await $("#mapExportRootPick").click();
  assert.equal(writes.length, 1);
  assert.deepEqual(Object.keys(writes[0]), ["exportroot"]);
  assert.equal($("#mapExportRootPath").textContent, picked);
  assert.equal($("#exportRootPath").textContent, picked);
  picked = ""; await $("#mapExportRootPick").click(); assert.equal(writes.length, 1, "cancel preserves output settings");
  const { exportroot, ...preserved } = S.settings; assert.deepEqual(preserved, originalSettings);
  console.log("Editable map UI actions: BO4 profile, raw/CW requests, gates, settings preservation, destination and reply/job routes passed (no UI launched).");
})().catch(error => { console.error(error); process.exitCode = 1; });
