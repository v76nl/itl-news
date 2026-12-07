import './list.css';
import { loadDefaultJapaneseParser } from 'budoux';
import { escapeHtml, formatHourMinute } from './format';
import { displayTitle, fetchNews, type Article } from './news';

const WEEKDAYS_JA = ['日', '月', '火', '水', '木', '金', '土'];
const DAY_MS = 24 * 60 * 60 * 1000;

interface ListItem {
  headline: string;
  source: string;
  url: string;
  date: Date | null;
}

interface DayGroup {
  label: string;
  items: ListItem[];
}

const parser = loadDefaultJapaneseParser();
const app = document.querySelector<HTMLDivElement>('#app')!;

/** 文節の切れ目にだけ改行の候補 (<wbr>) を入れ、単語の途中で折り返さないようにする。 */
function phraseWrapped(text: string): string {
  return parser.parse(text).map(escapeHtml).join('<wbr>');
}

function startOfDay(date: Date): number {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
}

function dayLabel(date: Date, today: number): string {
  const diffDays = Math.round((today - startOfDay(date)) / DAY_MS);
  if (diffDays === 0) return '今日';
  if (diffDays === 1) return '昨日';
  return `${date.getMonth() + 1}月${date.getDate()}日 (${WEEKDAYS_JA[date.getDay()]})`;
}

function toItems(articles: Article[]): ListItem[] {
  const seen = new Set<string>();
  const items: ListItem[] = [];
  for (const article of articles) {
    const { headline, source } = displayTitle(article);
    // 同じニュースが別の経路 (Yahoo!ニュースと元の媒体など) から届くことがあるため、見出しが同じものは1つにする
    if (seen.has(headline)) continue;
    seen.add(headline);
    const date = new Date(article.pub_date);
    items.push({ headline, source, url: article.url, date: isNaN(date.getTime()) ? null : date });
  }
  // 日時の読めない記事は最後に回す
  return items.sort((a, b) => (b.date?.getTime() ?? -Infinity) - (a.date?.getTime() ?? -Infinity));
}

function groupByDay(items: ListItem[]): DayGroup[] {
  const today = startOfDay(new Date());
  const groups: DayGroup[] = [];
  for (const item of items) {
    const label = item.date ? dayLabel(item.date, today) : '日時不明';
    const last = groups[groups.length - 1];
    if (last && last.label === label) {
      last.items.push(item);
    } else {
      groups.push({ label, items: [item] });
    }
  }
  return groups;
}

function renderItem(item: ListItem): string {
  const meta = [item.source, item.date ? formatHourMinute(item.date) : '']
    .filter(Boolean)
    .map(text => `<span>${escapeHtml(text)}</span>`)
    .join('');
  return `
    <li>
      <a class="item" href="${escapeHtml(item.url)}" target="_blank" rel="noopener">
        <h3 class="headline">${phraseWrapped(item.headline)}</h3>
        <p class="meta">${meta}</p>
      </a>
    </li>`;
}

function renderGroups(groups: DayGroup[]): string {
  return groups
    .map(
      group => `
      <section class="day">
        <h2 class="day-label">${escapeHtml(group.label)}</h2>
        <ul class="items">${group.items.map(renderItem).join('')}</ul>
      </section>`
    )
    .join('');
}

function renderState(message: string): string {
  return `<p class="state">${escapeHtml(message)}</p>`;
}

function renderPage(body: string) {
  app.innerHTML = `
    <div class="shape" aria-hidden="true"></div>
    <header class="masthead">
      <span class="mark"><img class="mark-logo" src="./favicon.svg" alt="" width="28" height="28" aria-hidden="true" /><span><span class="mark-accent">i</span>TL News</span></span>
    </header>
    <main class="list">${body}</main>
    <footer class="colophon">
      <p>iTL (情報の仕組み・情報の法・グローバル教養) の学びに関係あるニュースを、AIが毎日選んでいます。AIの判定には誤りもあります</p>
    </footer>`;
}

let lastJson = '';

async function refresh() {
  const articles = await fetchNews();
  if (articles === null) {
    if (lastJson === '') renderPage(renderState('ニュースを読み込めませんでした。時間をおいて開き直してください'));
    return;
  }
  const json = JSON.stringify(articles);
  if (json === lastJson) return;
  lastJson = json;
  const items = toItems(articles);
  renderPage(items.length > 0 ? renderGroups(groupByDay(items)) : renderState('まだニュースがありません'));
}

renderPage(renderState('読み込み中'));
void refresh();
// スマホでは開きっぱなしのタブに戻ってくることが多いため、定期的に読み直す代わりに、画面に戻ったときに読み直す
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'visible') void refresh();
});
