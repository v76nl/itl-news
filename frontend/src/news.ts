export interface Article {
  title: string;
  url: string;
  pub_date: string;
  reason: string;
  /** 媒体名。古い news.json にはないため、そのときはタイトル末尾から読む */
  source?: string;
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
