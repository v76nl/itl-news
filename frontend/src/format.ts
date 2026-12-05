const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const SOURCE_SEPARATOR = ' - ';

export interface ParsedTitle {
  headline: string;
  source: string;
}

/** Googleニュースのタイトル末尾の「 - 媒体名」を、見出しと媒体名に分ける。 */
export function parseTitle(title: string): ParsedTitle {
  const index = title.lastIndexOf(SOURCE_SEPARATOR);
  if (index <= 0) {
    return { headline: title, source: '' };
  }
  return {
    headline: title.slice(0, index).trim(),
    source: title.slice(index + SOURCE_SEPARATOR.length).trim(),
  };
}

/**
 * 見出しと媒体名に分ける。媒体名 (news.json の source) が分かっていれば、タイトル末尾がそれと同じときだけ切り取る。
 * 見出しの途中にある「 - 」で切ってしまわないため。
 */
export function splitTitle(title: string, source?: string): ParsedTitle {
  const parsed = parseTitle(title);
  if (!source || parsed.source === source) {
    return parsed;
  }
  return { headline: title, source };
}

export function formatHourMinute(date: Date): string {
  const hours = String(date.getHours()).padStart(2, '0');
  const minutes = String(date.getMinutes()).padStart(2, '0');
  return `${hours}:${minutes}`;
}

export function formatClockDate(date: Date): string {
  return `${date.getMonth() + 1}/${date.getDate()} ${WEEKDAYS[date.getDay()]}`;
}

/** 今日の記事は時刻だけ、それ以外は日付と時刻を表示する。読めない日時はそのまま返す。 */
export function formatPubDate(dateStr: string): string {
  const date = new Date(dateStr);
  if (isNaN(date.getTime())) return dateStr;

  const now = new Date();
  const isToday =
    date.getFullYear() === now.getFullYear() &&
    date.getMonth() === now.getMonth() &&
    date.getDate() === now.getDate();
  const time = formatHourMinute(date);
  return isToday ? time : `${date.getMonth() + 1}/${date.getDate()} ${time}`;
}

export function escapeHtml(str: string): string {
  return str
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;');
}
