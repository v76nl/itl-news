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
  /** サイネージで回す順 (1から)。回さない記事と、古い news.json では付いていない */
  signage_rank?: number | null;
  /** 分野のタグのキー (backend/src/topic_llm.py の TOPICS)。古い news.json にはない */
  topics?: string[];
}

/** 分野のタグの表示名。並びは backend/src/topic_llm.py の TOPICS と同じ */
const TOPIC_LABELS: Record<string, string> = {
  ai: 'AI',
  tech: '情報技術',
  security: 'セキュリティ',
  law: '法・政策',
  global: '国際',
};

/** 記事の分野のタグの表示名。知らないキーは出さない。 */
export function topicLabels(article: Article): string[] {
  return (article.topics ?? []).flatMap((key) => (key in TOPIC_LABELS ? [TOPIC_LABELS[key]] : []));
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

/** サイネージで回す記事を、回す順に返す。順位がどの記事にも付いていない古い news.json なら、すべての記事をそのまま返す。 */
export function signageArticles(articles: Article[]): Article[] {
  const ranked = articles.filter((article) => typeof article.signage_rank === 'number');
  if (ranked.length === 0) return articles;
  return ranked.sort((a, b) => (a.signage_rank as number) - (b.signage_rank as number));
}
