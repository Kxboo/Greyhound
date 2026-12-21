"use strict";
const assert = require("node:assert/strict"), http = require("node:http"), fs = require("node:fs"), path = require("node:path");
const { chromium } = require("playwright");
const root = process.env.APPEARANCE_UI_ROOT || [path.resolve(__dirname, "../../../src/WraithXCOD/WraithXCOD/ui"), path.join(__dirname, "ui")].find(p => fs.existsSync(path.join(p, "app.js")));
const server = http.createServer((req, res) => {
  const file = path.resolve(root, new URL(req.url, "http://localhost").pathname.slice(1) || "index.html");
  if (!file.startsWith(root + path.sep)) return res.writeHead(403).end();
  fs.readFile(file, (err, data) => { if (err) return res.writeHead(404).end(); res.setHeader("Content-Type", ({ ".js": "application/javascript", ".css": "text/css", ".html": "text/html" })[path.extname(file)] || "application/octet-stream"); res.end(data); });
});
(async () => {
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  let browser;
  try {
    browser = await chromium.launch({ channel: "msedge", headless: true });
    const page = await browser.newPage({ viewport: { width: 1440, height: 960 } });
    const errors = [];
    page.on("pageerror", e => errors.push(e.message));
    await page.goto(`http://127.0.0.1:${server.address().port}/`);
    await page.waitForFunction(() => S.settings.previewlibraryversion === "1");
    await page.evaluate(() => setSettings({ previewlayout: "list" }));
    await page.locator('#libEmpty [data-click="btnLoad"]').click();
    await page.waitForFunction(() => S.loaded && S.cache.has(0));
    await page.evaluate(() => {
      const fixtures = Object.keys(TYPES).map(type => ({ name: `sample_${type}`, type, status: "loaded", details: "Category width fixture" }));
      S.cache.set(0, fixtures); S.view = fixtures.length;
      document.querySelector('#spacer').style.height = S.view * ROW_H + 'px';
      renderRows();
    });
    for (const width of [600, 800, 1440]) {
      await page.setViewportSize({ width, height: 960 });
      for (const font of ["system", "humanist", "mono"]) for (const scale of ["85", "100", "120"]) {
        for (const layout of ["list", "split"]) for (const share of ["0.2", "0.75"]) {
          await page.evaluate(values => setSettings(values), { uifont: font, uiscale: scale, previewlayout: layout, previewdivider: share });
          await page.evaluate(() => new Promise(requestAnimationFrame));
          const measured = await page.evaluate(() => [...document.querySelectorAll('.trow')].filter(row => row.style.display !== 'none').map(row => {
            const cell = row.children[1], pill = cell.firstElementChild;
            const c = cell.getBoundingClientRect(), p = pill.getBoundingClientRect();
            const style = getComputedStyle(cell), header = document.querySelector('.thead .th:nth-child(2)').getBoundingClientRect();
            const workspace = document.querySelector('#libraryWorkspace').getBoundingClientRect();
            const panel = document.querySelector('#previewPanel').getBoundingClientRect();
            return { name: pill.textContent, fits: p.right <= c.right - parseFloat(style.paddingRight) + 1 && p.left >= c.left,
              aligned: Math.abs(header.left - c.left) <= 1, panelFits: panel.right <= workspace.right + 1 };
          }));
          assert.equal(measured.length, 9);
          for (const cell of measured) {
            assert(cell.fits, `${width}/${font}/${scale}/${layout}/${share}: ${cell.name} is clipped`);
            assert(cell.aligned, `${width}/${font}/${scale}/${layout}: header and cells align`);
            if (layout === "split") assert(cell.panelFits, `${width}: preview stays in the workspace`);
          }
        }
      }
    }
    if (process.env.LIBRARY_SCREENSHOT) {
      await page.setViewportSize({ width: 1440, height: 960 });
      await page.evaluate(() => setSettings({ previewlayout: "split", previewdivider: "0.65", uiscale: "120", uifont: "system" }));
      await page.screenshot({ path: process.env.LIBRARY_SCREENSHOT });
    }
    assert.deepEqual(errors, []);
    console.log("Library columns: all nine category labels fit and align at 600/800/1440px, three fonts, 85/100/120% text, and both split extremes.");
  } finally { if (browser) await browser.close(); await new Promise(resolve => server.close(resolve)); }
})().catch(error => { console.error(error); process.exitCode = 1; });
