"""Discord の投稿とまとめの画像に載せる記事を選び、載せる順に並べる。"""

import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Set

from rss import parse_pub_date

# 見出しの2文字ずつの組がこの割合以上重なっていれば、同じニュースとみなす。
# 12/6 の記事で、同じニュースの言い換えは 0.5 以上、別のニュースは 1組を除き 0.5 未満だった
SIMILAR_THRESHOLD = 0.5
# 組がこれより少ない見出しは、1語の重なりだけで SIMILAR_THRESHOLD を超えてしまうため、割合では比べない。
# 実際の見出しは、最も短いものでも14組あった (12/5 の関係ありの96件)
MIN_BIGRAMS = 8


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
    """おすすめ度の高い順に並べ、先に選んだ記事と見出しの似た記事を除く。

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
    return picked
