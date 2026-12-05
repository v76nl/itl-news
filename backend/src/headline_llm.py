"""ローカルLLMで、見出しの先頭や末尾にある飾り (コーナー名・連載名・銘柄コードなど) を取る。

決まった形の飾りは headline.py で先に整えておき、ここでは形がばらばらなものだけを扱う。
LLMが言葉を足したり、言い換えたり、途中の言葉を消したりしても表示しないよう、出力が「元の見出しの先頭と
末尾を切っただけ」(元の見出しの連続した一部) のときだけ使い、それ以外は元の見出しのままにする。
"""

import re
from typing import Any, Dict

import httpx

from database import display_fields, get_related_without_headline, update_headlines
from local_llm import unload

SYSTEM_PROMPT = """あなたはニュースの見出しを整える編集者です。
見出しの先頭や末尾に付いた、記事の内容ではない飾りだけを取り除き、残りをそのまま出力してください。
飾りの例: コーナー名・連載名・イベント名 (【流行語大賞】、[みんなのケータイ] など)、銘柄コード (Hmcomm[265A]： など)、連載の回数 (（1） など)、サイト名・番組名
次のものは残してください: [PR]・【PR】・【速報】・【独自】のように記事の性質を示す印、記事の内容に関わる言葉
文字を足したり、言い換えたり、順番を変えたりしないでください。飾りがなければ、見出しをそのまま出力してください。
見出しだけを1行で出力し、説明は書かないでください。"""

# 飾りがありそうな見出しだけをLLMに回す (括弧・区切り記号が先頭か末尾にある、または「：」「｜」を含む)
_CANDIDATE = re.compile(r"^[【\[［〈《＜<]|[】\]］〉》＞>）)]$|[：:｜|]")
# 飾りを取りすぎていないかの目安。元の見出しの半分より短くなったら使わない
MIN_KEPT_RATIO = 0.5
REQUEST_TIMEOUT_SECONDS = 120.0


def is_candidate(headline: str) -> bool:
    return bool(_CANDIDATE.search(headline))


def is_trimmed_only(original: str, refined: str) -> bool:
    """refined が original の先頭と末尾を切っただけ (連続した一部) で、切りすぎていないか。"""
    return bool(refined) and len(refined) >= len(original) * MIN_KEPT_RATIO and refined in original


def _request(headline: str, model: str) -> Dict[str, Any]:
    return {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": headline},
        ],
        "stream": False,
        "think": False,
        "keep_alive": "5m",
        "options": {"temperature": 0, "num_predict": 256},
    }


async def refine(client: httpx.AsyncClient, url: str, model: str, headline: str) -> str:
    """飾りを取った見出しを返す。出力が条件に合わないときは元の見出しを返す。届かないときは httpx.HTTPError を投げる。"""
    response = await client.post(f"{url}/api/chat", json=_request(headline, model))
    response.raise_for_status()
    content = response.json().get("message", {}).get("content", "").strip()
    refined = content.splitlines()[0].strip() if content else ""
    return refined if is_trimmed_only(headline, refined) else headline


async def refine_pending_headlines(url: str, model: str) -> int:
    """関係ありの記事のうち、まだ見出しを整えていないものを整えてDBに記録し、記録した件数を返す。

    飾りがなさそうな見出しは、プログラムで整えたものをそのまま記録する (次回からLLMに回さない)。
    LLMに届かなかった記事は記録せず、次回に回す。
    """
    rows = get_related_without_headline()
    if not rows:
        return 0
    results: Dict[str, str] = {}
    candidates = 0
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS) as client:
        for row in rows:
            headline = display_fields(row)["headline"]
            if not is_candidate(headline):
                results[row["rss_url"]] = headline
                continue
            candidates += 1
            try:
                results[row["rss_url"]] = await refine(client, url, model, headline)
            except (httpx.HTTPError, ValueError):
                continue
        if candidates:
            await unload(client, url, model)
    update_headlines(results)
    print(f"見出しを整えました: {len(results)} / {len(rows)} 件 (ローカルLLMに回したもの {candidates} 件)")
    return len(results)
