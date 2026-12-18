"""ローカルLLMで、サイネージと Discord の上位に入る記事どうしが、同じ出来事を伝えているかを判定する。

見出しの2文字ずつの組の重なり (selection.is_similar) では、言い方が大きく違う同じニュースを見落とす。
12/11 のサイネージの20件には、マイクロソフトが AI の安全の法律を求めた話が4件入った (issue #23)。
重なりのしきい値を下げると、別の会社の情報漏えいどうしを同じとみなしてしまうため、意味まで見て判定させる。

上位を選ぶときに出会う組だけを、1組ずつ Y / N で聞き、Y の確率を「同じ出来事の確率」として組ごとに記録する。
候補の見出しを並べて同じものを1つ選ばせるやり方では、同じ出来事の見出しが2つ並ぶと確率が割れ、
12/18 のサイネージでは、米4州が AI 企業を提訴した話が3件残った。
記録した判定は、news.json の書き出しと Discord の投稿で、LLMに聞き直さずに使う。
"""

from typing import Any, Dict, List, Optional, Tuple

import httpx

from database import get_related_articles_for_discord, get_same_event_verdicts, save_same_event_verdicts, shown_related_articles
from local_llm import REQUEST_TIMEOUT_SECONDS, chat_request, first_token_probabilities, unload
from selection import DISCORD_RECENT_HOURS, event_pair, pick_articles, same_event_from

# 判定が入ると上位の顔ぶれが変わり、新しい組に出会う。そのたびに選び直して聞く回数の上限
MAX_ROUNDS = 5

SYSTEM_PROMPT = """あなたはニュースの編集者です。2つの見出しが同じ出来事を伝えていれば Y、違う出来事なら N の1文字だけで答えてください。
同じ出来事とは、同じ時に起きた同じ一つのことです。見出しの言い方や、伝えている媒体が違っても同じ出来事です。
同じ会社や同じ話題でも、別の日の発表、別の会社の情報漏えい、別の国の動きなどは違う出来事です。"""


def build_question(headline: str, other: str) -> str:
    return f"見出し1: {headline}\n見出し2: {other}"


def read_same_event(probabilities: Dict[str, float]) -> Optional[float]:
    """Y と N の確率から、同じ出来事の確率 (Y と N の確率の比) を返す。どちらでも答えなかったときは None。"""
    p_yes, p_no = probabilities.get("Y", 0.0), probabilities.get("N", 0.0)
    return p_yes / (p_yes + p_no) if p_yes + p_no > 0 else None


def _unknown_pairs(verdicts: Dict[Tuple[str, str], float]) -> Dict[str, Tuple[Dict[str, Any], List[Dict[str, Any]]]]:
    """サイネージと Discord の上位を今の判定で選び直し、まだ判定していない組を、候補の記事ごとにまとめて返す。"""
    pending: Dict[str, Tuple[Dict[str, Any], List[Dict[str, Any]]]] = {}
    asked = set()

    def on_unknown(article: Dict[str, Any], other: Dict[str, Any]) -> None:
        pair = event_pair(article, other)
        if pair not in asked:
            asked.add(pair)
            pending.setdefault(article["rss_url"], (article, []))[1].append(other)

    same_event = same_event_from(verdicts, on_unknown)
    shown_related_articles(same_event)
    pick_articles(get_related_articles_for_discord(within_hours=DISCORD_RECENT_HOURS), same_event)
    return pending


async def check_same_events(url: str, model: str) -> int:
    """サイネージと Discord の上位に入る記事どうしで、まだ判定していない組を判定してDBに記録し、記録した組の数を返す。

    LLMに届かなかった組や、記号で答えなかった組は記録せず、次回に回す (それまでは別の出来事とみなす)。
    """
    verdicts = get_same_event_verdicts()
    new: Dict[Tuple[str, str], float] = {}
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS) as client:
        for _ in range(MAX_ROUNDS):
            pending = _unknown_pairs({**verdicts, **new})
            if not pending:
                break
            answered = 0
            for article, others in pending.values():
                for other in others:
                    question = build_question(article["headline"], other["headline"])
                    try:
                        response = await client.post(f"{url}/api/chat", json=chat_request(SYSTEM_PROMPT, question, model, num_predict=1, logprobs=True))
                        response.raise_for_status()
                        p_same = read_same_event(first_token_probabilities(response.json()))
                    except (httpx.HTTPError, ValueError):
                        continue
                    if p_same is None:
                        continue
                    answered += 1
                    new[event_pair(article, other)] = p_same
            if answered == 0:
                break
        await unload(client, url, model)
    save_same_event_verdicts(new, judged_by=model)
    print(f"同じ出来事かを判定しました: {len(new)} 組")
    return len(new)
