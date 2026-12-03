// index.html を1コマずつ撮影し、ffmpeg で MP4 にする
// 使い方: node render.mjs [出力.mp4] [--from 秒] [--to 秒] [--fps 30] [--still 秒,秒,...] [--timemap 対応表.json]
//   --still を付けると、動画は作らず、その時点の静止画を frames/ に保存する (確認用)
//   --timemap を付けると、対応表に従って場面ごとに再生の速さを変える (読み上げ版。build_narrated.py が作る)
import { spawn } from 'node:child_process';
import { mkdirSync, readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { chromium } from 'playwright-core';

const here = dirname(fileURLToPath(import.meta.url));
const args = process.argv.slice(2);
const option = (name, fallback) => {
  const i = args.indexOf(name);
  return i >= 0 ? args[i + 1] : fallback;
};
const output = resolve(args.find((a, i) => !a.startsWith('--') && !(i > 0 && args[i - 1].startsWith('--'))) ?? join(here, 'out', 'demo.mp4'));
const fps = Number(option('--fps', 30));
const from = Number(option('--from', 0));
const to = Number(option('--to', 106));
const stills = option('--still', null)?.split(',').map(Number);
// 対応表: 出力の [n0, n1] 秒に、index.html の [o0, o1] 秒を引き伸ばして当てる
const timemap = option('--timemap', null) && JSON.parse(readFileSync(option('--timemap'), 'utf8'));
const toOriginal = n => {
  if (!timemap) return n;
  const seg = timemap.segments.find(s => n < s.n1) ?? timemap.segments.at(-1);
  return seg.o0 + (Math.min(n, seg.n1) - seg.n0) * (seg.o1 - seg.o0) / (seg.n1 - seg.n0);
};
const end = timemap ? timemap.total : to;

// Windows に入っている Edge を使う (ブラウザを別に落とさなくてよい)
const browser = await chromium.launch({ channel: 'msedge' });
const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
await page.goto(pathToFileURL(join(here, 'index.html')).href);
await page.evaluate(() => document.fonts.ready);
// アイコンフォントは使われてから読み込まれるため、全場面を一度表示してから待つ
for (let t = 0; t < to; t += 2) await page.evaluate(s => window.seek(s), t);
await page.evaluate(() => document.fonts.ready);
await page.waitForTimeout(500);

if (stills) {
  mkdirSync(join(here, 'frames'), { recursive: true });
  for (const t of stills) {
    await page.evaluate(s => window.seek(s), t);
    await page.screenshot({ path: join(here, 'frames', `t${String(t).padStart(6, '0')}.png`) });
  }
  console.log(`静止画 ${stills.length} 枚を frames/ に保存しました`);
  await browser.close();
  process.exit(0);
}

mkdirSync(dirname(output), { recursive: true });
const ffmpeg = spawn('ffmpeg', [
  '-y', '-f', 'image2pipe', '-framerate', String(fps), '-c:v', 'png', '-i', '-',
  '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '16', '-preset', 'slow', '-movflags', '+faststart',
  output,
], { stdio: ['pipe', 'inherit', 'inherit'] });

const total = Math.round((end - from) * fps);
for (let i = 0; i < total; i++) {
  await page.evaluate(s => window.seek(s), toOriginal(from + i / fps));
  const png = await page.screenshot({ type: 'png' });
  if (!ffmpeg.stdin.write(png)) await new Promise(r => ffmpeg.stdin.once('drain', r));
  if (i % (fps * 5) === 0) console.log(`${(from + i / fps).toFixed(0)} / ${end.toFixed(0)} 秒`);
}
ffmpeg.stdin.end();
await new Promise(r => ffmpeg.on('close', r));
await browser.close();
console.log(`書き出しました: ${output}`);
