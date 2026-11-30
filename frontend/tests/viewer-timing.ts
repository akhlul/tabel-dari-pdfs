/**
 * PDF viewer check: time until a table's page is visible, and whether zooming keeps the page drawn and the
 * spot under the pointer in place.
 *
 *   SESSION=<tdp_session cookie> bun tests/viewer-timing.ts DOC_ID TABLE_ID [screenshot.png]
 *   LATENCY_MS=40 (default) simulates a remote server; 0 = localhost. DPR=2 for a high-density screen.
 *
 * Needs a running server and Playwright's Chromium (bunx playwright-core install chromium).
 */
import { chromium, type Page } from 'playwright-core';

const BASE = process.env.BASE ?? 'http://127.0.0.1:14433';
const [documentId, tableId, screenshotPath] = process.argv.slice(2);
if (!documentId || !tableId || !process.env.SESSION) throw new Error('usage: SESSION=... bun tests/viewer-timing.ts DOC_ID TABLE_ID [shot.png]');

const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({ viewport: { width: 1600, height: 950 }, deviceScaleFactor: Number(process.env.DPR ?? 1) });
await context.addCookies([{ name: 'tdp_session', value: process.env.SESSION, url: BASE }]);
const page = await context.newPage();
const cdp = await context.newCDPSession(page);
const latencyMs = Number(process.env.LATENCY_MS ?? 40);
await cdp.send('Network.enable');
await cdp.send('Network.emulateNetworkConditions', { offline: false, latency: latencyMs, downloadThroughput: 12_500_000, uploadThroughput: 2_500_000 });

const table = await (await fetch(`${BASE}/api/tables/${tableId}`, { headers: { cookie: `tdp_session=${process.env.SESSION}` } })).json();
const pageNumber: number = table.page;

/** share of dark pixels in the page's canvas (0 = not drawn or a white page) */
const inkOnPage = (p: Page) => p.evaluate((n) => {
  const canvas = document.querySelector(`[data-page="${n}"] canvas`) as HTMLCanvasElement | null;
  if (!canvas || !canvas.width) return 0;
  const pixels = canvas.getContext('2d')!.getImageData(0, 0, canvas.width, canvas.height).data;
  let dark = 0;
  for (let i = 0; i < pixels.length; i += 64) if (pixels[i]! < 128) dark++;
  return dark / (pixels.length / 64);
}, pageNumber);

/** where the pane's centre is, as a fraction of the page (to check that zoom keeps it) */
const spotUnderCentre = (p: Page) => p.evaluate((n) => {
  const scroller = document.querySelector('#scroller')!.getBoundingClientRect();
  const el = document.querySelector(`[data-page="${n}"]`)!.getBoundingClientRect();
  return [(scroller.left + scroller.width / 2 - el.left) / el.width, (scroller.top + scroller.height / 2 - el.top) / el.height];
}, pageNumber);

let startedAt = Date.now();
await page.goto(`${BASE}/doc?id=${documentId}&table=${tableId}`);
while ((await inkOnPage(page)) < 0.001) {
  if (Date.now() - startedAt > 60_000) throw new Error(`page ${pageNumber} still blank after 60 s`);
  await page.waitForTimeout(50);
}
console.log(`open -> page ${pageNumber} visible: ${Date.now() - startedAt} ms (latency ${latencyMs} ms)`);
await page.waitForTimeout(1500);

const box = (await page.locator('#scroller').boundingBox())!;
for (const [label, zoom] of [
  ['zoom in button', () => page.click('#zin')],
  ['zoom out button', () => page.click('#zout')],
  ['ctrl+wheel in', async () => { await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2); await page.keyboard.down('Control'); await page.mouse.wheel(0, -200); await page.keyboard.up('Control'); }],
] as const) {
  const before = await spotUnderCentre(page);
  const zoomBefore = await page.textContent('#zlabel');
  startedAt = Date.now();
  await zoom();
  const inkRightAfter = await inkOnPage(page);
  const after = await spotUnderCentre(page);
  const drift = Math.max(Math.abs(after[0]! - before[0]!), Math.abs(after[1]! - before[1]!));
  await page.waitForTimeout(800);
  console.log(`${label}: ${zoomBefore} -> ${await page.textContent('#zlabel')}; page drawn right after: ${inkRightAfter > 0.001}; centre moved ${(drift * 100).toFixed(1)}% of the page`);
}
if (screenshotPath) await page.screenshot({ path: screenshotPath });
await browser.close();
