from datetime import datetime, timezone

import httpx
import pytest

import rss
from conftest import SAMPLE_ARTICLES

RSS2 = """<?xml version="1.0"?><rss><channel>
<item><title> 記事A </title><link>https://example.com/a</link><pubDate>Mon, 30 Nov 2026 10:00:00 GMT</pubDate><description>&lt;p&gt;要約A&lt;/p&gt;</description></item>
<item><title>リンクなし</title></item>
<item><title>日時なし</title><link>https://example.com/b</link></item>
</channel></rss>"""

RDF = """<?xml version="1.0"?>
<rdf:RDF xmlns="http://purl.org/rss/1.0/" xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns:dc="http://purl.org/dc/elements/1.1/">
<item rdf:about="https://example.com/c"><title>記事C</title><link>https://example.com/c</link><dc:date>2026-12-01T09:00:00+09:00</dc:date></item>
</rdf:RDF>"""


@pytest.mark.parametrize(
    "value, expected",
    [
        ("Mon, 30 Nov 2026 10:00:00 GMT", datetime(2026, 11, 30, 10, 0, tzinfo=timezone.utc)),
        ("2026-12-01T09:00:00+09:00", datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc)),
        ("2026-12-01T09:00:00", datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)),
        ("not a date", None),
        ("", None),
        (None, None),
    ],
)
def test_parse_pub_date(value, expected):
    assert rss.parse_pub_date(value) == expected


def test_filter_recent_articles_keeps_undated_and_drops_old(frozen_now):
    recent, excluded = rss.filter_recent_articles(SAMPLE_ARTICLES, 7)
    titles = [a["title"] for a in recent]
    assert "古い記事のセキュリティ情報" not in titles
    assert "日時のないシステム障害の記事" in titles
    assert excluded == 1
    assert len(recent) == len(SAMPLE_ARTICLES) - 1


def test_fetch_rss_articles_reads_rss2_and_rdf(monkeypatch):
    responses = {
        "https://feed/rss2": httpx.Response(200, text=RSS2),
        "https://feed/rdf": httpx.Response(200, text=RDF),
        "https://feed/404": httpx.Response(404),
    }

    def handler(request):
        if str(request.url) == "https://feed/error":
            raise httpx.ConnectError("boom")
        return responses[str(request.url)]

    real_client = httpx.Client
    monkeypatch.setattr(rss.httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(rss, "RSS_URLS", ["https://feed/rss2", "https://feed/404", "https://feed/error", "https://feed/rdf"])

    articles = rss.fetch_rss_articles()
    core = [{k: a[k] for k in ("title", "url", "pub_date")} for a in articles]
    assert [a["description"] for a in articles] == ["要約A", None, None]
    assert core == [
        {"title": "記事A", "url": "https://example.com/a", "pub_date": "Mon, 30 Nov 2026 10:00:00 GMT"},
        {"title": "日時なし", "url": "https://example.com/b", "pub_date": None},
        {"title": "記事C", "url": "https://example.com/c", "pub_date": "2026-12-01T09:00:00+09:00"},
    ]


@pytest.mark.parametrize(
    "raw, url, expected",
    [
        ("<p><img src='x.png' />本文の要約。</p><br clear='left' />", "https://ascii.jp/1", "本文の要約。"),
        ("[株式会社A]" + chr(10) + "[画像1: https://prcdn.example/a.jpg?w=1&amp;q=2]" + chr(10) + "新製品を発表", "https://prtimes.jp/1", "[株式会社A] 新製品を発表"),
        (
            '<span class="field--name-title">題</span><span class="field--name-uid">user</span>'
            '<div class="shares">シェア</div><div class="field--name-body"><p>本文  です。</p></div><div>著者紹介</div>',
            "https://webtan.impress.co.jp/1",
            "本文 です。",
        ),
        ("[株式会社B]" + chr(10) + "[画像1: https://prcdn.example/b.jpg?width=536&amp;fit=bounds&a...", "https://prtimes.jp/2", "[株式会社B]"),
        ("[株式会社C] 本文。[画像: https://prcdn.example/c.jpg] 続き[表1: https://prtimes.jp/t]", "https://prtimes.jp/3", "[株式会社C] 本文。 続き"),
        ('<a href="https://news.google.com/x">見出し</a>&nbsp;<font>媒体</font>', "https://news.google.com/rss/articles/A", None),
        ("   ", "https://example.com/a", None),
        (None, "https://example.com/a", None),
    ],
)
def test_clean_description(raw, url, expected):
    assert rss.clean_description(raw, url) == expected


def test_clean_description_truncates():
    assert rss.clean_description("あ" * 500, "https://example.com/a") == "あ" * rss.MAX_DESCRIPTION_CHARS
