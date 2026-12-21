"use strict";
const assert = require("node:assert/strict"), http = require("node:http"), fs = require("node:fs"), path = require("node:path");
const { chromium } = require("playwright");
const root = process.env.LIBRARY_UI_ROOT || [path.resolve(__dirname, "../../../src/WraithXCOD/WraithXCOD/ui"), path.join(__dirname, "ui")].find(p => fs.existsSync(path.join(p, "app.js")));
const server = http.createServer((req, res) => {
  const file = path.resolve(root, new URL(req.url, "http://localhost").pathname.slice(1) || "index.html");
  if (!file.startsWith(path.resolve(root) + path.sep)) return res.writeHead(403).end();
  fs.readFile(file, (err, data) => {
    if (err) return res.writeHead(404).end();
    res.setHeader("Content-Type", ({ ".js": "application/javascript", ".css": "text/css", ".html": "text/html" })[path.extname(file)] || "application/octet-stream"); res.end(data);
  });
});
(async () => {
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  let browser;
  try {
    browser = await chromium.launch({ channel: "msedge", headless: true, args: ["--enable-webgl", "--ignore-gpu-blocklist"] });
    const page = await browser.newPage({ viewport: { width: 1440, height: 960 } }), errors = [];
    page.on("pageerror", e => errors.push(e.message));
    if (process.env.LIBRARY_SHARED === "1") await page.addInitScript(() => {
      // Exercise WebView's shared-buffer path using the existing mock packets.
      let shared, transfer;
      window.sharedTransfers = 0; window.releasedTransfers = 0;
      const webview = {
        addEventListener(name, fn) {
          if (name === "sharedbufferreceived") { shared = fn; return; }
          GreyhoundMock.addEventListener(name, event => {
            const message = event.data, data = message.data;
            if (message.type === "event" && message.name === "preview.begin") { transfer = { meta: data, bytes: new Uint8Array(data.byteLength) }; return; }
            if (message.type === "event" && message.name === "preview.chunk") { transfer.bytes.set(Uint8Array.from(atob(data.data), c => c.charCodeAt(0)), data.offset); return; }
            if (message.type === "event" && message.name === "preview.end") {
              window.sharedTransfers++;
              shared({ additionalData: JSON.stringify({ type: "preview", manifest: transfer.meta }), getBuffer: () => transfer.bytes.buffer }); return;
            }
            fn(event);
          });
        },
        postMessage(message) { GreyhoundMock.postMessage(message); },
        releaseBuffer(buffer) { window.releasedTransfers++; new Uint8Array(buffer).fill(0); }
      };
      window.chrome ||= {};
      Object.defineProperty(window.chrome, "webview", { get: () => window.GreyhoundMock ? webview : null });
    });
    await page.goto(`http://127.0.0.1:${server.address().port}/`);
    await page.locator('#libEmpty [data-click="btnLoad"]').click();
    const ready = count => page.waitForFunction(n => document.querySelectorAll('.library-card[data-state="ready"]').length === n, count);
    const requestCount = () => page.evaluate(() => GreyhoundMock.calls.filter(c => c.cmd === "preview.request").length);
    await ready(12);
    assert.equal(await page.locator("#libraryWorkspace").getAttribute("data-layout"), "grid");
    assert.equal(await page.evaluate(() => S.type), "model");
    assert.equal(await page.locator(".library-card").count(), 12);
    assert.equal(await requestCount(), 12);
    if (process.env.LIBRARY_SHARED === "1") assert.deepEqual(await page.evaluate(() => [sharedTransfers, releasedTransfers]), [12, 12], "shared buffers are released after rendering");
    assert.equal(await page.evaluate(() => new Set(GreyhoundMock.calls.filter(c => c.cmd === "preview.request").map(c => c.args.index)).size), 12);
    assert(await page.locator('.library-card canvas').first().evaluate(canvas => {
      const pixels = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data;
      return pixels.some((n, i) => i % 4 === 3 && n > 0);
    }), "cards contain real rendered pixels");
    await page.locator('.library-card[data-i="0"]').click();
    await page.locator('.library-card[data-i="1"]').click({ modifiers: ["Control"] });
    assert.equal(await page.evaluate(() => S.sel.size), 2);
    assert.equal(await requestCount(), 12, "selection does not cycle the preview or interrupt the grid");
    await page.locator("#libraryNext").click(); await ready(12);
    assert.equal(await page.locator(".library-card").count(), 12);
    assert.equal(await page.locator(".library-card").first().getAttribute("data-i"), "12");
    assert.equal(await page.evaluate(() => S.sel.size), 2, "paging preserves export selection");
    await page.locator('.library-card[data-i="14"] button').click();
    await page.waitForFunction(() => document.querySelector('#previewMessage').classList.contains('hidden'));
    assert.equal(await page.locator("#previewName").textContent(), await page.evaluate(() => rowAt(14).name));
    const inspectedCount = await requestCount();
    if (process.env.LIBRARY_SHARED !== "1") {
      const popupPromise = page.waitForEvent("popup"); await page.locator("#previewPopout").click();
      const popup = await popupPromise; popup.on("pageerror", e => errors.push(e.message));
      await popup.waitForFunction(() => document.querySelector('#previewMessage').classList.contains('hidden'));
      await Promise.all([popup.waitForEvent("close"), page.locator("#previewLibrary").click()]);
    } else await page.locator("#previewLibrary").click();
    await ready(12);
    assert.equal(await page.locator("#libraryPage").inputValue(), "2");
    assert.equal(await requestCount(), inspectedCount, "returning from inspection keeps the current thumbnails");
    await page.locator('.library-card[data-i="23"]').focus(); await page.keyboard.press("ArrowRight");
    assert.equal(await page.evaluate(() => document.activeElement.dataset.i), "24", "keyboard crosses page boundaries");
    await ready(12); await page.locator("#libraryPrev").click(); await ready(12);
    // Page replacement overtakes the previous decode; old results never fill new cards.
    await page.locator("#libraryNext").click(); await page.locator("#libraryNext").click(); await ready(12);
    assert.equal(await page.locator(".library-card").first().getAttribute("data-i"), "36");
    // One decode failure must not stall the rest of the page, and retry must work.
    await page.evaluate(() => {
      const original = GreyhoundMock.postMessage; let fail = true;
      GreyhoundMock.postMessage = msg => {
        if (fail && msg.cmd === 'preview.request') {
          fail = false; GreyhoundMock.calls.push({ cmd: msg.cmd, args: msg.args });
          GreyhoundMock.receive('preview.status', { ...msg.args, status: 'error', message: 'Fixture decode failure' });
        }
        original(msg);
      };
    });
    await page.locator("#libraryNext").click(); await ready(11);
    assert.equal(await page.locator('.library-card[data-state="error"]').count(), 1);
    await page.locator('.library-card[data-state="error"] button').click(); await ready(12);
    // Search invalidates the old generation and resets paging.
    await page.locator("#search").fill("tree"); await page.locator("#search").press("Enter"); await ready(12);
    assert.equal(await page.locator("#libraryPage").inputValue(), "1");
    assert((await page.locator(".library-card-name").allTextContents()).every(name => name.includes("tree")));
    for (const width of [600, 800, 1440]) {
      await page.setViewportSize({ width, height: 960 });
      await page.evaluate(() => new Promise(requestAnimationFrame));
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${width}: no horizontal overflow`);
      assert.equal(await page.locator(".library-card").count(), 12);
    }
    if (process.env.LIBRARY_SCREENSHOT) await page.screenshot({ path: process.env.LIBRARY_SCREENSHOT });
    await page.locator("#libraryPage").fill(await page.locator("#libraryPage").getAttribute("max"));
    await page.locator("#libraryPage").press("Enter");
    await page.waitForFunction(() => [...document.querySelectorAll('.library-card')].every(c => c.dataset.state === 'ready'));
    assert(await page.locator("#libraryNext").isDisabled());
    assert((await page.locator(".library-card").count()) <= 12);
    await page.locator("#search").fill("no_such_asset_987654"); await page.locator("#search").press("Enter");
    await page.locator("#libraryGridEmpty").waitFor({ state: "visible" });
    assert.equal(await page.locator(".library-card").count(), 0);
    await page.locator("#search").fill(""); await page.locator("#search").press("Enter"); await ready(12);
    await page.locator("#libraryNext").click(); await page.locator("#btnClear").click();
    await page.waitForFunction(() => !S.loaded); await page.waitForTimeout(300);
    assert.equal(await page.locator(".library-card").count(), 0);
    await page.reload();
    await page.waitForFunction(() => S.settings.previewlibraryversion === "1");
    assert.equal(await page.locator("#libraryWorkspace").getAttribute("data-layout"), "grid");
    assert.deepEqual(errors, [], "No browser exceptions");
    console.log(`Library grid (${process.env.LIBRARY_SHARED === "1" ? "shared buffer" : "chunked transport"}): passed 12 rendered models, bounded paging, selection, inspection, keyboard, stale decode cancellation, failure/retry, filtering, responsive layout, last/empty pages, unload and persistence.`);
  } finally { if (browser) await browser.close(); await new Promise(resolve => server.close(resolve)); }
})().catch(error => { console.error(error); process.exitCode = 1; });
