import asyncio
import json
import math

import httpx
import pytest

import database as db
import event_llm


def reply(probabilities):
    """最初のトークンの候補と確率を持つ、Ollama の応答。"""
    candidates = [{"token": token, "logprob": math.log(p)} for token, p in probabilities.items()]
    return {"message": {"content": ""}, "logprobs": [{"token": candidates[0]["token"], "top_logprobs": candidates}]}


def test_read_same_event_is_ratio_of_yes_to_no():
    assert event_llm.read_same_event({"Y": 0.6, "N": 0.2, "A": 0.2}) == pytest.approx(0.75)
    assert event_llm.read_same_event({"A": 1.0}) is None


def test_build_question_shows_both_headlines():
    assert event_llm.build_question("一", "二") == "見出し1: 一\n見出し2: 二"


def test_check_same_events_drops_paraphrase_from_signage(backend_dir, monkeypatch):
    db.initialize_database()
    headlines = {
        "https://www.itmedia.co.jp/1": "マイクロソフト、AIの安全を守る法整備を政府に要請",
        "https://www.itmedia.co.jp/2": "米MS社長「AIの規制は日常の安全基準より緩い」ルール作り訴え",
        "https://www.itmedia.co.jp/3": "CIA、米AI企業と脅威情報を共有へ",
    }
    db.save_articles([
        {"url": url, "title": title, "pub_date": "Fri, 11 Dec 2026 00:00:00 GMT", "is_related": True} for url, title in headlines.items()
    ])
    db.update_recommend_scores({url: 5.0 - i for i, url in enumerate(headlines)})
    asked = []

    def handler(request):
        if request.url.path == "/api/generate":
            return httpx.Response(200, json={})
        question = json.loads(request.content)["messages"][-1]["content"]
        asked.append(question)
        both = question.replace("見出し1: ", "").replace("見出し2: ", "")
        return httpx.Response(200, json=reply({"Y": 0.95, "N": 0.05} if "マイクロソフト" in both and "MS社長" in both else {"N": 0.9, "Y": 0.1}))

    real_client = httpx.AsyncClient
    monkeypatch.setattr(event_llm.httpx, "AsyncClient", lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))

    assert asyncio.run(event_llm.check_same_events("http://ollama.test", "m")) == 3
    shown = {a["rss_url"]: a["signage_rank"] for a in db.shown_related_articles()}
    assert shown["https://www.itmedia.co.jp/2"] is None
    assert shown["https://www.itmedia.co.jp/1"] is not None
    assert shown["https://www.itmedia.co.jp/3"] is not None

    # 2回目は、記録した判定を使い、聞き直さない
    asked.clear()
    assert asyncio.run(event_llm.check_same_events("http://ollama.test", "m")) == 0
    assert asked == []
