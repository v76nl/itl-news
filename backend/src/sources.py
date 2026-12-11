"""記事のサイト (元記事URLのホスト) の分類と、その分類で記事を除くか、媒体名をどう表示するかを決める。

Googleニュースの検索は、どのサイトの記事でも返すため、海外の個人サイトや投資情報のサイトなども混ざる。
決まった除外リストでは新しいサイトを落としきれないので、見慣れないサイトはローカルLLMでサイトごとに分類し (source_llm.py)、
結果をDBに記録する。LLMの誤りは SOURCE_OVERRIDES_PATH のファイルで上書きする。
"""

import json
import os
import re
from typing import Dict, Optional
from urllib.parse import urlparse

from config import SOURCE_OVERRIDES_PATH
from rss import SOURCE_NAME_BY_HOST

# 分類の名前と、その説明 (LLMへの指示にも使う)
CATEGORIES = {
    "domestic_press": "日本の報道機関・出版社 (全国紙・地方紙・放送局・通信社・業界紙・専門誌、ITやセキュリティの専門メディア、地域のニュースサイト)",
    "public": "官公庁・自治体・大学・研究機関・団体・政党",
    "company": "企業 (自社の発表・ブログ・コラム)",
    "foreign_press": "外国の報道機関 (新聞・放送・通信社) が出す日本語版",
    "excluded": "次のどれか: 個人のブログやSNSの投稿、他のサイトの記事を集めて載せるまとめ・転載・ニュースアプリ、株価・為替・暗号資産などの投資情報のサイト、外国の政府の広報サイト、誰でも投稿できるサイト",
}
# この分類のサイトの記事は、一覧・サイネージ・Discord に出さない
EXCLUDED = "excluded"

# 日本語と英字で読める文字 (ASCII、ひらがな・カタカナ、漢字、全角の記号と英数字、CJKの記号)
_READABLE = re.compile(r"^[\x20-\x7e\u3000-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uff00-\uffef]*$")


def host_of(url: str) -> str:
    return (urlparse(url).hostname or "").lower()


def needs_check(host: str) -> bool:
    """LLMで分類する必要のあるサイトか。

    .jp は日本に住所のある組織しか登録できないため、海外のサイトが混ざる心配が小さい。
    直接取得しているフィードのサイトは、選んで入れたものなので分類しない。
    """
    return bool(host) and not host.endswith(".jp") and host not in SOURCE_NAME_BY_HOST and host != "news.google.com"


def is_readable(name: str) -> bool:
    """媒体名が日本語か英字で読めるか (ハングルなどを含まないか)。"""
    return bool(_READABLE.match(name))


def load_overrides(path: str = SOURCE_OVERRIDES_PATH) -> Dict[str, Dict[str, Optional[str]]]:
    """手で直した分類を読む。形は {ホスト: {"category": 分類, "name": 表示する媒体名 (省略可)}}。ファイルがなければ空。"""
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        overrides = json.load(f)
    for host, entry in overrides.items():
        if entry.get("category") not in CATEGORIES:
            raise ValueError(f"{path} の {host} の category が分類の名前にありません: {entry.get('category')}")
    return {host.lower(): entry for host, entry in overrides.items()}


def apply_verdict(url: str, source: str, verdicts: Dict[str, Dict[str, Optional[str]]]) -> Optional[str]:
    """記事を出すなら表示する媒体名を、除くなら None を返す。

    verdicts はホストごとの分類 ({"category", "name"})。媒体名は、元の名前が読めないときだけ分類で付けた名前に替える。
    """
    verdict = verdicts.get(host_of(url))
    if not verdict:
        return source
    if verdict.get("category") == EXCLUDED:
        return None
    name = verdict.get("name")
    return name if name and not is_readable(source) else source
