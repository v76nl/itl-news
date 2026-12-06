import { chromium } from 'playwright-core';
import { writeFileSync, mkdirSync } from 'fs';
const [, , html, outDir] = process.argv;
mkdirSync(`${outDir}/svg`, { recursive: true });
mkdirSync(`${outDir}/png`, { recursive: true });
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 600, height: 600 } });
await page.goto('file://' + html, { waitUntil: 'networkidle' });
// 一覧ページの designs と svg() を使い、白地・黒地のアイコンを 512px の SVG にする (枠なし)
const icons = await page.evaluate(() =>
  designs.flatMap(d => ['light', 'dark'].map(mode => ({ num: d.num, mode, svg: svg(d, THEMES[mode], 512, false) })))
);
for (const { num, mode, svg } of icons) {
  // 8-2 → cc-8-02-light のように、番号を2桁にそろえる
  const [major, minor] = num.split('-');
  const name = `cc-${major}-${minor.padStart(2, '0')}-${mode}`;
  writeFileSync(`${outDir}/svg/${name}.svg`, svg.replace('<svg ', '<svg xmlns:xlink="http://www.w3.org/1999/xlink" ') + '\n');
  await page.setContent(`<body style="margin:0">${svg}</body>`);
  await page.locator('svg').screenshot({ path: `${outDir}/png/${name}.png`, omitBackground: true });
}
console.log(icons.length);
await browser.close();
