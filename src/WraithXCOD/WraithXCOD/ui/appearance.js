// App-wide appearance. Every preference is registered with the native settings bridge.
"use strict";
const Appearance = (() => {
  const presets = {
    classic: { name: "Classic", note: "Cool slate · spacious workspace", swatches: ["#101827", "#7cb8ff", "#e7eefb"], options: { uitheme: "dark", uiradius: "8" }, dark: ["#101827", "#0c1220", "#182338", "#e7eefb", "#7cb8ff", "#34445e"], light: ["#f1f5fc", "#e4ecf8", "#ffffff", "#192a43", "#2563b4", "#c1cfe2"] },
    midnight: { name: "Midnight", note: "Warm neutrals · familiar workspace", swatches: ["#1c1b1a", "#e08769", "#f2f0e9"], options: {} },
    forest: { name: "Forest", note: "Moss & mint · room to breathe", swatches: ["#15231e", "#88c9a0", "#edf4e9"], options: { uitheme: "dark", uidensity: "spacious", uiradius: "18", uifont: "humanist" }, dark: ["#15231e", "#101b17", "#203229", "#edf4e9", "#88c9a0", "#3b5547"], light: ["#f0f5ed", "#e1ebdc", "#fbfdf8", "#21372b", "#33744b", "#bfcfba"] },
    cobalt: { name: "Cobalt", note: "Crisp blue · navigation on top", swatches: ["#f2f6ff", "#2459d3", "#15284f"], options: { uitheme: "light", uinav: "top", uiradius: "6", uicontentwidth: "1320" }, dark: ["#101d38", "#0b152a", "#1b2b4b", "#eaf0ff", "#81a8ff", "#3c5077"], light: ["#f2f6ff", "#e4edff", "#ffffff", "#15284f", "#2459d3", "#bbcbea"] },
    parchment: { name: "Parchment", note: "Paper & ochre · quiet reading", swatches: ["#f7f0df", "#94632b", "#362d22"], options: { uitheme: "light", uiscale: "110", uifont: "humanist", uiradius: "4", uireducedmotion: "true" }, dark: ["#28221b", "#201a14", "#342c22", "#f5ead5", "#d5b277", "#594c39"], light: ["#f7f0df", "#ece2cb", "#fffaed", "#362d22", "#94632b", "#d5c6a9"] },
    plum: { name: "Plum", note: "Violet & rose · right-hand navigation", swatches: ["#241b30", "#d4a0ee", "#f7eefa"], options: { uitheme: "dark", uinav: "right", uiradius: "22", uisidebarwidth: "240" }, dark: ["#241b30", "#1c1526", "#30253e", "#f7eefa", "#d4a0ee", "#554360"], light: ["#faf1fc", "#efdef3", "#fffbff", "#40254a", "#8e439f", "#d9bfdf"] },
  };
  const base = { uipreset: "classic", uitheme: "system", uinav: "left", uisidebarwidth: "216", uidensity: "spacious", uiscale: "100", uiradius: "14", uicontentwidth: "1060", uifont: "system", uipreviewside: "right", uireducedmotion: "false", uistripes: "false" };
  const colors = [
    ["uiaccent", "Accent", "accent"], ["uibg", "Background", "bg"], ["uisidebar", "Navigation", "sidebar"],
    ["uisurface", "Panels", "surface"], ["uitext", "Text", "text"], ["uiborder", "Borders", "border"],
    ["uiok", "Success", "ok"], ["uiwarn", "Warning", "warn"], ["uierr", "Error", "err"],
    ["uiviewer", "Viewer background", "viewer-bg"],
  ];
  colors.forEach(([key]) => base[key] = "");
  const presetSettings = id => ({ ...base, ...(presets[id] || presets.classic).options, uipreset: id in presets ? id : "classic" });
  const defaults = () => presetSettings("classic");
  const validColor = value => /^#[0-9a-f]{6}$/i.test(value || "");
  const number = (value, fallback, min, max) => value !== "" && Number.isFinite(Number(value)) ? Math.min(max, Math.max(min, Number(value))) : fallback;
  const choose = (v, values, fallback) => values.includes(v) ? v : fallback;
  const mix = (a, b, amount) => "#" + [1, 3, 5].map(i => Math.round(parseInt(a.slice(i, i + 2), 16) * (1 - amount) + parseInt(b.slice(i, i + 2), 16) * amount).toString(16).padStart(2, "0")).join("");
  const luminance = hex => [1, 3, 5].map(i => { const n = parseInt(hex.slice(i, i + 2), 16) / 255; return n <= .04045 ? n / 12.92 : ((n + .055) / 1.055) ** 2.4; }).reduce((sum, n, i) => sum + n * [.2126, .7152, .0722][i], 0);
  const ink = hex => luminance(hex) > .179 ? "#141413" : "#ffffff";
  let current = defaults(), resolved = {}, root, save;

  function select(key, label, values) {
    return `<label class="appearance-field"><span>${label}</span><select data-appearance="${key}">${values.map(([v, l]) => `<option value="${v}">${l}</option>`).join("")}</select></label>`;
  }
  function range(key, label, min, max, step, unit) {
    return `<label class="appearance-field" for="appearance-${key}"><span>${label} <output data-value="${key}"></output></span><input id="appearance-${key}" type="range" data-appearance="${key}" min="${min}" max="${max}" step="${step}" data-unit="${unit}"></label>`;
  }
  function toggle(key, label) {
    return `<label class="appearance-check"><input type="checkbox" data-appearance="${key}"><span>${label}</span></label>`;
  }
  function html() {
    return `<div class="appearance-editor">
      <div class="appearance-heading"><div><h4>Make it yours</h4><p>Start with a preset, then fine-tune every part of your workspace. Changes save automatically.</p></div><button class="btn sm" data-appearance-reset>Reset appearance</button></div>
      <div class="appearance-presets" role="group" aria-label="Appearance presets">${Object.entries(presets).map(([id, p]) => `<button class="appearance-preset" data-preset="${id}" aria-pressed="false"><span class="preset-scene" style="--sample-bg:${p.swatches[0]};--sample-accent:${p.swatches[1]};--sample-text:${p.swatches[2]}"><i></i><i></i><i></i></span><strong>${p.name}</strong><small>${p.note}</small></button>`).join("")}</div>
      <p class="appearance-status" role="status" id="appearanceStatus"></p>
      <div class="appearance-grid">${select("uitheme", "Color mode", [["system", "Match Windows"], ["dark", "Dark"], ["light", "Light"]])}</div>
      <details class="appearance-group"><summary>Layout & spacing</summary><div class="appearance-grid">
        ${select("uinav", "Navigation position", [["left", "Left sidebar"], ["right", "Right sidebar"], ["top", "Top bar"], ["bottom", "Bottom bar"]])}
        ${select("uidensity", "Interface density", [["compact", "Compact"], ["comfortable", "Comfortable"], ["spacious", "Spacious"]])}
        ${range("uisidebarwidth", "Sidebar width", 180, 300, 4, "px")}
        ${range("uicontentwidth", "Page width", 860, 1600, 20, "px")}
        ${select("previewlayout", "Library layout", [["list", "List"], ["split", "Split"], ["viewer", "Viewer"]])}
        ${select("uipreviewside", "Preview position", [["right", "Right of assets"], ["left", "Left of assets"]])}
        ${range("previewdivider", "Asset list share", 20, 75, 1, "%")}
      </div><p class="appearance-help">Sidebar width applies to left/right navigation. Page width controls Settings and tool pages. Asset list share applies to Split view. Narrow windows use compact navigation automatically.</p></details>
      <details class="appearance-group"><summary>Type & shape</summary><div class="appearance-grid">
        ${select("uifont", "Interface font", [["system", "System · Segoe UI"], ["humanist", "Humanist · Calibri"], ["mono", "Monospace · Cascadia"]])}
        ${range("uiscale", "Text size", 85, 120, 5, "%")}
        ${range("uiradius", "Corner radius", 0, 24, 1, "px")}
        <div class="appearance-checks">${toggle("uireducedmotion", "Reduce motion")}${toggle("uistripes", "Alternate asset row colors")}</div>
      </div><p class="appearance-help">Corner radius applies to panels and controls in every preset. Use 0 for square corners or 22 for Plum-style rounding.</p></details>
      <details class="appearance-group"><summary>Custom colors</summary><p class="appearance-help">Override individual colors. Reset a swatch to follow the preset and color mode again.</p><div class="appearance-colors">${colors.map(([key, label]) => `<div class="appearance-color"><label><span>${label}</span><input type="color" data-appearance="${key}" aria-label="${label} color"></label><input type="text" data-color-hex="${key}" aria-label="${label} hex" pattern="#[0-9a-fA-F]{6}" maxlength="7" spellcheck="false"><button class="btn sm ghost" data-color-reset="${key}" aria-label="Reset ${label.toLowerCase()} color">Reset</button></div>`).join("")}</div><p class="appearance-help" id="appearanceContrast" role="status"></p></details>
    </div>`;
  }
  function mount(container, onSave) {
    root = container; save = onSave;
    root.addEventListener("click", e => {
      const preset = e.target.closest("[data-preset]");
      if (preset) { const id = preset.dataset.preset; commit(presetSettings(id)); }
      if (e.target.closest("[data-appearance-reset]")) commit(defaults());
      const reset = e.target.closest("[data-color-reset]");
      if (reset) commit({ [reset.dataset.colorReset]: "" });
    });
    root.addEventListener("input", e => {
      const key = e.target.dataset.appearance;
      if (key && e.target.type === "range") root.querySelector(`[data-value="${key}"]`).textContent = e.target.value + e.target.dataset.unit;
      if (e.target.dataset.colorHex) e.target.setCustomValidity("");
    });
    root.addEventListener("change", e => {
      const el = e.target, key = el.dataset.appearance || el.dataset.colorHex;
      if (!key) return;
      if (el.dataset.colorHex && !validColor(el.value)) { el.setCustomValidity("Enter a six-digit hex color, such as #7cb8ff."); el.reportValidity(); return; }
      commit({ [key]: key === "previewdivider" ? String(Number(el.value) / 100) : el.type === "checkbox" ? String(el.checked) : el.value });
    });
  }
  async function commit(changes) {
    try { await save(changes); } catch (_) { /* The bridge reports the save failure. */ }
  }
  function apply(settings, dark) {
    current = { ...defaults(), ...settings };
    const p = presets[current.uipreset] || presets.classic;
    const el = document.documentElement;
    el.dataset.theme = dark ? "dark" : "light";
    // Clear all generated tokens before resolving the next palette or system mode.
    Object.keys(resolved).forEach(key => el.style.removeProperty("--" + key));
    resolved = {};
    const palette = p[dark ? "dark" : "light"];
    if (palette) ["bg", "sidebar", "surface", "text", "accent", "border"].forEach((key, i) => resolved[key] = palette[i]);
    colors.forEach(([key, , token]) => { if (validColor(current[key])) resolved[token] = current[key]; });
    const css = getComputedStyle(el);
    const get = key => resolved[key] || css.getPropertyValue("--" + key).trim();
    const bg = get("bg"), surface = get("surface"), text = get("text"), accent = get("accent"), border = get("border");
    Object.assign(resolved, {
      "surface-2": mix(surface, text, .045), "surface-3": mix(surface, text, .085),
      "text-soft": mix(bg, text, .74), "text-faint": mix(bg, text, .60),
      "border-strong": mix(border, text, .18), "accent-hover": mix(accent, ink(accent), .12),
      "accent-soft": mix(bg, accent, .15), "accent-ink": mix(accent, text, .25),
      "accent-text": ink(accent), "row-hover": mix(bg, text, .06), "row-sel": mix(bg, accent, .20),
      "viewer-bg": resolved["viewer-bg"] || mix(bg, surface, .5),
    });
    resolved["viewer-text"] = ink(resolved["viewer-bg"]);
    resolved["viewer-check"] = mix(resolved["viewer-bg"], resolved["viewer-text"], .10);
    Object.entries(resolved).forEach(([key, value]) => el.style.setProperty("--" + key, value));
    const density = choose(current.uidensity, ["compact", "comfortable", "spacious"], "spacious");
    const scale = number(current.uiscale, 100, 85, 120) / 100;
    const rowHeight = Math.round(({ compact: 28, comfortable: 34, spacious: 42 })[density] * Math.max(1, scale));
    el.dataset.nav = choose(current.uinav, ["left", "right", "top", "bottom"], "left");
    el.dataset.density = density;
    el.dataset.previewSide = choose(current.uipreviewside, ["left", "right"], "right");
    el.dataset.reducedMotion = String(current.uireducedmotion === "true");
    el.dataset.stripes = String(current.uistripes === "true");
    const radius = number(current.uiradius, 14, 0, 24);
    const vars = { "sidebar-width": number(current.uisidebarwidth, 216, 180, 300) + "px", "content-width": number(current.uicontentwidth, 1060, 860, 1600) + "px", "radius": radius + "px", "radius-sm": Math.round(radius * .64) + "px", "text-scale": scale, "row-h": rowHeight + "px", "space": ({ compact: 10, comfortable: 14, spacious: 19 })[density] + "px" };
    Object.entries(vars).forEach(([key, value]) => el.style.setProperty("--" + key, value));
    const fonts = { system: '"Segoe UI Variable Text", "Segoe UI", system-ui, sans-serif', humanist: 'Calibri, Candara, "Segoe UI", sans-serif', mono: '"Cascadia Mono", Consolas, monospace' };
    el.style.setProperty("--sans", fonts[current.uifont] || fonts.system);
    sync();
    return rowHeight;
  }
  function sync() {
    if (!root) return;
    const p = presets[current.uipreset] || presets.classic;
    const baseline = presetSettings(current.uipreset);
    const customized = Object.keys(base).some(key => current[key] !== baseline[key]);
    root.querySelector("#appearanceStatus").textContent = p.name + (customized ? " · customized" : " · preset") + " — choose a preset to replace these appearance adjustments.";
    root.querySelectorAll("[data-preset]").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.preset === current.uipreset)));
    root.querySelectorAll("[data-appearance]").forEach(input => {
      const key = input.dataset.appearance;
      if (input.type === "color") {
        const token = colors.find(c => c[0] === key)[2];
        input.value = resolved[token] || getComputedStyle(document.documentElement).getPropertyValue("--" + token).trim();
        const hex = root.querySelector(`[data-color-hex="${key}"]`);
        if (document.activeElement !== hex) { hex.value = input.value; hex.setCustomValidity(""); }
        root.querySelector(`[data-color-reset="${key}"]`).disabled = !current[key];
      } else if (input.type === "checkbox") input.checked = current[key] === "true";
      else {
        input.value = key === "previewdivider" ? String(Math.round(Number(current[key] || .5) * 100)) : current[key] || (key === "previewlayout" ? "list" : "");
        const output = root.querySelector(`[data-value="${key}"]`);
        if (output) output.textContent = input.value + input.dataset.unit;
      }
    });
    const get = key => resolved[key] || getComputedStyle(document.documentElement).getPropertyValue("--" + key).trim();
    const a = luminance(get("text")), b = luminance(get("bg")), c = luminance(get("surface"));
    const ratio = Math.min((Math.max(a, b) + .05) / (Math.min(a, b) + .05), (Math.max(a, c) + .05) / (Math.min(a, c) + .05));
    root.querySelector("#appearanceContrast").textContent = ratio < 4.5 ? `Text contrast is low (${ratio.toFixed(1)}:1). Try a lighter or darker text color for easier reading.` : `Text contrast: ${ratio.toFixed(1)}:1 against your background and panels.`;
  }
  return { defaults, html, mount, apply };
})();
