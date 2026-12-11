"""ローカルLLMで、サイネージで回す記事に分野のタグ (AI・情報技術・セキュリティ・法・政策・国際) を付ける。

見出しを読まなくても話題の種類がわかるように、サイネージに出す。
話の中心にある分野を記号1文字で答えさせ、記号ごとの出力確率が TOPIC_THRESHOLD 以上の分野を、確率の高い順に付ける。
分野ごとに当てはまるかを Y / N で聞くやり方では、AIの規制の記事に AI・セキュリティ・法・政策・国際がすべて付くなど、
ほとんどの記事に3〜4個付いて見分けがつかなかった (2026-12-11 のサイネージの20件)。
付けるのはサイネージで回す記事だけにする。サイネージの記事は1日に20件以下しか入れ替わらない。
"""

from typing import Dict, List, Optional

import httpx

from database import get_signage_articles_without_topics, update_topics
from local_llm import REQUEST_TIMEOUT_SECONDS, chat_request, first_token_probabilities, unload

# 分野のキー (news.json に出す) と、LLMに見せる名前と説明。表示名はフロントエンドが持つ
TOPICS: Dict[str, str] = {
    "ai": "AI: AI (人工知能) の技術・サービス・企業・使い方・規制",
    "tech": "情報技術: AI以外の情報技術。ソフトウェア・通信・半導体・プラットフォーム・デジタルの行政サービスなど",
    "security": "セキュリティ: サイバー攻撃・不正アクセス・情報漏えい・脆弱性・ネットの詐欺",
    "law": "法・政策: 法律・規制・判決・訴訟・行政の方針",
    "global": "国際: 外国の出来事や、国どうしの関係",
}
LETTERS = dict(zip("ABCDE", TOPICS))
# この確率以上の分野にタグを付ける。12/11 の20件では、17件は1つの分野が0.9以上で、
# 残りは2つ目の分野が 0.48 (英の身代金支払い禁止: 法・政策とセキュリティ)・0.26・0.10 だった。迷ったときだけ2つ目を付ける
TOPIC_THRESHOLD = 0.25

SYSTEM_PROMPT = "あなたはニュースの編集者です。これから渡す見出しのニュースの、話の中心にある分野を次から1つ選び、記号1文字だけで答えてください。\n" + "\n".join(
    f"{letter}: {TOPICS[key]}" for letter, key in LETTERS.items()
)


def read_topics(probabilities: Dict[str, float]) -> Optional[List[str]]:
    """記号ごとの確率から、TOPIC_THRESHOLD 以上の分野のキーを確率の高い順に返す。記号で答えなかったときは None。"""
    weights = {key: probabilities.get(letter, 0.0) for letter, key in LETTERS.items()}
    total = sum(weights.values())
    if total == 0:
        return None
    ranked = sorted(weights, key=weights.get, reverse=True)
    return [key for key in ranked if weights[key] / total >= TOPIC_THRESHOLD]


async def tag_pending_articles(url: str, model: str) -> int:
    """サイネージで回す記事のうち、まだタグを付けていないものに付けてDBに記録し、記録した件数を返す。

    LLMに届かなかった記事や、記号で答えなかった記事は記録せず、次回に回す。
    """
    rows = get_signage_articles_without_topics()
    if not rows:
        return 0
    tagged: Dict[str, List[str]] = {}
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS) as client:
        for row in rows:
            try:
                response = await client.post(f"{url}/api/chat", json=chat_request(SYSTEM_PROMPT, row["headline"], model, num_predict=1, logprobs=True))
                response.raise_for_status()
                topics = read_topics(first_token_probabilities(response.json()))
            except (httpx.HTTPError, ValueError):
                continue
            if topics is not None:
                tagged[row["rss_url"]] = topics
        await unload(client, url, model)
    update_topics(tagged)
    print(f"分野のタグを付けました: {len(tagged)} / {len(rows)} 件")
    return len(tagged)
