"""Discord の投稿・まとめの画像・サイネージに載せる記事を選び、載せる順に並べる。"""

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Set

from rss import parse_pub_date

# 見出しの2文字ずつの組がこの割合以上重なっていれば、同じニュースとみなす。
# 12/6 の記事で、同じニュースの言い換えは 0.5 以上、別のニュースは 1組を除き 0.5 未満だった
SIMILAR_THRESHOLD = 0.5
# 組がこれより少ない見出しは、1語の重なりだけで SIMILAR_THRESHOLD を超えてしまうため、割合では比べない。
# 実際の見出しは、最も短いものでも14組あった (12/5 の関係ありの96件)
MIN_BIGRAMS = 8

# Discord の1回の投稿に並べる記事の数。残りは件数だけ出し、一覧ページに誘導する
MAX_LISTED = 10
# サイバー攻撃・情報漏えいの記事は数が多く、おすすめ度も高く付きやすいため、上位 MAX_LISTED 件に入れるのはこの件数までにする。
# 2026-12-07 の朝は、Discord に流した125件のうち60件がこの話題で、上位10件がすべてこれで埋まった
MAX_SECURITY_LISTED = 3
# サイネージで回す記事の数。10秒ずつで一巡が約3分半になり、休み時間に前を通る人の目に何度か入る。
# すべての記事 (12/11 で1,928件) を回していたときは一巡に5.4時間かかり、目に入るのはほぼ無作為な1枚だった
SIGNAGE_COUNT = 20
# サイネージの候補にする記事の公開からの時間。毎朝1回の実行で、前日の朝からの記事が残るようにする
SIGNAGE_RECENT_HOURS = 48
# サイネージで回す記事のうち、サイバー攻撃・情報漏えいの記事の上限。Discord の上位 (MAX_LISTED 件中 MAX_SECURITY_LISTED 件) と同じ割合にする
SIGNAGE_MAX_SECURITY = SIGNAGE_COUNT * MAX_SECURITY_LISTED // MAX_LISTED
# 見出しにこのどれかがあれば、サイバー攻撃・情報漏えいの記事とみなす。
# 2026-12-07 の朝の125件で、当てはまった60件はすべてこの話題で、当てはまらなかった記事にこの話題のものはなかった
SECURITY_PATTERN = re.compile(r"サイバー|不正アクセス|漏え?い|漏洩|流出|ハッカー|ハッキング|ランサム|フィッシング|マルウェア|脆弱性|ゼロデイ|情報窃取|不正ログイン|DDoS|セキュリティ侵害", re.IGNORECASE)


def _bigrams(text: str) -> Set[str]:
    chars = re.sub(r"[\W_]", "", text.lower())
    return {chars[i:i + 2] for i in range(len(chars) - 1)}


def is_similar(a: str, b: str) -> bool:
    """2つの見出しが同じニュースを別の言い方で書いたものらしいか (2文字ずつの組の重なりで見る)。"""
    a_grams, b_grams = _bigrams(a), _bigrams(b)
    if min(len(a_grams), len(b_grams)) < MIN_BIGRAMS:
        return a == b
    return len(a_grams & b_grams) / min(len(a_grams), len(b_grams)) >= SIMILAR_THRESHOLD


def pick_articles(articles: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """おすすめ度の高い順に並べ、先に選んだ記事と見出しの似た記事を除く。上位では、サイバー攻撃・情報漏えいの記事を絞る。

    スコアが同じなら公開日時の新しい順にし、スコアのない記事と日時の読めない記事は後ろに回す。
    """
    oldest = datetime.min.replace(tzinfo=timezone.utc)
    candidates = [{**article, "published": parse_pub_date(article["pub_date"])} for article in articles]
    candidates.sort(key=lambda a: a["published"] or oldest, reverse=True)
    candidates.sort(key=lambda a: a.get("recommend_score") if a.get("recommend_score") is not None else float("-inf"), reverse=True)
    picked: List[Dict[str, Any]] = []
    for article in candidates:
        if not any(is_similar(article["headline"], other["headline"]) for other in picked):
            picked.append(article)
    return _limit_security_in_top(picked, MAX_LISTED, MAX_SECURITY_LISTED)


def is_security(headline: str) -> bool:
    return SECURITY_PATTERN.search(headline) is not None


def _limit_security_in_top(picked: List[Dict[str, Any]], limit: int, max_security: int) -> List[Dict[str, Any]]:
    """上位 limit 件のうち、サイバー攻撃・情報漏えいの記事を max_security 件までにする。

    上限を超えた記事は、上位の後ろに元の順のまま回す。
    """
    top: List[Dict[str, Any]] = []
    security_count = 0
    for article in picked:
        if len(top) == limit:
            break
        if is_security(article["headline"]):
            if security_count == max_security:
                continue
            security_count += 1
        top.append(article)
    chosen = {id(article) for article in top}
    return top + [article for article in picked if id(article) not in chosen]


def _spread_security(articles: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """サイバー攻撃・情報漏えいの記事が続かないよう、続いた記事を次のほかの話題の記事の後ろに回す。

    ほかの話題の記事が足りず、続けるしかない記事は最後にまとめる。
    """
    ordered: List[Dict[str, Any]] = []
    waiting: List[Dict[str, Any]] = []
    for article in articles:
        if is_security(article["headline"]):
            if ordered and is_security(ordered[-1]["headline"]):
                waiting.append(article)
            else:
                ordered.append(article)
        else:
            ordered.append(article)
            if waiting:
                ordered.append(waiting.pop(0))
    return ordered + waiting


def pick_for_signage(articles: List[Dict[str, Any]], now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """サイネージで回す記事を選び、回す順に並べる。

    直近 SIGNAGE_RECENT_HOURS 時間に公開された記事から pick_articles と同じ選び方で SIGNAGE_COUNT 件を選び、
    サイバー攻撃・情報漏えいの記事は SIGNAGE_MAX_SECURITY 件までにして、続けて出ないように並べる。
    直近の記事が SIGNAGE_COUNT 件に満たないとき (朝の実行が止まっていたときなど) は、新しい順に SIGNAGE_COUNT 件を候補にする。
    """
    oldest = datetime.min.replace(tzinfo=timezone.utc)
    since = (now or datetime.now(timezone.utc)) - timedelta(hours=SIGNAGE_RECENT_HOURS)
    dated = [(parse_pub_date(article["pub_date"]), article) for article in articles]
    recent = [article for published, article in dated if published is not None and published >= since]
    if len(recent) < SIGNAGE_COUNT:
        dated.sort(key=lambda pair: pair[0] or oldest, reverse=True)
        recent = [article for _, article in dated[:SIGNAGE_COUNT]]
    picked = pick_articles(recent)
    top = _limit_security_in_top(picked, SIGNAGE_COUNT, SIGNAGE_MAX_SECURITY)[:SIGNAGE_COUNT]
    return _spread_security(top)
