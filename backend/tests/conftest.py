from datetime import datetime, timezone

import pytest

import rss

FROZEN_NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


class FrozenDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return FROZEN_NOW if tz is None else FROZEN_NOW.astimezone(tz)


@pytest.fixture
def frozen_now(monkeypatch):
    """記事の保持日数の判定を、2026-12-01 12:00 UTC 時点に固定する。"""
    monkeypatch.setattr(rss, "datetime", FrozenDatetime)
    return FROZEN_NOW


@pytest.fixture
def backend_dir(tmp_path, monkeypatch):
    """実行時のカレントディレクトリを、一時的な backend/ にする (DB・JSONは相対パスで書き出されるため)。"""
    backend = tmp_path / "backend"
    backend.mkdir()
    (tmp_path / "frontend" / "public").mkdir(parents=True)
    monkeypatch.chdir(backend)
    return backend


SAMPLE_ARTICLES = [
    {"title": "生成AIの新モデルを発表 - ITmedia", "url": "https://news.google.com/rss/articles/AAA", "pub_date": "Mon, 30 Nov 2026 10:00:00 GMT"},
    {"title": "秋サケ漁獲量がほぼ半減", "url": "https://news.web.nhk/a/1", "pub_date": "Mon, 30 Nov 2026 09:00:00 +0900"},
    {"title": "個人情報 約1万件が漏えい", "url": "https://www.itmedia.co.jp/news/1", "pub_date": "2026-11-29T08:00:00+09:00", "description": "委託先の設定ミスで、顧客の氏名などが閲覧できる状態だった。"},
    {"title": "THE MANZAI 2026 決勝", "url": "https://news.livedoor.com/a/2", "pub_date": "Sun, 29 Nov 2026 12:00:00 +0900"},
    {"title": "古い記事のセキュリティ情報", "url": "https://gigazine.net/old", "pub_date": "Mon, 02 Nov 2026 12:00:00 +0900"},
    {"title": "日時のないシステム障害の記事", "url": "https://prtimes.jp/x", "pub_date": None},
    {"title": "生成AIの新モデルを発表 - ITmedia", "url": "https://news.google.com/rss/articles/AAA", "pub_date": "Mon, 30 Nov 2026 10:00:00 GMT"},
]
