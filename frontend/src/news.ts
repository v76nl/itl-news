import { splitTitle } from './format';

export interface Article {
  title: string;
  url: string;
  pub_date: string;
  reason: string;
  /** 媒体名。古い news.json にはないため、そのときはタイトル末尾から読む */
  source?: string;
  /** 飾り (媒体名・コーナー名など) を取った見出し。古い news.json にはない */
  headline?: string;
}

/** 画面と同じ場所にある news.json を読む。読めないときは null を返す。 */
export async function fetchNews(): Promise<Article[] | null> {
  try {
    const response = await fetch(`${import.meta.env.BASE_URL}news.json?t=${Date.now()}`, { cache: 'no-store' });
    if (!response.ok) {
      return null;
    }

    const contentType = response.headers.get('content-type') || '';
    if (!contentType.includes('application/json')) {
      return null;
    }

    const data = await response.json();
    return Array.isArray(data) ? (data as Article[]) : null;
  } catch {
    return null;
  }
}

/** 表示する見出しと媒体名。整えた見出しがあればそれを使い、なければタイトルから媒体名を切り取る。 */
export function displayTitle(article: Article): { headline: string; source: string } {
  const parsed = splitTitle(article.title, article.source);
  return { headline: article.headline || parsed.headline, source: parsed.source };
}
