"""Ollama のローカルLLMで、記事タイトルがiTLに関係あるかを判定する。

文章は生成させず、最初の1トークンが Y か N かの出力確率から「関係ある」の確率を読む。
本番の2次フィルター (main.py) と、判定方式の比較 (judge_ollama.py) の両方で使う。
"""

import math
import os
from typing import Any, Dict, List, Optional

import httpx

from itl_criteria import ITL_CRITERIA

DEFAULT_BASE_URL = "http://localhost:11434"
DEFAULT_MODEL = "gemma4:26b-a4b"
# 「関係ある」の確率がこれ以上なら関係あるとする。評価 (evaluate.py) と同じ値
RELATED_THRESHOLD = 0.5
# 届くかどうかの確認は、待たされないよう短く切る
PING_TIMEOUT_SECONDS = 3.0
# 1件目はモデルの読み込みを待つため長めにとる
REQUEST_TIMEOUT_SECONDS = 120.0

SYSTEM_PROMPT = f"""あなたはニュースの分類器です。{ITL_CRITERIA}

関係あれば Y、関係なければ N の1文字だけで答えてください。"""


def base_url() -> str:
    return os.environ.get("OLLAMA_BASE_URL", DEFAULT_BASE_URL).rstrip("/")


def model_name() -> str:
    return os.environ.get("OLLAMA_MODEL", DEFAULT_MODEL)


def chat_request(system_prompt: str, content: str, model: str, num_predict: int, logprobs: bool = False) -> Dict[str, Any]:
    """Ollama の /api/chat に送る中身。logprobs なら、最初のトークンの候補とその確率も返させる。"""
    request: Dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": content},
        ],
        "stream": False,
        "think": False,
        "keep_alive": "5m",
        "options": {"temperature": 0, "num_predict": num_predict},
    }
    if logprobs:
        request.update(logprobs=True, top_logprobs=20)
    return request


def first_token_probabilities(data: Dict[str, Any]) -> Dict[str, float]:
    """Ollama の応答から、最初のトークンの候補ごとの確率を返す (前後の空白を取り、大文字にしてまとめる)。"""
    first = (data.get("logprobs") or [{}])[0]
    probabilities: Dict[str, float] = {}
    for candidate in first.get("top_logprobs") or []:
        token = candidate["token"].strip().upper()
        probabilities[token] = probabilities.get(token, 0.0) + math.exp(candidate["logprob"])
    return probabilities


def _request(title: str, model: str) -> Dict[str, Any]:
    return chat_request(SYSTEM_PROMPT, title, model, num_predict=1, logprobs=True)


def _read_probability(data: Dict[str, Any]) -> Dict[str, Any]:
    """Ollama の応答から、最初のトークンと「関係ある」の確率 (Y と N の確率の比) を取り出す。"""
    first = (data.get("logprobs") or [{}])[0]
    probabilities = first_token_probabilities(data)
    p_yes, p_no = probabilities.get("Y", 0.0), probabilities.get("N", 0.0)
    covered = p_yes + p_no
    return {
        "token": first.get("token", data.get("message", {}).get("content", "")),
        "p_related": p_yes / covered if covered > 0 else None,
        "coverage": covered,
    }


def judge(client: httpx.Client, url: str, model: str, title: str) -> Dict[str, Optional[float]]:
    """1件のタイトルを判定し、「関係ある」の確率を返す。"""
    response = client.post(f"{url}/api/chat", json=_request(title, model))
    response.raise_for_status()
    return _read_probability(response.json())


async def is_available(url: str, model: str) -> bool:
    """Ollama に届き、モデルが入っているかを確かめる。"""
    try:
        async with httpx.AsyncClient(timeout=PING_TIMEOUT_SECONDS) as client:
            response = await client.get(f"{url}/api/tags")
            response.raise_for_status()
            names = {m.get("name") for m in response.json().get("models", [])}
    except (httpx.HTTPError, ValueError):
        return False
    return model in names


async def unload(client: httpx.AsyncClient, url: str, model: str) -> None:
    """GPUを他の人と共有しているため、終わったモデルはすぐVRAMから外す。"""
    try:
        await client.post(f"{url}/api/generate", json={"model": model, "keep_alive": 0})
    except httpx.HTTPError:
        pass


async def run_local_filter_async(articles: List[Dict[str, Any]], url: str, model: str) -> List[Dict[str, Any]]:
    """記事を1件ずつ判定し、is_related・reason・llm_failed・judged_by を書き込んで返す。"""
    print(f"ローカルLLM ({model}) で {len(articles)} 件を判定します。")
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS) as client:
        for article in articles:
            try:
                response = await client.post(f"{url}/api/chat", json=_request(article["title"], model))
                response.raise_for_status()
                p = _read_probability(response.json())["p_related"]
            except (httpx.HTTPError, ValueError) as e:
                article.update(is_related=False, reason=f"エラーにより判定失敗: {e}", llm_failed=True)
                continue
            if p is None:
                article.update(is_related=False, reason="Y か N で答えなかったため判定失敗", llm_failed=True)
                continue
            article.update(
                is_related=p >= RELATED_THRESHOLD,
                reason=f"関係ある確率 {p:.2f} ({model})",
                llm_failed=False,
                judged_by=model,
            )
        await unload(client, url, model)
    return articles
