"use strict";
const assert = require("node:assert/strict"), http = require("node:http"), fs = require("node:fs"), path = require("node:path");
const { chromium } = require("playwright");
const root = process.env.APPEARANCE_UI_ROOT || [path.resolve(__dirname, "../../../src/WraithXCOD/WraithXCOD/ui"), path.join(__dirname, "ui")].find(p => fs.existsSync(path.join(p, "app.js")));
assert(root, "UI directory must exist");
const server = http.createServer((req, res) => {
  const name = new URL(req.url, "http://localhost").pathname.slice(1) || "index.html", file = path.resolve(root, name);
  if (!file.startsWith(root + path.sep)) return res.writeHead(403).end();
  fs.readFile(file, (err, bytes) => { if (err) return res.writeHead(404).end(); res.setHeader("Content-Type", ({ ".js": "application/javascript", ".css": "text/css", ".html": "text/html" })[path.extname(file)] || "application/octet-stream"); res.end(bytes); });
});
(async () => {
  await new Promise(r => server.listen(0, "127.0.0.1", r));
  const browser = await chromium.launch({ channel: "msedge", headless: true, args: ["--enable-webgl", "--ignore-gpu-blocklist"] });
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 960 } }), errors = [];
    page.on("pageerror", e => errors.push(e.message));
    await page.goto(`http://127.0.0.1:${server.address().port}/`);
    await page.waitForFunction(() => !!S.settings.uipreset);
    assert.equal(await page.evaluate(() => S.settings.uidensity), "spacious", "fresh installs default to Spacious");
    await page.locator('#nav [data-page="settings"]').click();
    assert.equal(await page.locator('.appearance-group[open]').count(), 0, "appearance groups start collapsed");
    for (const summary of await page.locator('.appearance-group > summary').all()) await summary.click();
    const control = key => page.locator(`#set-appearance [data-appearance="${key}"]`);
    const choose = async (key, value) => {
      if (key === "uipreset") {
        await page.locator(`#set-appearance [data-preset="${value}"]`).click();
        await page.waitForFunction(v => S.settings.uipreset === v, value);
        await page.waitForTimeout(60);
        return;
      }
      const el = control(key), tag = await el.evaluate(e => e.tagName);
      if (tag === "SELECT") await el.selectOption(value);
      else if (tag === "INPUT") {
        const type = await el.getAttribute("type");
        if (type === "checkbox") await el.setChecked(value === "true");
        else await el.evaluate((e, v) => { e.value = v; e.dispatchEvent(new Event("input", { bubbles: true })); e.dispatchEvent(new Event("change", { bubbles: true })); }, value);
      } else await el.locator(`[data-v="${value}"]`).click();
      await page.waitForFunction(({ key, value }) => S.settings[key] === value, { key, value });
      await page.waitForTimeout(60);
    };
    const token = name => page.evaluate(k => getComputedStyle(document.documentElement).getPropertyValue(k).trim(), name);
    await choose("uitheme", "dark");
    const paletteSignatures = new Set();
    for (const preset of ["classic", "midnight", "forest", "cobalt", "parchment", "plum"]) {
      await choose("uipreset", preset);
      assert.equal(await page.evaluate(() => S.settings.uidensity), "spacious", `${preset} defaults to Spacious`);
      paletteSignatures.add([await token("--bg"), await token("--accent")].join("/"));
      assert(await page.locator('#nav [data-page="settings"]').isVisible(), `${preset} keeps settings reachable`);
    }
    assert.equal(paletteSignatures.size, 6, "all five added presets have distinct palettes");
    await choose("uipreset", "classic");
    assert.equal(await token("--bg"), "#101827", "Classic uses the original Midnight palette");
    assert.equal(await page.evaluate(() => S.settings.uidensity), "spacious");
    await choose("uipreset", "midnight");
    await choose("uitheme", "dark");
    assert.equal(await token("--bg"), "#1c1b1a", "Midnight uses the original Classic palette");
    assert.equal(await page.evaluate(() => S.settings.uidensity), "spacious");
    await choose("uipreset", "plum");
    await choose("uiaccent", "#ff3366");
    await choose("uibg", "#112233");
    assert.equal((await token("--accent")).toLowerCase(), "#ff3366");
    assert.equal((await token("--bg")).toLowerCase(), "#112233");
    await page.locator('[data-color-hex="uiaccent"]').fill("#bad");
    await page.locator('[data-color-hex="uiaccent"]').dispatchEvent("change");
    assert.equal(await page.evaluate(() => S.settings.uiaccent), "#ff3366", "invalid hex cannot overwrite the saved color");
    await page.locator('[data-color-reset="uiaccent"]').click();
    await page.waitForFunction(() => S.settings.uiaccent === "");
    await page.waitForTimeout(60);
    assert.notEqual((await token("--accent")).toLowerCase(), "#ff3366", "swatch reset restores preset color");
    await choose("uiaccent", "#ff3366");
    await choose("uiscale", "110");
    await choose("uinav", "right");
    let sidebar = await page.locator(".sidebar").boundingBox(), main = await page.locator("main").boundingBox();
    assert(sidebar.x > main.x, "right navigation actually moves the sidebar");
    await choose("uinav", "top");
    sidebar = await page.locator(".sidebar").boundingBox(); main = await page.locator("main").boundingBox();
    assert(sidebar.y < main.y && sidebar.width > 900, "top navigation spans the shell");
    await choose("uinav", "bottom");
    sidebar = await page.locator(".sidebar").boundingBox(); main = await page.locator("main").boundingBox();
    assert(sidebar.y >= main.y + main.height - 1 && sidebar.width > 900, "bottom navigation sits below the workspace");
    await page.reload(); await page.waitForFunction(() => S.settings.uinav === "bottom");
    await page.locator('#nav [data-page="settings"]').click();
    assert.equal(await page.locator('.appearance-group[open]').count(), 0, "groups remain collapsed on a fresh launch");
    await page.setViewportSize({ width: 800, height: 720 });
    sidebar = await page.locator(".sidebar").boundingBox(); main = await page.locator("main").boundingBox();
    assert(sidebar.y >= main.y + main.height - 1 && sidebar.y + sidebar.height <= 721, "bottom bar stays in the narrow viewport");
    assert(await page.locator('#nav [data-page="library"]').isVisible());
    await page.setViewportSize({ width: 1440, height: 960 });
    for (const summary of await page.locator('.appearance-group > summary').all()) await summary.click();
    await choose("uinav", "left");
    await choose("uiscale", "100");
    await choose("uidensity", "spacious");
    await choose("uiradius", "20");
    await choose("uicontentwidth", "1200");
    await choose("uifont", "mono");
    await choose("uireducedmotion", "true");
    await choose("uistripes", "true");
    assert((await page.locator("body").evaluate(e => getComputedStyle(e).fontFamily)).includes("Cascadia"), "font selection changes the entire application");
    assert.equal(await token("--radius"), "20px");
    await choose("uiradius", "0");
    assert.equal(await page.locator('#set-appearance .card').evaluate(e => getComputedStyle(e).borderRadius), "0px");
    await choose("uiradius", "22");
    assert.equal(await page.locator('#set-appearance .card').evaluate(e => getComputedStyle(e).borderRadius), "22px", "Plum rounding works in any preset");
    assert.equal(await page.locator('[data-appearance="uinav"]').evaluate(e => getComputedStyle(e).borderRadius), "14px", "controls follow the corner setting");
    assert.equal(await page.locator("html").getAttribute("data-reduced-motion"), "true");
    assert.equal(await page.locator("html").getAttribute("data-stripes"), "true");
    const persisted = await page.evaluate(() => Object.fromEntries(Object.entries(S.settings).filter(([k]) => k.startsWith("ui"))));
    await page.reload(); await page.waitForFunction(() => !!S.settings.uipreset);
    assert.deepEqual(await page.evaluate(() => Object.fromEntries(Object.entries(S.settings).filter(([k]) => k.startsWith("ui")))), persisted, "all appearance settings survive reload");
    assert.equal((await token("--bg")).toLowerCase(), "#112233");
    await page.locator('#nav [data-page="settings"]').click();
    await page.evaluate(() => setSettings({ exportimg: "PNG", exportroot: "D:\\appearance-test", previewlayout: "split", previewdivider: "0.65" }));
    await page.locator('[data-appearance-reset]').click();
    await page.waitForFunction(() => S.settings.uipreset === "classic" && S.settings.uibg === "");
    await page.waitForTimeout(60);
    const reset = await page.evaluate(() => ({ preset: S.settings.uipreset, density: S.settings.uidensity, scale: S.settings.uiscale, font: S.settings.uifont, exportimg: S.settings.exportimg, exportroot: S.settings.exportroot, previewlayout: S.settings.previewlayout, divider: S.settings.previewdivider }));
    assert.deepEqual(reset, { preset: "classic", density: "spacious", scale: "100", font: "system", exportimg: "PNG", exportroot: "D:\\appearance-test", previewlayout: "split", divider: "0.65" }, "reset affects appearance only and preserves export and preview preferences");
    await page.locator('#nav [data-page="library"]').click();
    await page.locator('#libEmpty [data-click="btnLoad"]').click();
    await page.waitForFunction(() => S.loaded && document.querySelector('.trow[data-i="0"] .name')?.textContent !== "…");
    for (const density of ["compact", "comfortable", "spacious"]) {
      await page.evaluate(v => setSettings({ uidensity: v }), density);
      await page.evaluate(() => { document.querySelector("#tbody").scrollTop = 3400; });
      await page.waitForTimeout(80);
      const geometry = await page.evaluate(() => {
        const rows = Array.from(document.querySelectorAll(".trow")).filter(r => getComputedStyle(r).display !== "none");
        const height = parseFloat(getComputedStyle(rows[0]).height);
        return { height, count: rows.length, total: S.view, spacer: parseFloat(document.querySelector("#spacer").style.height), positions: rows.map(r => ({ index: +r.dataset.i, top: parseFloat(r.style.top) })) };
      });
      // CSSOM serializes very large pixel lengths with six significant digits.
      assert(Math.abs(geometry.spacer - geometry.total * geometry.height) <= Math.max(1, geometry.spacer / 100000), `${density} virtual spacer matches row height`);
      assert(geometry.count < 100, `${density} retains virtualization`);
      geometry.positions.forEach(r => assert.equal(r.top, r.index * geometry.height, `${density} row offsets match CSS`));
      await page.locator("#tbody").focus(); await page.keyboard.press("End");
      await page.waitForTimeout(80);
      assert(await page.locator('.trow.focused').isVisible(), `${density} keyboard can reach final row`);
    }
    // Stress all navigation positions, a wide list and maximum typography.
    const gameName = await page.locator('#gameName').textContent();
    await page.evaluate(() => setSettings({ previewlayout: "split", previewdivider: "0.75", uiscale: "120", uisidebarwidth: "300" }));
    for (const width of [1440, 1100, 980, 800, 600]) {
      await page.setViewportSize({ width, height: 768 });
      for (const nav of ["left", "right", "top", "bottom"]) {
        await page.evaluate(nav => setSettings({ uinav: nav }), nav);
        assert(await page.locator('#gameChip').isVisible(), `${nav}/${width}: game indicator remains visible`);
        assert.match(await page.locator('#gameChip').getAttribute('aria-label'), /assets/);
        assert.equal(await page.locator('#gameChip').getAttribute('data-state'), 'loaded');
        for (const button of await page.locator('#nav button').all()) assert(await button.isVisible());
        if (["top", "bottom"].includes(nav)) {
          assert(await page.locator('#gameName').isVisible(), `${nav}/${width}: game name remains visible`);
          assert.equal(await page.locator('#gameName').textContent(), gameName);
          assert(await page.locator('#outChip').isVisible(), `${nav}/${width}: export folder remains accessible`);
          assert(await page.locator('.foot .links').isVisible());
        }
        const bounds = await page.evaluate(() => {
          const side = document.querySelector('.sidebar'), panel = document.querySelector('#previewPanel').getBoundingClientRect(), work = document.querySelector('#libraryWorkspace').getBoundingClientRect();
          return { sideOverflow: side.scrollWidth > side.clientWidth + 1, panelRight: panel.right, workRight: work.right, panelWidth: panel.width };
        });
        assert(!bounds.sideOverflow, `${nav}/${width}: navigation fits without horizontal scrolling`);
        assert(bounds.panelRight <= bounds.workRight + 1 && bounds.panelWidth >= 179, `${nav}/${width}: split preview stays inside its workspace`);
        const info = await page.locator('#previewInfo').boundingBox();
        if (bounds.panelWidth <= 280) assert(info.width >= bounds.panelWidth - 32, `${nav}/${width}: narrow preview metadata gets a readable line`);
        if (width === 800 && process.env.APPEARANCE_SCREENSHOT_DIR) {
          fs.mkdirSync(process.env.APPEARANCE_SCREENSHOT_DIR, { recursive: true });
          await page.screenshot({ path: path.join(process.env.APPEARANCE_SCREENSHOT_DIR, `navigation-${nav}-800.png`) });
        }
      }
    }
    await page.setViewportSize({ width: 1440, height: 960 });
    await page.evaluate(() => setSettings({ uipreviewside: "left", uiscale: "100", previewdivider: "0.5", uinav: "bottom" }));
    await page.locator('#layoutBar [data-layout="split"]').click();
    const preview = await page.locator("#previewPanel").boundingBox(), list = await page.locator(".library-list").boundingBox();
    assert(preview && list && preview.x < list.x, "preview can appear to the left of the list");
    await page.locator('#filters [data-type="model"]').click();
    await page.waitForFunction(() => document.querySelector('.trow[data-i="0"] .name')?.textContent !== "…");
    await page.locator('.trow[data-i="0"]').click();
    await page.waitForFunction(() => !document.querySelector("#previewPopout").disabled);
    const popupPromise = page.waitForEvent("popup");
    await page.locator("#previewPopout").click();
    const popup = await popupPromise;
    popup.on("pageerror", e => errors.push(e.message));
    await popup.waitForFunction(() => !!S.settings.uipreset);
    await page.evaluate(() => setSettings({ uiaccent: "#22aacc", uibg: "#172839" }));
    await popup.waitForFunction(() => getComputedStyle(document.documentElement).getPropertyValue("--accent").trim() === "#22aacc");
    assert.equal(await popup.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue("--bg").trim()), "#172839", "appearance changes reach the detached preview");
    assert.equal(await popup.locator(".sidebar").isVisible(), false, "detached preview keeps its dedicated shell");
    const popupBounds = await popup.locator('main').boundingBox();
    assert.equal(popupBounds.y, 0, "bottom navigation does not leave a gap in the detached viewer");
    await popup.close();
    await page.locator('#layoutBar [data-layout="viewer"]').click();
    assert.equal(await page.locator("#search").evaluate(e => e.parentElement.parentElement.id), "viewerSearchSlot");
    await page.setViewportSize({ width: 800, height: 720 });
    await page.locator('#nav [data-page="settings"]').click();
    assert(await page.locator('#nav [data-page="library"]').isVisible(), "navigation remains reachable on a smaller window");
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth + 1);
    assert.equal(overflow, false, "small window does not overflow the application shell");
    if (process.env.APPEARANCE_SCREENSHOT_DIR) {
      fs.mkdirSync(process.env.APPEARANCE_SCREENSHOT_DIR, { recursive: true });
      await page.setViewportSize({ width: 1400, height: 950 });
      for (const preset of ["classic", "midnight", "forest", "cobalt", "parchment", "plum"]) {
        await page.locator('#nav [data-page="settings"]').click();
        await choose("uipreset", preset);
        await page.locator("#set-appearance").scrollIntoViewIfNeeded();
        await page.evaluate(() => { const section = document.querySelector("#set-appearance"), scroll = document.querySelector("#settingsScroll"); scroll.scrollTop += section.getBoundingClientRect().top - scroll.getBoundingClientRect().top - 20; });
        await page.screenshot({ path: path.join(process.env.APPEARANCE_SCREENSHOT_DIR, `${preset}-appearance.png`) });
        await page.locator('#nav [data-page="library"]').click();
        await page.screenshot({ path: path.join(process.env.APPEARANCE_SCREENSHOT_DIR, `${preset}-library.png`) });
      }
      await page.setViewportSize({ width: 800, height: 720 });
      await page.screenshot({ path: path.join(process.env.APPEARANCE_SCREENSHOT_DIR, "plum-library-narrow.png") });
      await page.locator('#nav [data-page="settings"]').click();
      await page.locator("#set-appearance").scrollIntoViewIfNeeded();
      await page.evaluate(() => { const section = document.querySelector("#set-appearance"), scroll = document.querySelector("#settingsScroll"); scroll.scrollTop += section.getBoundingClientRect().top - scroll.getBoundingClientRect().top - 20; });
      await page.screenshot({ path: path.join(process.env.APPEARANCE_SCREENSHOT_DIR, "plum-appearance-narrow.png") });
      await page.locator('.appearance-group').filter({ has: page.locator('.appearance-colors') }).locator('summary').click();
      await page.locator(".appearance-colors").scrollIntoViewIfNeeded();
      await page.screenshot({ path: path.join(process.env.APPEARANCE_SCREENSHOT_DIR, "custom-colors-narrow.png") });
    }
    assert.deepEqual(errors, [], "no browser runtime errors");
    console.log("Appearance UI mock: passed six presets, custom colors, shell navigation, persistence, density virtualization and keyboard navigation, preview placement, and responsive layout.");
  } finally { await browser.close(); await new Promise(r => server.close(r)); }
})().catch(err => { console.error(err); process.exitCode = 1; });
