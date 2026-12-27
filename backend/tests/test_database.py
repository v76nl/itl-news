import json
import sqlite3

import database as db


def stored(path="news_data.db"):
    conn = sqlite3.connect(path)
    try:
        return conn.execute(
            "SELECT url, resolved_url, title, pub_date, is_related, reason, word_filter_passed, ai_filter_passed FROM articles ORDER BY url"
        ).fetchall()
    finally:
        conn.close()


def test_save_and_query(backend_dir):
    db.initialize_database()
    db.save_articles([
        {"url": "https://news.google.com/rss/articles/A", "title": "A", "pub_date": "d1", "is_related": True, "reason": "r1", "word_filter_passed": True, "ai_filter_passed": True},
        {"url": "https://example.com/b", "title": "B", "pub_date": None, "is_related": False, "reason": "r2", "word_filter_passed": False, "ai_filter_passed": None},
        {"url": "https://example.com/c", "resolved_url": "https://example.com/c2", "title": "C", "is_related": True, "word_filter_passed": True, "ai_filter_passed": True},
    ])
    # 同じURLは上書きしない
    db.save_articles([{"url": "https://example.com/b", "title": "B2", "is_related": True}])

    assert stored() == [
        ("https://example.com/b", None, "B", None, 0, "r2", 0, None),
        ("https://example.com/c", "https://example.com/c2", "C", None, 1, None, 1, 1),
        ("https://news.google.com/rss/articles/A", None, "A", "d1", 1, "r1", 1, 1),
    ]
    assert db.filter_cached_urls([]) == []
    assert db.filter_cached_urls(["https://example.com/b", "https://new/1", "https://new/2"]) == ["https://new/1", "https://new/2"]
    assert db.get_unresolved_related_urls() == ["https://news.google.com/rss/articles/A"]

    db.update_resolved_urls({"https://news.google.com/rss/articles/A": "https://example.com/a"})
    assert db.get_unresolved_related_urls() == []


def test_initialize_adds_new_columns_to_old_schema(backend_dir):
    conn = sqlite3.connect("news_data.db")
    conn.execute("CREATE TABLE articles (url TEXT PRIMARY KEY, title TEXT NOT NULL, pub_date TEXT, is_related INTEGER NOT NULL, reason TEXT, word_filter_passed INTEGER, ai_filter_passed INTEGER, created_at TEXT DEFAULT CURRENT_TIMESTAMP)")
    conn.commit()
    conn.close()
    db.initialize_database()
    conn = sqlite3.connect("news_data.db")
    columns = {row[1] for row in conn.execute("PRAGMA table_info(articles)")}
    conn.close()
    assert {"resolved_url", "description"} <= columns


def test_save_description(backend_dir):
    db.initialize_database()
    db.save_articles([
        {"url": "https://a", "title": "A", "description": "要約", "is_related": False},
        {"url": "https://b", "title": "B", "is_related": False},
    ])
    conn = sqlite3.connect("news_data.db")
    rows = conn.execute("SELECT url, description FROM articles ORDER BY url").fetchall()
    conn.close()
    assert rows == [("https://a", "要約"), ("https://b", None)]


def test_export_related_articles_to_json(backend_dir):
    db.initialize_database()
    db.save_articles([
        {"url": "https://www.itmedia.co.jp/a", "resolved_url": "https://a2", "title": "A", "pub_date": "p", "is_related": True, "reason": "r"},
        {"url": "https://b", "title": "B", "is_related": False},
    ])
    db.export_related_articles_to_json("out/news.json")
    data = json.loads((backend_dir / "out" / "news.json").read_text(encoding="utf-8"))
    assert data == [{"title": "A", "url": "https://a2", "pub_date": "p", "reason": "r", "recommend_score": None, "topics": [], "headline": "A", "source": "ITmedia", "signage_rank": 1}]
    assert not (backend_dir / "out" / "news.json.tmp").exists()


def test_export_merges_same_headline_from_different_routes(backend_dir):
    db.initialize_database()
    db.save_articles([
        {"url": "https://news.google.com/rss/articles/x", "title": "OpenAIがAppleを反訴 - Yahoo!ニュース", "is_related": True},
        {"url": "https://news.yahoo.co.jp/pickup/1?source=rss", "title": "OpenAIがAppleを反訴", "is_related": True},
        {"url": "https://www.itmedia.co.jp/c", "title": "別のニュース", "is_related": True},
    ])
    db.export_related_articles_to_json("out/news.json")
    data = json.loads((backend_dir / "out" / "news.json").read_text(encoding="utf-8"))
    assert sorted(a["headline"] for a in data) == ["OpenAIがAppleを反訴", "別のニュース"]


def test_export_keeps_recent_and_signage_articles_only_when_days_given(backend_dir):
    db.initialize_database()
    db.save_articles([{"url": f"https://www.itmedia.co.jp/{i}", "title": f"記事{i}", "is_related": True} for i in range(25)])
    conn = sqlite3.connect("news_data.db")
    conn.execute("UPDATE articles SET created_at = datetime('now', '-30 days')")
    conn.execute("UPDATE articles SET created_at = datetime('now', '-1 days') WHERE url = 'https://www.itmedia.co.jp/0'")
    conn.commit()
    conn.close()
    db.export_related_articles_to_json("out/news.json", days=14)
    db.export_related_articles_to_json("out/news-archive.json")
    recent = json.loads((backend_dir / "out" / "news.json").read_text(encoding="utf-8"))
    archive = json.loads((backend_dir / "out" / "news-archive.json").read_text(encoding="utf-8"))
    assert len(archive) == 25
    # 直近の記事と、古くてもサイネージで回す記事が残る
    expected = {a["headline"] for a in archive if a["signage_rank"] is not None} | {"記事0"}
    assert {a["headline"] for a in recent} == expected
    assert len(recent) < len(archive)
    assert "\n" not in (backend_dir / "out" / "news.json").read_text(encoding="utf-8")
