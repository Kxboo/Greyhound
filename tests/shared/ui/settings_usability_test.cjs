"use strict";
const assert = require("node:assert/strict"), http = require("node:http"), fs = require("node:fs"), path = require("node:path");
const { chromium } = require("playwright");
const root = process.env.SETTINGS_UI_ROOT || [path.resolve(__dirname, "../../../src/WraithXCOD/WraithXCOD/ui"), path.join(__dirname, "ui")].find(p => fs.existsSync(path.join(p, "app.js")));
assert(root, "UI directory must exist");
const screenshotDir = process.env.SETTINGS_SCREENSHOT_DIR;
const server = http.createServer((req, res) => {
  const file = path.resolve(root, new URL(req.url, "http://localhost").pathname.slice(1) || "index.html");
  if (!file.startsWith(root + path.sep)) return res.writeHead(403).end();
  fs.readFile(file, (err, bytes) => { if (err) return res.writeHead(404).end(); res.setHeader("Content-Type", ({ ".js": "application/javascript", ".css": "text/css", ".html": "text/html" })[path.extname(file)] || "application/octet-stream"); res.end(bytes); });
});
(async () => {
  await new Promise(r => server.listen(0, "127.0.0.1", r));
  const browser = await chromium.launch({ channel: "msedge", headless: true });
  const failures = [];
  const check = (condition, message) => { if (!condition) failures.push(message); };
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 960 }, reducedMotion: "reduce" });
    const errors = [];
    page.on("pageerror", e => errors.push(e.message));
    await page.goto(`http://127.0.0.1:${server.address().port}/`);
    await page.waitForFunction(() => !!S.settings.uipreset);
    await page.locator('#nav [data-page="settings"]').click();
    assert.equal(await page.locator('.appearance-group[open]').count(), 0, "appearance groups start collapsed");
    const expected = ["output", "library", "appearance", "names", "models", "anims", "images", "sounds", "terrain", "decals", "research"];
    assert.deepEqual(await page.locator('#settingsBody > .section').evaluateAll(es => es.map(e => e.id.slice(4))), expected);
    const toc = page.locator('#toc a[data-to="set-models"]');
    await toc.focus(); await page.keyboard.press("Enter");
    await page.waitForFunction(() => document.activeElement === document.querySelector('#set-models > h3'));
    check(await page.locator('#set-models > h3').evaluate(e => e.getBoundingClientRect().top > 0), "desktop keyboard jump brings target into view");
    await page.keyboard.press("Tab");
    check(await page.locator('#set-models').evaluate(e => e.contains(document.activeElement)), "Tab from jumped heading enters selected section");
    const unlabeled = await page.locator('#settingsBody input, #settingsBody select').evaluateAll(es => es.filter(e => !e.getAttribute('aria-label') && !e.getAttribute('aria-labelledby') && !e.labels?.length).map(e => e.outerHTML));
    check(unlabeled.length === 0, `unlabeled setting inputs: ${unlabeled.join("; ")}`);
    const controls = page.locator('#settingsBody .seg button, #settingsBody .chip');
    check(await controls.evaluateAll(es => es.every(e => ['true', 'false'].includes(e.getAttribute('aria-pressed')))), "all setting selection buttons expose state");
    await page.locator('#toc a[data-to="set-images"]').click();
    const toggle = page.getByRole('checkbox', { name: 'Rebuild normal maps', exact: true });
    const checked = await toggle.isChecked();
    await page.locator('#set-images label', { hasText: 'Rebuild normal maps' }).click();
    assert.equal(await toggle.isChecked(), !checked, "clicking toggle text changes checkbox once");
    await page.locator('#set-images label', { hasText: 'Rebuild normal maps' }).click();
    assert.equal(await toggle.isChecked(), checked, "second text click restores checkbox");
    for (const summary of await page.locator('.appearance-group > summary').all()) await summary.click();
    if (screenshotDir) fs.mkdirSync(screenshotDir, { recursive: true });
    for (const nav of ["left", "right", "top", "bottom"]) {
      await page.evaluate(nav => setSettings({ uinav: nav, uiscale: "120" }), nav);
      for (const width of [800, 600]) {
        await page.setViewportSize({ width, height: 900 });
        await page.locator('#settingsJump').selectOption('set-appearance');
        await page.waitForFunction(() => document.activeElement === document.querySelector('#set-appearance > h3'));
        check(await page.locator('#settingsJump').isVisible(), `${nav}/${width}: narrow section jump is visible`);
        const hiddenHeading = await page.locator('#set-appearance > h3').evaluate(e => {
          const heading = e.getBoundingClientRect(), jump = document.querySelector('.settings-jump').getBoundingClientRect();
          return heading.top < jump.bottom - 1;
        });
        check(!hiddenHeading, `${nav}/${width}: section heading is hidden behind sticky jump`);
        const overflow = await page.locator('#settingsBody .card').evaluateAll(es => es.map(e => ({ section: e.closest('.section').id, client: e.clientWidth, scroll: e.scrollWidth })).filter(e => e.scroll > e.client + 2));
        check(overflow.length === 0, `${nav}/${width} text120: overflowing cards ${JSON.stringify(overflow)}`);
        if (screenshotDir) {
          await page.screenshot({ path: path.join(screenshotDir, `${nav}-${width}.png`) });
          await page.locator('#settingsJump').selectOption('set-output');
          await page.screenshot({ path: path.join(screenshotDir, `${nav}-${width}-output.png`) });
        }
      }
    }
    check(errors.length === 0, `browser errors: ${errors.join('; ')}`);
    if (failures.length) throw new Error(failures.join('\n'));
    console.log('Settings usability checks passed: section order, keyboard navigation, labels, pressed state, narrow sticky jump, and cards at 600/800 across all nav positions.');
  } finally { await browser.close(); server.close(); }
})().catch(e => { console.error(e); server.close(); process.exitCode = 1; });
