"""記事タイトルから、一覧・Discord・サイネージに出す見出しを作る。

決まった形の飾り (媒体名・配信元・ページ番号・サイト名・全角英数字) をプログラムで整える。
形がばらばらな飾り (先頭のコーナー名など) は、ローカルLLMで取る (headline_llm.py)。
元のタイトルはDBにそのまま残し、ここで作る見出しは表示にだけ使う。
"""

import re
from typing import Tuple

# 全角の英数字だけを半角にする。NFKC は全角の括弧や「＝」まで半角にし、日本語の見出しとして不自然になるため使わない
_FULLWIDTH_ALNUM = str.maketrans(
    {chr(c): chr(c - 0xFEE0) for c in [*range(ord("０"), ord("９") + 1), *range(ord("Ａ"), ord("Ｚ") + 1), *range(ord("ａ"), ord("ｚ") + 1)]}
)

# 末尾のページ番号: 「（1/2 ページ）」「(1/1)」「（2ページ目）」
_PAGE_MARKER = re.compile(r"\s*[（(]\s*(?:\d+\s*/\s*\d+\s*(?:ページ)?|\d+\s*ページ目)\s*[）)]\s*$")
# 末尾の開示日: 「2026年11月30日(適時開示)」(日経の適時開示の見出しに付く)
_DISCLOSURE_DATE = re.compile(r"\s*\d{4}年\d{1,2}月\d{1,2}日\s*[（(]適時開示[）)]\s*$")

# 末尾に「| サイト名」の形で付く、記事の内容ではないサイト名 (実際の見出しで繰り返し見つかったもの)
SITE_SUFFIXES = (
    "セキュリティニュースのセキュリティ対策Lab",
    "ロイター",
    "全国のニュース",
    "日経会社情報DIGITAL",
)
_SITE_SUFFIX = re.compile(r"\s*[|｜：:]\s*(?:" + "|".join(map(re.escape, SITE_SUFFIXES)) + r")\s*$")

# Yahoo!ニュースは末尾の括弧に配信元 (「（共同通信）」など) を入れる
_PROVIDER = re.compile(r"\s*[（(]([^（）()]{1,30})[）)]\s*$")
YAHOO_SOURCES = ("Yahoo!ニュース", "Yahoo!ファイナンス")


def to_halfwidth_alnum(text: str) -> str:
    return text.translate(_FULLWIDTH_ALNUM)


def clean_headline(title: str, source: str) -> Tuple[str, str]:
    """タイトルと媒体名から、表示用の見出しと媒体名を返す。

    Yahoo!ニュースの配信元は見出しから外し、媒体名の後ろに付ける (「Yahoo!ニュース（共同通信）」)。
    """
    headline = title
    suffix = f" - {source}"
    if source and headline.endswith(suffix):
        headline = headline[: -len(suffix)]
    headline = to_halfwidth_alnum(headline).strip()

    # 飾りが重なっていることがあるため (「…（1/2 ページ） | ロイター」など)、変わらなくなるまで繰り返す
    previous = None
    while previous != headline:
        previous = headline
        headline = _PAGE_MARKER.sub("", headline)
        headline = _SITE_SUFFIX.sub("", headline)
        headline = _DISCLOSURE_DATE.sub("", headline).strip()

    if source in YAHOO_SOURCES:
        match = _PROVIDER.search(headline)
        if match and match.start() > 0:
            headline = headline[: match.start()].strip()
            source = f"{source}（{match.group(1).strip()}）"

    return headline or title, source
