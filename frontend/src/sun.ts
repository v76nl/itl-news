/**
 * サイネージの背景の赤い円を、一日の太陽の動きに合わせて動かす。
 *
 * 朝は右下から昇り、正午ごろに右上の高いところへ来て、夕方は少し左の低いところへ沈む。
 * 夜は画面の下に沈んだまま、日の出の位置へ戻っていく。
 * その軌道の上で、いくつかの周期の違う波を重ねた揺らぎを加え、同じ動きをくり返さないようにする。
 */

// 中央大学 市ヶ谷田町キャンパス (iTL のある場所、新宿区) のおよその緯度・経度
const LATITUDE = 35.694;
const LONGITUDE = 139.737;
const JST_MERIDIAN = 135;

// 画面は 120rem × 67.5rem (signage.css のルートの文字の大きさ)。円の中心の位置を rem で表す
const BASE_CENTER = { x: 103.75, y: 13.75 }; // signage.css の .shape-circle の位置
const SUNRISE_CENTER = { x: 122, y: 70 };
const NOON_HEIGHT = 10;
const SUNSET_CENTER = { x: 92, y: 70 };
const NIGHT_DEPTH = 12; // 真夜中に、地平線 (日の出・日の入りの高さ) からどれだけ沈むか。上の端が画面の下に少しのぞく深さにする
const HORIZON_SCALE = 0.82;

// 揺らぎ: 振れ幅 (rem) と、重ねる波の周期 (秒)
const WOBBLE_REM = 2.4;
const WOBBLE_SCALE = 0.025;
const WOBBLE_PERIODS = [47, 113, 271];

const UPDATE_MS = 1000;

const toRad = (deg: number) => (deg * Math.PI) / 180;
const toDeg = (rad: number) => (rad * 180) / Math.PI;
const lerp = (a: number, b: number, t: number) => a + (b - a) * t;

/** その日の日の出と日の入りの時刻 (0時からの時間数、日本時間)。簡略式なので数分の誤差がある */
export function sunTimes(date: Date): { sunrise: number; sunset: number } {
  const start = new Date(date.getFullYear(), 0, 0);
  const dayOfYear = Math.floor((date.getTime() - start.getTime()) / 86_400_000);
  const declination = toRad(-23.44 * Math.cos(((2 * Math.PI) / 365) * (dayOfYear + 10)));
  const b = ((2 * Math.PI) * (dayOfYear - 81)) / 364;
  const equationOfTimeMinutes = 9.87 * Math.sin(2 * b) - 7.53 * Math.cos(b) - 1.5 * Math.sin(b);
  const solarNoon = 12 - (LONGITUDE - JST_MERIDIAN) / 15 - equationOfTimeMinutes / 60;
  const lat = toRad(LATITUDE);
  // 大気の屈折と太陽の半径の分 (-0.833°) だけ、地平線より下で昇り沈みする
  const cosHourAngle = (Math.sin(toRad(-0.833)) - Math.sin(lat) * Math.sin(declination)) / (Math.cos(lat) * Math.cos(declination));
  const halfDay = toDeg(Math.acos(Math.min(1, Math.max(-1, cosHourAngle)))) / 15;
  return { sunrise: solarNoon - halfDay, sunset: solarNoon + halfDay };
}

/** 時刻から、円の中心 (rem) と大きさを決める */
export function sunPosition(date: Date): { x: number; y: number; scale: number } {
  const { sunrise, sunset } = sunTimes(date);
  const hours = date.getHours() + date.getMinutes() / 60 + date.getSeconds() / 3600;
  if (hours >= sunrise && hours <= sunset) {
    const p = (hours - sunrise) / (sunset - sunrise);
    const height = Math.sin(Math.PI * p);
    return {
      x: lerp(SUNRISE_CENTER.x, SUNSET_CENTER.x, p),
      y: lerp(lerp(SUNRISE_CENTER.y, SUNSET_CENTER.y, p), NOON_HEIGHT, height),
      scale: lerp(HORIZON_SCALE, 1, height),
    };
  }
  // 夜: 日の入りの位置から、地平線の下を通って日の出の位置へ戻る
  const nightLength = 24 - (sunset - sunrise);
  const sinceSunset = (hours - sunset + 24) % 24;
  const q = sinceSunset / nightLength;
  return {
    x: lerp(SUNSET_CENTER.x, SUNRISE_CENTER.x, q),
    y: lerp(SUNSET_CENTER.y, SUNRISE_CENTER.y, q) + NIGHT_DEPTH * Math.sin(Math.PI * q),
    scale: HORIZON_SCALE,
  };
}

/** 周期の違う正弦波を重ねた、-1〜1 のゆっくりした揺らぎ。phase で x・y・大きさの揺れをずらす */
function wobble(seconds: number, phase: number): number {
  const sum = WOBBLE_PERIODS.reduce((acc, period, i) => acc + Math.sin((2 * Math.PI * seconds) / period + phase * (i + 1.7)), 0);
  return sum / WOBBLE_PERIODS.length;
}

/**
 * 円を動かし始める。
 * 動きを減らす設定の人には、揺らぎを付けず、1分ごとに位置だけを合わせる。
 */
export function startSun(circle: HTMLElement): void {
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const interval = reduceMotion ? 60_000 : UPDATE_MS;
  circle.style.transition = reduceMotion ? 'none' : `transform ${UPDATE_MS}ms linear`;

  const update = () => {
    const now = new Date();
    const sun = sunPosition(now);
    const seconds = now.getTime() / 1000;
    const dx = reduceMotion ? 0 : WOBBLE_REM * wobble(seconds, 0);
    const dy = reduceMotion ? 0 : WOBBLE_REM * wobble(seconds, 2.1);
    const ds = reduceMotion ? 0 : WOBBLE_SCALE * wobble(seconds, 4.3);
    circle.style.transform = `translate(${(sun.x - BASE_CENTER.x + dx).toFixed(2)}rem, ${(sun.y - BASE_CENTER.y + dy).toFixed(2)}rem) scale(${(sun.scale + ds).toFixed(3)})`;
  };
  update();
  setInterval(update, interval);
}
