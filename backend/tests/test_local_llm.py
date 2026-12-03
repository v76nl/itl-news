import asyncio
import json
import math

import httpx
import pytest

import local_llm


def chat_response(tokens):
    """最初のトークンの候補を {トークン: 確率} で与えた、Ollama の /api/chat の応答。"""
    top = [{"token": t, "logprob": math.log(p)} for t, p in tokens.items()]
    return {"message": {"content": next(iter(tokens))}, "logprobs": [{"token": next(iter(tokens)), "top_logprobs": top}]}


@pytest.fixture
def fake_ollama(monkeypatch):
    """タイトルごとに決めた応答を返す偽の Ollama。呼ばれたパスを記録する。"""
    state = {"replies": {}, "paths": [], "models": ["gemma4:26b-a4b"]}

    def handler(request):
        state["paths"].append(request.url.path)
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": m} for m in state["models"]]})
        if request.url.path == "/api/generate":
            return httpx.Response(200, json={})
        title = json.loads(request.content)["messages"][-1]["content"]
        reply = state["replies"][title]
        return reply if isinstance(reply, httpx.Response) else httpx.Response(200, json=reply)

    real_client = httpx.AsyncClient
    monkeypatch.setattr(local_llm.httpx, "AsyncClient", lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))
    return state


def test_read_probability_normalizes_yes_and_no():
    result = local_llm._read_probability(chat_response({"Y": 0.6, " n": 0.2, "x": 0.2}))
    assert result["p_related"] == pytest.approx(0.75)
    assert result["coverage"] == pytest.approx(0.8)
    assert local_llm._read_probability({"message": {"content": "?"}})["p_related"] is None


def test_is_available_checks_model(fake_ollama):
    assert asyncio.run(local_llm.is_available("http://o", "gemma4:26b-a4b"))
    assert not asyncio.run(local_llm.is_available("http://o", "other"))


def test_is_available_when_unreachable(monkeypatch):
    def refuse(request):
        raise httpx.ConnectError("refused")

    real_client = httpx.AsyncClient
    monkeypatch.setattr(local_llm.httpx, "AsyncClient", lambda **kw: real_client(transport=httpx.MockTransport(refuse), **kw))
    assert not asyncio.run(local_llm.is_available("http://o", "gemma4:26b-a4b"))


def test_run_local_filter(fake_ollama):
    fake_ollama["replies"] = {
        "関係ある": chat_response({"Y": 0.9, "N": 0.1}),
        "関係ない": chat_response({"N": 0.7, "Y": 0.3}),
        "答えない": chat_response({"x": 1.0}),
        "落ちる": httpx.Response(500),
    }
    articles = [{"title": t} for t in fake_ollama["replies"]]
    result = asyncio.run(local_llm.run_local_filter_async(articles, "http://o", "m"))
    assert [(a["is_related"], a["llm_failed"], a.get("judged_by")) for a in result] == [
        (True, False, "m"),
        (False, False, "m"),
        (False, True, None),
        (False, True, None),
    ]
    assert result[0]["reason"] == "関係ある確率 0.90 (m)"
    # 終わったらモデルをVRAMから外す
    assert fake_ollama["paths"][-1] == "/api/generate"


def test_env_overrides(monkeypatch):
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://localhost:11435/")
    monkeypatch.setenv("OLLAMA_MODEL", "gemma4:12b")
    assert local_llm.base_url() == "http://localhost:11435"
    assert local_llm.model_name() == "gemma4:12b"
