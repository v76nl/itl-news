import base64

import pytest

import url_resolver as ur


@pytest.mark.parametrize(
    "url, expected",
    [
        ("https://example.com/a", True),
        ("http://example.com", True),
        ("ftp://example.com", False),
        ("https://localhost/x", False),
        ("https://printer.local/x", False),
        ("https://10.0.0.1/x", False),
        ("https://127.0.0.1/x", False),
        ("https://8.8.8.8/x", True),
        ("not a url", False),
    ],
)
def test_is_safe_public_http_url(url, expected):
    assert ur.is_safe_public_http_url(url) is expected


@pytest.mark.parametrize(
    "url, expected",
    [
        ("https://news.google.com/rss/articles/CBMi?oc=5", True),
        ("https://www.google.com/url?q=https://example.com", True),
        ("https://www.google.co.jp/url?q=https://example.com", True),
        ("https://www.google.com/search?q=x", False),
        ("https://example.com/articles/1", False),
    ],
)
def test_needs_resolution(url, expected):
    assert ur.needs_resolution(url) is expected


def test_extract_google_query_url():
    assert ur.extract_google_query_url("https://www.google.com/url?q=https://example.com/a") == "https://example.com/a"
    assert ur.extract_google_query_url("https://www.google.com/url?url=https://example.com/b") == "https://example.com/b"
    assert ur.extract_google_query_url("https://www.google.com/url?q=http://127.0.0.1/") is None
    assert ur.extract_google_query_url("https://example.com/url?q=https://example.com/a") is None


def test_decode_legacy_google_news_url():
    target = b"https://example.com/news/1"
    raw = b"\x08\x13\x22" + bytes([len(target)]) + target + b"\xd2\x01\x00"
    token = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    assert ur.decode_legacy_google_news_url(f"https://news.google.com/rss/articles/{token}?oc=5") == target.decode()
    assert ur.decode_legacy_google_news_url("https://news.google.com/rss/articles/") is None
    assert ur.decode_legacy_google_news_url("https://example.com/rss/articles/abc") is None


def test_resolve_urls_async_offline_only(monkeypatch):
    async def fail(*_args, **_kwargs):
        raise AssertionError("ネットワークにはアクセスしない")

    monkeypatch.setattr(ur, "_resolve_google_news_article", fail)
    import asyncio

    result = asyncio.run(ur.resolve_urls_async([
        "https://www.google.com/url?q=https://example.com/a",
        "https://example.com/plain",
    ]))
    assert result == {"https://www.google.com/url?q=https://example.com/a": "https://example.com/a"}
