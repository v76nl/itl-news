import { chromium } from 'playwright-core';
const [, , html, out] = process.argv;
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 2400, height: 800 }, deviceScaleFactor: 1.5 });
await page.goto('file://' + html, { waitUntil: 'networkidle' });
await page.evaluate(() => document.fonts.ready);
console.log('Inter', await page.evaluate(() => document.fonts.check('700 64px Inter')));
await page.screenshot({ path: out, fullPage: true });
await browser.close();
