from datetime import datetime, timezone

import httpx
import pytest

import survey_feeds as sf

RSS = """<?xml version="1.0"?><rss><channel>
<item><title>AIの記事</title><link>https://a.example/1</link><pubDate>Tue, 01 Dec 2026 10:00:00 GMT</pubDate></item>
<item><title>古い記事</title><link>https://a.example/old</link><pubDate>Sun, 01 Nov 2026 10:00:00 GMT</pubDate></item>
<item><title>日時なし</title><link>https://a.example/2</link></item>
</channel></rss>"""

ATOM = """<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">
<entry><title>AIの記事</title><link href="https://a.example/1"/><updated>2026-11-29T10:00:00+09:00</updated></entry>
<entry><title>著作権の記事</title><link href="https://b.example/1"/><updated>2026-11-30T10:00:00+09:00</updated></entry>
</feed>"""


def test_feed_label():
    google = "https://news.google.com/rss/search?q=%E8%91%97%E4%BD%9C%E6%A8%A9+OR+AI+when%3A2d&hl=ja"
    assert sf.feed_label(google) == "Google検索「著作権 OR AI」"
    assert sf.feed_label("https://rss.itmedia.co.jp/rss/2.0/news_bursts.xml") == "rss.itmedia.co.jp/rss/2.0/news_bursts.xml"


def test_load_candidates(tmp_path):
    path = tmp_path / "c.txt"
    path.write_text("# コメント\n\nA | https://a.example/feed  # 説明\nB|https://b.example/x#frag\n", encoding="utf-8")
    assert sf.load_candidates(str(path)) == {"A": "https://a.example/feed", "B": "https://b.example/x#frag"}

    path.write_text("名前だけ\n", encoding="utf-8")
    with pytest.raises(ValueError):
        sf.load_candidates(str(path))


def test_parse_feed_items_rss_and_atom():
    assert [(t, u) for t, u, _ in sf.parse_feed_items(RSS.encode())] == [
        ("AIの記事", "https://a.example/1"), ("古い記事", "https://a.example/old"), ("日時なし", "https://a.example/2"),
    ]
    atom = sf.parse_feed_items(ATOM.encode())
    assert atom[1][:2] == ("著作権の記事", "https://b.example/1")
    assert atom[1][2] == datetime(2026, 11, 30, 1, 0, tzinfo=timezone.utc)


def test_collect_merges_urls_and_drops_old(monkeypatch):
    monkeypatch.setattr(sf, "datetime", type("Fixed", (datetime,), {"now": classmethod(lambda cls, tz=None: datetime(2026, 12, 2, tzinfo=timezone.utc))}))

    def handler(request):
        return {"https://feed/rss": httpx.Response(200, text=RSS), "https://feed/atom": httpx.Response(200, text=ATOM)}.get(str(request.url), httpx.Response(404))

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        articles, stats = sf.collect({"R": "https://feed/rss", "A": "https://feed/atom", "X": "https://feed/none"}, 7, client)

    assert articles["https://a.example/1"]["feeds"] == ["R", "A"]
    assert "https://a.example/old" not in articles
    assert stats["R"]["items"] == 2 and stats["A"]["items"] == 2
    assert stats["A"]["span_days"] == pytest.approx(1.0)
    assert stats["X"]["items"] == 0 and "error" in stats["X"]


def test_summarize_counts_new_related_by_title():
    data = {
        "stats": {
            "現行: 今": {"span_days": 2.0},
            "候補": {"span_days": 1.0},
        },
        "articles": [
            {"id": 1, "title": "AIの新モデル - ITmedia", "feeds": ["現行: 今"]},
            {"id": 2, "title": "AIの新モデル", "feeds": ["候補"]},  # 今のフィードと同じ記事 (別URL)
            {"id": 3, "title": "著作権の判決", "feeds": ["候補"]},
            {"id": 4, "title": "セール情報", "feeds": ["候補", "現行: 今"]},
        ],
    }
    probs = {"1": 0.9, "2": 0.9, "3": 0.8, "4": 0.1}
    rows = {r["feed"]: r for r in sf.summarize(data, probs)}

    assert rows["候補"]["items"] == 3
    assert rows["候補"]["related_rate"] == pytest.approx(2 / 3)
    assert rows["候補"]["related_per_day"] == 2.0
    assert rows["候補"]["new_related_per_day"] == 1.0
    assert rows["現行: 今"]["per_day"] == 1.0
    assert rows["現行: 今"]["new_related_per_day"] is None
