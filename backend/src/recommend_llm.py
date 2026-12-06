"""ローカルLLMで、関係ありの記事に「おすすめ度」(iTLの学生におすすめしたい度合い) のスコアを付ける。

関係ありの記事は、判定の「関係ある確率」がほぼ 1.00 にそろい、並べ替えには使えない。
そこで1から5の数字1文字で答えさせ、数字ごとの出力確率から期待値を出して、1.0〜5.0 の連続した値にする。
Discord では、このスコアの高い順に並べる (notify_discord.py)。
"""

from typing import Any, Dict, Optional

import httpx

from database import display_fields, get_related_without_recommend_score, update_recommend_scores
from itl_criteria import ITL_CRITERIA
from local_llm import chat_request, first_token_probabilities, unload

SYSTEM_PROMPT = f"""あなたは大学生向けニュースの編集者です。{ITL_CRITERIA}

これから渡す見出しは、すでに「関係ある」と判定されたものです。iTLの学生に届けたい度合いを、1から5の数字1文字だけで答えてください。
5: 情報の仕組み・情報の法・グローバル教養が交わる問題の核心に直接関わり、社会への影響が大きく、見出しだけで何が起きたかがわかる (例: AIや個人情報をめぐる新しい規制・判決、多くの人に影響する漏えいやサイバー攻撃、生成AIと著作権)
4: iTLの学びにはっきり関わり、見出しで話がわかる
3: 関わりはあるが一般的・周辺的、または影響が小さい (小規模な漏えい、個別の企業の新機能・新サービス)
2: 関わりが薄い (製品の細かな更新、株価や市況、イベントや勉強会・研修の告知、企業の宣伝)、または専門的すぎて見出しから話がわかりにくい
1: 情報が話の一部にとどまり、iTLの学びとはほぼ関係ない"""

LEVELS = range(1, 6)
REQUEST_TIMEOUT_SECONDS = 120.0


def read_score(data: Dict[str, Any]) -> Optional[float]:
    """Ollama の応答から、数字ごとの確率で重み付けした平均を返す。数字で答えなかったときは None。"""
    probabilities = first_token_probabilities(data)
    weights = {level: probabilities.get(str(level), 0.0) for level in LEVELS}
    total = sum(weights.values())
    return sum(level * p for level, p in weights.items()) / total if total > 0 else None


async def score_pending_articles(url: str, model: str) -> int:
    """関係ありの記事のうち、まだスコアのないものにスコアを付けてDBに記録し、記録した件数を返す。

    LLMに届かなかった記事や、数字で答えなかった記事は記録せず、次回に回す。
    """
    rows = get_related_without_recommend_score()
    if not rows:
        return 0
    scores: Dict[str, float] = {}
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS) as client:
        for row in rows:
            headline = display_fields(row)["headline"]
            try:
                response = await client.post(f"{url}/api/chat", json=chat_request(SYSTEM_PROMPT, headline, model, num_predict=1, logprobs=True))
                response.raise_for_status()
                score = read_score(response.json())
            except (httpx.HTTPError, ValueError):
                continue
            if score is not None:
                scores[row["rss_url"]] = score
        await unload(client, url, model)
    update_recommend_scores(scores)
    print(f"おすすめ度を付けました: {len(scores)} / {len(rows)} 件")
    return len(scores)
