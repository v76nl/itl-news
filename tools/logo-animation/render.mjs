// index.html を1コマずつ撮影して音なしの MP4 にし、音を合わせる時刻を cues.json に書き出す
// 使い方: node render.mjs [--fps 60] [--still 秒,秒,...]
//   --still を付けると、動画は作らず、その時点の静止画を out/ に保存する (確認用)
// ブラウザは、Windows では入っている Edge、それ以外では playwright の Chromium を使う
import { spawn } from 'node:child_process';
import { mkdirSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { chromium } from 'playwright-core';

const here = dirname(fileURLToPath(import.meta.url));
const args = process.argv.slice(2);
const option = (name, fallback) => {
  const i = args.indexOf(name);
  return i >= 0 ? args[i + 1] : fallback;
};
const fps = Number(option('--fps', 60));
const stills = option('--still', null)?.split(',').map(Number);
const outDir = join(here, 'out');
mkdirSync(outDir, { recursive: true });

const browser = await chromium.launch(process.platform === 'win32' ? { channel: 'msedge' } : {});
const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
await page.goto(`${pathToFileURL(join(here, 'index.html')).href}?t=0`);
await page.evaluate(() => window.ready);
const canvas = page.locator('canvas');

if (stills) {
  for (const t of stills) {
    await page.evaluate(s => window.seek(s), t);
    await canvas.screenshot({ path: join(outDir, `still_${t.toFixed(2)}.png`) });
  }
  console.log(`静止画 ${stills.length} 枚を out/ に保存しました`);
  await browser.close();
  process.exit(0);
}

const { cues, duration } = await page.evaluate(() => ({ cues: window.cues, duration: window.duration }));
writeFileSync(join(outDir, 'cues.json'), JSON.stringify({ duration, cues }, null, 2));

const ffmpeg = spawn('ffmpeg', [
  '-y', '-v', 'error', '-f', 'image2pipe', '-framerate', String(fps), '-c:v', 'png', '-i', '-',
  '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '14', '-preset', 'slow', '-movflags', '+faststart',
  join(outDir, 'logo_silent.mp4'),
], { stdio: ['pipe', 'ignore', 'inherit'] });
const done = new Promise((ok, fail) => ffmpeg.on('close', code => (code === 0 ? ok() : fail(new Error(`ffmpeg が終了コード ${code} で止まりました`)))));

const frames = Math.round(duration * fps);
for (let i = 0; i < frames; i++) {
  await page.evaluate(s => window.seek(s), i / fps);
  const png = await canvas.screenshot({ type: 'png' });
  if (!ffmpeg.stdin.write(png)) await new Promise(r => ffmpeg.stdin.once('drain', r));
  if (i % (fps * 2) === 0) console.log(`${Math.round((i / frames) * 100)}%`);
}
ffmpeg.stdin.end();
await done;
await browser.close();
console.log('out/logo_silent.mp4 と out/cues.json を書き出しました');
