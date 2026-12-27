import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterator, List, Optional, Tuple

from config import DB_PATH
from fileio import atomic_write
from headline import clean_headline
from rss import source_name
from selection import SameEvent, pick_for_signage, same_event_from
from sources import apply_verdict, host_of, load_overrides, needs_check

# SQLite の1文に渡せるパラメータ数には上限があるため、IN (...) はこの件数ずつに分ける
IN_CLAUSE_CHUNK = 500

# テーブルを作った後に追加した列と、その型
ADDED_COLUMNS = {
    "resolved_url": "TEXT",
    "description": "TEXT",
    "judged_by": "TEXT",
    "discord_posted_at": "TEXT",
    "headline": "TEXT",
    "recommend_score": "REAL",
    "topics": "TEXT",
}



@contextmanager
def _connect() -> Iterator[sqlite3.Connection]:
    """成功時に commit、例外時に rollback し、最後に必ず接続を閉じる。

    sqlite3.Connection 自体の with は commit / rollback だけで、接続を閉じないため。
    """
    conn = sqlite3.connect(DB_PATH)
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def _chunks(items: List[str]) -> Iterator[List[str]]:
    for i in range(0, len(items), IN_CLAUSE_CHUNK):
        yield items[i:i + IN_CLAUSE_CHUNK]


def _placeholders(items: List[str]) -> str:
    return ",".join("?" * len(items))


def initialize_database():
    """データベースのテーブルを初期化する。"""
    with _connect() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS articles (
                url TEXT PRIMARY KEY,
                resolved_url TEXT,
                title TEXT NOT NULL,
                pub_date TEXT,
                description TEXT,
                judged_by TEXT,
                is_related INTEGER NOT NULL,
                reason TEXT,
                word_filter_passed INTEGER,
                ai_filter_passed INTEGER,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                discord_posted_at TEXT,
                headline TEXT,
                recommend_score REAL,
                topics TEXT
            )
        """)
        # サイトごとの分類 (sources.py)。ホストは元記事URLのもの
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sources (
                host TEXT PRIMARY KEY,
                category TEXT NOT NULL,
                name TEXT,
                judged_by TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)
        # 2つの記事が同じ出来事を伝えているかの判定 (event_llm.py)。a と b は記事のRSSのURLで、a < b
        conn.execute("""
            CREATE TABLE IF NOT EXISTS same_events (
                a TEXT NOT NULL,
                b TEXT NOT NULL,
                p_same REAL NOT NULL,
                judged_by TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (a, b)
            )
        """)
        # 後から追加した列は、既存のDBにもなければ足す
        existing = _columns(conn)
        for column, column_type in ADDED_COLUMNS.items():
            if column not in existing:
                conn.execute(f"ALTER TABLE articles ADD COLUMN {column} {column_type}")


def _columns(conn: sqlite3.Connection) -> set:
    return {row[1] for row in conn.execute("PRAGMA table_info(articles)")}


def filter_cached_urls(urls: List[str]) -> List[str]:
    """すでに対象URLがデータベースに存在するか確認し、未登録のURLのみを返す。"""
    if not urls:
        return []

    existing_urls = set()
    with _connect() as conn:
        for chunk in _chunks(urls):
            rows = conn.execute(f"SELECT url FROM articles WHERE url IN ({_placeholders(chunk)})", chunk)
            existing_urls.update(row[0] for row in rows)

    return [url for url in urls if url not in existing_urls]


def save_articles(articles: List[Dict[str, Any]]):
    """判定済みの記事データを一括してデータベースに保存する。すでにあるURLは上書きしない。"""
    with _connect() as conn:
        for article in articles:
            ai_val = article.get("ai_filter_passed")
            conn.execute("""
                INSERT OR IGNORE INTO articles (url, resolved_url, title, pub_date, description, judged_by, is_related, reason, word_filter_passed, ai_filter_passed)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                article["url"],
                article.get("resolved_url"),
                article["title"],
                article.get("pub_date"),
                article.get("description"),
                article.get("judged_by"),
                1 if article["is_related"] else 0,
                article.get("reason"),
                1 if article.get("word_filter_passed") else 0,
                None if ai_val is None else (1 if ai_val else 0),
            ))


def get_primary_passed_articles() -> List[Dict[str, Any]]:
    """1次フィルターを通った記事を、判定し直すためにURLとタイトルで返す。"""
    with _connect() as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute("SELECT url, title FROM articles WHERE word_filter_passed = 1 ORDER BY created_at, url")
        return [dict(row) for row in rows]


def update_judgments(articles: List[Dict[str, Any]]):
    """判定し直した結果 (is_related・reason・judged_by) で、2次フィルターの結果を上書きする。"""
    with _connect() as conn:
        conn.executemany(
            "UPDATE articles SET is_related = ?, ai_filter_passed = ?, reason = ?, judged_by = ? WHERE url = ?",
            [(int(a["is_related"]), int(a["is_related"]), a["reason"], a["judged_by"], a["url"]) for a in articles],
        )


def get_unresolved_related_urls() -> List[str]:
    """展開済みURLが未設定の関連記事URL一覧を取得する。展開が必要かどうかの判定は呼び出し側で行う。"""
    with _connect() as conn:
        rows = conn.execute("SELECT url FROM articles WHERE is_related = 1 AND resolved_url IS NULL")
        return [row[0] for row in rows]


def update_resolved_urls(url_map: Dict[str, str]):
    """既存の関連記事に展開済みURLを保存する。"""
    if not url_map:
        return
    with _connect() as conn:
        conn.executemany(
            "UPDATE articles SET resolved_url = ? WHERE url = ?",
            [(resolved, original) for original, resolved in url_map.items()]
        )


def get_judgments_by_urls(urls: List[str]) -> Dict[str, Dict[str, Any]]:
    """URLごとの判定結果 (展開済みURL・LLM判定・理由) を返す。DBがなければ新規作成せず空を返す。"""
    if not os.path.exists(DB_PATH) or not urls:
        return {}
    with _connect() as conn:
        conn.row_factory = sqlite3.Row
        resolved_col = "resolved_url" if "resolved_url" in _columns(conn) else "NULL AS resolved_url"
        judgments = {}
        for chunk in _chunks(urls):
            rows = conn.execute(
                f"SELECT url, {resolved_col}, ai_filter_passed, reason FROM articles WHERE url IN ({_placeholders(chunk)})",
                chunk,
            )
            judgments.update((row["url"], dict(row)) for row in rows)
        return judgments


def get_filter_stats() -> Optional[Dict[str, int]]:
    """全件数と1次・2次フィルターの通過件数を返す。テーブルがなければ None を返す。"""
    with _connect() as conn:
        exists = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='articles'").fetchone()
        if not exists:
            return None
        count = lambda where: conn.execute(f"SELECT COUNT(*) FROM articles {where}").fetchone()[0]
        return {
            "total": count(""),
            "word_passed": count("WHERE word_filter_passed = 1"),
            "ai_passed": count("WHERE ai_filter_passed = 1"),
        }


def display_fields(row) -> Dict[str, str]:
    """表示用の見出しと媒体名を返す。row には rss_url・title・headline (LLMで整えた見出し。なければ NULL) が要る。

    媒体名は、Googleニュース経由ならタイトル末尾、それ以外はRSSのURLのホストから決める (展開後のURLでは決められない)。
    """
    headline, source = clean_headline(row["title"], source_name({"url": row["rss_url"], "title": row["title"]}))
    return {"headline": row["headline"] or headline, "source": source}


def _related_missing(column: str) -> List[Dict[str, Any]]:
    """関係ありと判定し、column がまだ NULL の記事を、新しく判定した順に返す。"""
    with _connect() as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            f"SELECT url AS rss_url, title, headline FROM articles WHERE is_related = 1 AND {column} IS NULL ORDER BY created_at DESC"
        )
        return [dict(row) for row in rows]


def _update_column(column: str, values: Dict[str, Any]):
    """記事ごとの値を column に記録する。キーはRSSのURL。"""
    with _connect() as conn:
        conn.executemany(f"UPDATE articles SET {column} = ? WHERE url = ?", [(value, url) for url, value in values.items()])


def get_related_without_headline() -> List[Dict[str, Any]]:
    """関係ありと判定し、まだ見出しを整えていない記事を返す。"""
    return _related_missing("headline")


def update_headlines(headlines: Dict[str, str]):
    """整えた見出しを記録する。キーはRSSのURL。"""
    _update_column("headline", headlines)


def get_related_without_recommend_score() -> List[Dict[str, Any]]:
    """関係ありと判定し、まだおすすめ度を付けていない記事を返す。"""
    return _related_missing("recommend_score")


def update_recommend_scores(scores: Dict[str, float]):
    """おすすめ度を記録する。キーはRSSのURL。"""
    _update_column("recommend_score", scores)


# 分類を頼むときにLLMに見せる、サイトごとの見出しの数
SAMPLE_TITLES_PER_SOURCE = 3


def get_unchecked_sources() -> Dict[str, Dict[str, Any]]:
    """関係ありの記事のサイトのうち、分類が必要でまだ分類していないものを、媒体名と見出しの例とともに返す。

    元記事URLに展開できていない記事はサイトがわからないため、展開されるまで待つ。
    """
    with _connect() as conn:
        conn.row_factory = sqlite3.Row
        checked = {row[0] for row in conn.execute("SELECT host FROM sources")}
        rows = conn.execute(
            "SELECT url AS rss_url, COALESCE(resolved_url, url) AS url, title, headline FROM articles WHERE is_related = 1 ORDER BY created_at DESC"
        ).fetchall()
    sources: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        host = host_of(row["url"])
        if host in checked or not needs_check(host):
            continue
        fields = display_fields(row)
        entry = sources.setdefault(host, {"name": fields["source"], "titles": []})
        if len(entry["titles"]) < SAMPLE_TITLES_PER_SOURCE:
            entry["titles"].append(fields["headline"])
    return sources


def save_source_verdicts(verdicts: Dict[str, Dict[str, Optional[str]]]):
    """サイトごとの分類を記録する。形は {ホスト: {"category", "name", "judged_by"}}。"""
    with _connect() as conn:
        conn.executemany(
            "INSERT OR REPLACE INTO sources (host, category, name, judged_by) VALUES (?, ?, ?, ?)",
            [(host, v["category"], v.get("name"), v.get("judged_by")) for host, v in verdicts.items()],
        )


def get_source_verdicts() -> Dict[str, Dict[str, Optional[str]]]:
    """サイトごとの分類を返す。手で直したファイル (source_overrides.json) にあるものは、そちらを使う。"""
    with _connect() as conn:
        conn.row_factory = sqlite3.Row
        verdicts = {row["host"]: {"category": row["category"], "name": row["name"]} for row in conn.execute("SELECT host, category, name FROM sources")}
    verdicts.update(load_overrides())
    return verdicts


def _shown_fields(row, verdicts: Dict[str, Dict[str, Optional[str]]]) -> Optional[Dict[str, str]]:
    """表示用の見出しと媒体名を返す。サイトの分類で除く記事なら None。row には display_fields の列と url (元記事URL) が要る。"""
    fields = display_fields(row)
    source = apply_verdict(row["url"], fields["source"], verdicts)
    return None if source is None else {**fields, "source": source}


def get_related_articles_for_discord(within_hours: Optional[float], unposted_only: bool = True) -> List[Dict[str, Any]]:
    """Discord に流す記事 (関係ありと判定したもの) を、新しく判定した順に返す。

    within_hours: 直近この時間に判定した記事だけにする。投稿を始める前にたまっていた記事をまとめて流さないため。None なら区切らない
    unposted_only: まだ投稿していない記事だけにする
    """
    conditions = ["is_related = 1"]
    params: List[str] = []
    if unposted_only:
        conditions.append("discord_posted_at IS NULL")
    if within_hours is not None:
        conditions.append("created_at >= datetime('now', ?)")
        params.append(f"-{within_hours} hours")
    with _connect() as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            f"""
            SELECT url AS rss_url, COALESCE(resolved_url, url) AS url, title, pub_date, headline, recommend_score
            FROM articles
            WHERE {" AND ".join(conditions)}
            ORDER BY created_at DESC
            """,
            params,
        ).fetchall()
    verdicts = get_source_verdicts()
    articles = []
    for row in rows:
        fields = _shown_fields(row, verdicts)
        if fields is not None:
            articles.append({**dict(row), **fields})
    return articles


def mark_discord_posted(rss_urls: List[str]):
    """Discord に投稿した記事 (RSSのURLで指定) に、投稿した日時を記録する。"""
    with _connect() as conn:
        for chunk in _chunks(rss_urls):
            conn.execute(
                f"UPDATE articles SET discord_posted_at = CURRENT_TIMESTAMP WHERE url IN ({_placeholders(chunk)})",
                chunk,
            )


def get_same_event_verdicts() -> Dict[Tuple[str, str], float]:
    """記録した「同じ出来事か」の判定を、{(RSSのURL, RSSのURL): 同じ出来事の確率} で返す。"""
    with _connect() as conn:
        return {(a, b): p_same for a, b, p_same in conn.execute("SELECT a, b, p_same FROM same_events")}


def save_same_event_verdicts(verdicts: Dict[Tuple[str, str], float], judged_by: str):
    """「同じ出来事か」の判定を記録する。組は selection.event_pair で作ったもの。"""
    with _connect() as conn:
        conn.executemany(
            "INSERT OR REPLACE INTO same_events (a, b, p_same, judged_by) VALUES (?, ?, ?, ?)",
            [(a, b, p_same, judged_by) for (a, b), p_same in verdicts.items()],
        )


def shown_related_articles(same_event: Optional[SameEvent] = None) -> List[Dict[str, Any]]:
    """一覧・サイネージに出す記事 (関係ありの記事から、サイトの分類で除くものと同じ見出しの2つ目以降を除いたもの) を、新しく判定した順に返す。

    サイネージで回す記事には、回す順を signage_rank (1から) に入れる。ほかは None。
    rss_url (DBのキー) と topics (DBの値のまま。タグを付けていなければ None) も持たせる。
    same_event を渡さなければ、記録した「同じ出来事か」の判定を使う。
    """
    if same_event is None:
        same_event = same_event_from(get_same_event_verdicts())
    verdicts = get_source_verdicts()
    with _connect() as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute("""
            SELECT title, url AS rss_url, COALESCE(resolved_url, url) AS url, pub_date, reason, headline, recommend_score, topics, created_at
            FROM articles
            WHERE is_related = 1
            ORDER BY created_at DESC
        """)
        articles: List[Dict[str, Any]] = []
        seen_headlines = set()
        for row in rows:
            fields = _shown_fields(row, verdicts)
            if fields is None:
                continue
            # 同じニュースが別の経路 (Googleニュース経由と Yahoo!ニュースの直接など) から届くと、URLは違っても
            # 整えた見出しが同じになる。一覧・サイネージ・Discord のどれにも2回出ないよう、ここで1つにする
            if fields["headline"] in seen_headlines:
                continue
            seen_headlines.add(fields["headline"])
            articles.append({**dict(row), **fields})

    # pick_for_signage は記事を写して返すため、何番目の記事かで書き戻す
    numbered = [{**article, "index": i} for i, article in enumerate(articles)]
    ranks = {article["index"]: rank for rank, article in enumerate(pick_for_signage(numbered, same_event=same_event), start=1)}
    for i, article in enumerate(articles):
        article["signage_rank"] = ranks.get(i)
    return articles


def get_signage_articles_without_topics() -> List[Dict[str, Any]]:
    """サイネージで回す記事のうち、まだ分野のタグを付けていないものを返す。"""
    return [article for article in shown_related_articles() if article["signage_rank"] is not None and article["topics"] is None]


def update_topics(topics: Dict[str, List[str]]):
    """分野のタグを、キーをカンマでつないで記録する。どれにも当てはまらなければ空文字。キーはRSSのURL。"""
    _update_column("topics", {url: ",".join(keys) for url, keys in topics.items()})


def export_related_articles_to_json(output_path: str, days: Optional[float] = None):
    """一覧・サイネージに出す記事を JSON に書き出す。

    days を渡すと、判定してから days 日以内の記事と、サイネージで回す記事だけにする (画面が読むファイルを軽くするため)。
    渡さなければ全期間の記事を書き出す。
    """
    shown = shown_related_articles()
    if days is not None:
        # created_at は SQLite の CURRENT_TIMESTAMP (UTC、"YYYY-MM-DD HH:MM:SS") なので、同じ形の文字列で比べる
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
        shown = [article for article in shown if article["signage_rank"] is not None or (article["created_at"] or "") >= cutoff]
    articles = [
        {
            "title": article["title"],
            "url": article["url"],
            "pub_date": article["pub_date"],
            "reason": article["reason"],
            "recommend_score": article["recommend_score"],
            "topics": article["topics"].split(",") if article["topics"] else [],
            "headline": article["headline"],
            "source": article["source"],
            "signage_rank": article["signage_rank"],
        }
        for article in shown
    ]
    atomic_write(output_path, lambda f: json.dump(articles, f, ensure_ascii=False, separators=(",", ":")))
