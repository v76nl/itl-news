import asyncio
import json

import httpx
import pytest

import database as db
import headline_llm
from headline import clean_headline, to_halfwidth_alnum


@pytest.mark.parametrize(
    "title, source, expected",
    [
        # Googleニュースの「 - 媒体名」を取る
        ("生成AIの新モデルを発表 - ITmedia", "ITmedia", ("生成AIの新モデルを発表", "ITmedia")),
        # 見出しの途中の「 - 」では切らない
        ("A - B の比較", "ITmedia", ("A - B の比較", "ITmedia")),
        # Yahoo!ニュースの配信元は媒体名の側に移す
        ("マイナアプリに脆弱性（共同通信）", "Yahoo!ニュース", ("マイナアプリに脆弱性", "Yahoo!ニュース（共同通信）")),
        ("米判事、ＡＩ利用を禁止に（ＡＦＰ＝時事）", "Yahoo!ニュース", ("米判事、AI利用を禁止に", "Yahoo!ニュース（AFP＝時事）")),
        # Yahoo!ニュース以外の末尾の括弧は内容の一部なので残す
        ("新サービス（ベータ版）", "PR TIMES", ("新サービス（ベータ版）", "PR TIMES")),
        # ページ番号とサイト名が重なっていても取る
        ("仕組みを解説（1/2 ページ）", "MONOist", ("仕組みを解説", "MONOist")),
        ("日本に漂う所在なさ（2ページ目） - 日経クロステック", "日経クロステック", ("日本に漂う所在なさ", "日経クロステック")),
        ("ルクレ[648A]：ルクレ、AIクラウドを提供 2026年11月30日(適時開示) ：日経会社情報DIGITAL - 日本経済新聞", "日本経済新聞", ("ルクレ[648A]：ルクレ、AIクラウドを提供", "日本経済新聞")),
        ("規制対象の機器契約 | ロイター - Reuters", "Reuters", ("規制対象の機器契約", "Reuters")),
        ("情報漏えいの可能性|セキュリティニュースのセキュリティ対策Lab", "合同会社ロケットボーイズ", ("情報漏えいの可能性", "合同会社ロケットボーイズ")),
        # 飾りしかないときは元のタイトルを使う
        ("（共同通信）", "Yahoo!ニュース", ("（共同通信）", "Yahoo!ニュース")),
    ],
)
def test_clean_headline(title, source, expected):
    assert clean_headline(title, source) == expected


def test_to_halfwidth_alnum_keeps_japanese_punctuation():
    assert to_halfwidth_alnum("ＡＩ・半導体株（前引け）＝続伸、６万円") == "AI・半導体株（前引け）＝続伸、6万円"


@pytest.mark.parametrize(
    "refined, ok",
    [
        ("新サービスを発表", True),  # 先頭の飾りを取っただけ
        ("新しいサービスを発表", False),  # 言い換え
        ("サービスを発表", True),
        ("【速報】新サービス発表", False),  # 途中を消した
        ("発表", False),  # 取りすぎ
        ("", False),
    ],
)
def test_is_trimmed_only(refined, ok):
    assert headline_llm.is_trimmed_only("【速報】新サービスを発表", refined) is ok


def test_is_candidate():
    assert headline_llm.is_candidate("【流行語大賞】AI暴走")
    assert headline_llm.is_candidate("社員に義務付けた企業の結末：Innovative Tech")
    assert not headline_llm.is_candidate("マイナアプリに脆弱性")


@pytest.fixture
def fake_ollama(monkeypatch):
    """見出しごとに決めた返事をする偽の Ollama。"""
    state = {"replies": {}, "asked": []}

    def handler(request):
        if request.url.path == "/api/generate":
            return httpx.Response(200, json={})
        headline = json.loads(request.content)["messages"][-1]["content"]
        state["asked"].append(headline)
        reply = state["replies"][headline]
        return reply if isinstance(reply, httpx.Response) else httpx.Response(200, json={"message": {"content": reply}})

    real_client = httpx.AsyncClient
    monkeypatch.setattr(headline_llm.httpx, "AsyncClient", lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))
    return state


def stored_headlines():
    import sqlite3

    conn = sqlite3.connect("news_data.db")
    rows = dict(conn.execute("SELECT url, headline FROM articles"))
    conn.close()
    return rows


def test_refine_pending_headlines(backend_dir, fake_ollama):
    db.initialize_database()
    db.save_articles([
        {"url": "https://x/1", "title": "【流行語大賞】「AI暴走」専門家が警鐘", "is_related": True},
        {"url": "https://x/2", "title": "[連載]言い換えられる見出し", "is_related": True},
        {"url": "https://x/3", "title": "飾りのない見出し（共同通信）", "is_related": True, "pub_date": None},
        {"url": "https://news.yahoo.co.jp/x/4", "title": "配信元つきの見出し（共同通信）", "is_related": True},
        {"url": "https://x/5", "title": "【届かない】記事の見出しです", "is_related": True},
        {"url": "https://x/6", "title": "【関係ない】記事", "is_related": False},
    ])
    fake_ollama["replies"] = {
        "【流行語大賞】「AI暴走」専門家が警鐘": "「AI暴走」専門家が警鐘",
        "[連載]言い換えられる見出し": "書き換えた見出し",
        "飾りのない見出し（共同通信）": "飾りのない見出し（共同通信）",
        "【届かない】記事の見出しです": httpx.Response(500),
    }

    assert asyncio.run(headline_llm.refine_pending_headlines("http://ollama.test", "m")) == 4
    assert stored_headlines() == {
        "https://x/1": "「AI暴走」専門家が警鐘",
        "https://x/2": "[連載]言い換えられる見出し",  # 条件に合わない出力は使わない
        "https://x/3": "飾りのない見出し（共同通信）",
        "https://news.yahoo.co.jp/x/4": "配信元つきの見出し",  # 飾りがなければLLMに回さない
        "https://x/5": None,  # 届かなかった記事は次回に回す
        "https://x/6": None,
    }
    assert "配信元つきの見出し" not in fake_ollama["asked"]

    # 2回目は、届かなかった記事だけを回す
    fake_ollama["asked"].clear()
    fake_ollama["replies"]["【届かない】記事の見出しです"] = "記事の見出しです"
    asyncio.run(headline_llm.refine_pending_headlines("http://ollama.test", "m"))
    assert fake_ollama["asked"] == ["【届かない】記事の見出しです"]
    assert stored_headlines()["https://x/5"] == "記事の見出しです"
