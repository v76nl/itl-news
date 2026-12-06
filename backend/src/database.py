import json
import os
import sqlite3
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional

from config import DB_PATH
from fileio import atomic_write
from headline import clean_headline
from rss import source_name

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
                recommend_score REAL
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


def get_related_without_headline() -> List[Dict[str, Any]]:
    """関係ありと判定し、まだ見出しを整えていない記事を返す。"""
    with _connect() as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT url AS rss_url, title, headline FROM articles WHERE is_related = 1 AND headline IS NULL ORDER BY created_at DESC"
        )
        return [dict(row) for row in rows]


def update_headlines(headlines: Dict[str, str]):
    """整えた見出しを記録する。キーはRSSのURL。"""
    with _connect() as conn:
        conn.executemany("UPDATE articles SET headline = ? WHERE url = ?", [(h, url) for url, h in headlines.items()])


def get_related_without_recommend_score() -> List[Dict[str, Any]]:
    """関係ありと判定し、まだおすすめ度を付けていない記事を返す。"""
    with _connect() as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT url AS rss_url, title, headline FROM articles WHERE is_related = 1 AND recommend_score IS NULL ORDER BY created_at DESC"
        )
        return [dict(row) for row in rows]


def update_recommend_scores(scores: Dict[str, float]):
    """おすすめ度を記録する。キーはRSSのURL。"""
    with _connect() as conn:
        conn.executemany("UPDATE articles SET recommend_score = ? WHERE url = ?", [(score, url) for url, score in scores.items()])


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
        )
        return [{**dict(row), **display_fields(row)} for row in rows]


def mark_discord_posted(rss_urls: List[str]):
    """Discord に投稿した記事 (RSSのURLで指定) に、投稿した日時を記録する。"""
    with _connect() as conn:
        for chunk in _chunks(rss_urls):
            conn.execute(
                f"UPDATE articles SET discord_posted_at = CURRENT_TIMESTAMP WHERE url IN ({_placeholders(chunk)})",
                chunk,
            )


def export_related_articles_to_json(output_path: str):
    with _connect() as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute("""
            SELECT title, url AS rss_url, COALESCE(resolved_url, url) AS url, pub_date, reason, headline, recommend_score
            FROM articles
            WHERE is_related = 1
            ORDER BY created_at DESC
        """)
        articles_list = []
        seen_headlines = set()
        for row in rows:
            fields = display_fields(row)
            # 同じニュースが別の経路 (Googleニュース経由と Yahoo!ニュースの直接など) から届くと、URLは違っても
            # 整えた見出しが同じになる。一覧・サイネージ・Discord のどれにも2回出ないよう、ここで1つにする
            if fields["headline"] in seen_headlines:
                continue
            seen_headlines.add(fields["headline"])
            articles_list.append({
                "title": row["title"],
                "url": row["url"],
                "pub_date": row["pub_date"],
                "reason": row["reason"],
                "recommend_score": row["recommend_score"],
                **fields,
            })

    atomic_write(output_path, lambda f: json.dump(articles_list, f, ensure_ascii=False, indent=4))
