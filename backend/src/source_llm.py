"""ローカルLLMで、見慣れないサイトをサイトごとに分類し、DBに記録する (分類の使い方は sources.py)。

分類は記号1文字で答えさせ、記号ごとの出力確率がいちばん高いものを使う。
媒体名が読めない (ハングルなど) サイトは、日本語での名前も出させる。
"""

from typing import Dict, List, Optional

import httpx

from database import get_unchecked_sources, save_source_verdicts
from local_llm import REQUEST_TIMEOUT_SECONDS, chat_request, first_token_probabilities, unload
from sources import CATEGORIES, is_readable

# 分類と、それを答えさせる記号
LETTERS = dict(zip("ABCDE", CATEGORIES))

SYSTEM_PROMPT = "あなたはニュースサイトを見分ける編集者です。渡されたサイトが次のどれにあたるかを、記号1文字だけで答えてください。\n" + "\n".join(
    f"{letter}: {CATEGORIES[category]}" for letter, category in LETTERS.items()
)

NAME_PROMPT = """あなたはニュースサイトを見分ける編集者です。渡されたサイトの、日本語での一般的な名前だけを1行で出力してください。
日本語の名前が広く知られていなければ、英字の名前を出力してください。説明は書かないでください。"""

# 名前として使う長さの上限。説明を書いてしまった出力を使わないため (今の媒体名は最も長いもので19文字)
MAX_NAME_LENGTH = 20


def describe(host: str, name: str, titles: List[str]) -> str:
    lines = [f"媒体名: {name}", f"アドレス: {host}", "見出しの例:"]
    return "\n".join(lines + [f"- {title}" for title in titles])


def read_category(probabilities: Dict[str, float]) -> Optional[str]:
    """記号ごとの確率から、いちばん確率の高い分類を返す。記号で答えなかったときは None。"""
    scored = [(probabilities.get(letter, 0.0), category) for letter, category in LETTERS.items()]
    best_p, best = max(scored)
    return best if best_p > 0 else None


def read_name(content: str) -> Optional[str]:
    """名前の出力から1行目を取り出す。読めない文字を含む、長すぎる、文になっている (「。」がある)、空のときは None。"""
    name = content.strip().splitlines()[0].strip() if content.strip() else ""
    return name if name and len(name) <= MAX_NAME_LENGTH and "。" not in name and is_readable(name) else None


async def classify(client: httpx.AsyncClient, url: str, model: str, host: str, source: Dict) -> Optional[Dict[str, Optional[str]]]:
    """1つのサイトを分類する。記号で答えなかったときは None。届かないときは httpx.HTTPError を投げる。"""
    content = describe(host, source["name"], source["titles"])
    response = await client.post(f"{url}/api/chat", json=chat_request(SYSTEM_PROMPT, content, model, num_predict=1, logprobs=True))
    response.raise_for_status()
    category = read_category(first_token_probabilities(response.json()))
    if category is None:
        return None
    name = None
    if not is_readable(source["name"]):
        response = await client.post(f"{url}/api/chat", json=chat_request(NAME_PROMPT, content, model, num_predict=32))
        response.raise_for_status()
        name = read_name(response.json().get("message", {}).get("content", ""))
    return {"category": category, "name": name, "judged_by": model}


async def classify_pending_sources(url: str, model: str) -> int:
    """まだ分類していないサイトを分類してDBに記録し、記録したサイトの数を返す。

    LLMに届かなかったサイトや、記号で答えなかったサイトは記録せず、次回に回す。
    """
    sources = get_unchecked_sources()
    if not sources:
        return 0
    verdicts: Dict[str, Dict[str, Optional[str]]] = {}
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS) as client:
        for host, source in sources.items():
            try:
                verdict = await classify(client, url, model, host, source)
            except (httpx.HTTPError, ValueError):
                continue
            if verdict is not None:
                verdicts[host] = verdict
        await unload(client, url, model)
    save_source_verdicts(verdicts)
    excluded = sorted(host for host, v in verdicts.items() if v["category"] == "excluded")
    print(f"サイトを分類しました: {len(verdicts)} / {len(sources)} 件 (除くサイト: {', '.join(excluded) or 'なし'})")
    return len(verdicts)
