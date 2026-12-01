import asyncio
import os
import re
import unicodedata
from typing import Any, Dict, List
from openai import AsyncOpenAI
from pydantic import BaseModel, Field

# 英字キーワードは前後に英字が続く場合は一致させない (「THE MANZAI」の AI、「Kitchen」の it などを除く)
# AI と IT は英単語の ai / it と区別するため大文字だけに一致させる
_JA_KEYWORDS = r"アプリ|個人情報|プライバシー|セキュリティ|サイバー|データ|通信|ネットワーク|人工知能|開発|システム|ソフトウェア|暗号|流出|脆弱性|漏えい|漏洩|ガジェット|ランサムウェア|不正アクセス|マルウェア|ウイルス|ハッキング|不正プログラム|フィッシング"
_EN_KEYWORDS = r"Google|ChatGPT|OpenAI|Claude|Anthropic|(?-i:AI|IT)"
KEYWORDS_PATTERN = re.compile(
    rf"({_JA_KEYWORDS}|(?<![A-Za-z])(?:{_EN_KEYWORDS})(?![A-Za-z]))",
    re.IGNORECASE,
)

DEFAULT_BATCH_SIZE = 20


class ArticleAnalysisItem(BaseModel):
    """バッチ判定内の1記事分の判定結果"""

    id: int = Field(description="入力で指定された記事の番号 (0始まり)")
    is_related: bool = Field(
        description="記事がITやAI、セキュリティ、データ活用や取扱などに関連している場合はTrue、そうでない場合はFalse"
    )
    reason: str = Field(
        description="判定の理由に関する簡潔な日本語の説明"
    )


class BatchNewsAnalysis(BaseModel):
    """複数記事のバッチ判定結果"""

    results: List[ArticleAnalysisItem] = Field(
        description="入力された全記事に対する判定結果のリスト"
    )


def _strip_code_fence(text: str) -> str:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def _is_daily_quota_error(err_msg: str) -> bool:
    return (
        "free-models-per-day" in err_msg
        or "GenerateRequestsPerDay" in err_msg
        or "PerDay" in err_msg
    )


def _is_transient_error(err: Exception, err_msg: str) -> bool:
    if _is_daily_quota_error(err_msg):
        return False

    status_code = getattr(err, "status_code", None)
    return (
        status_code in [429, 500, 503, 504]
        or "429" in err_msg
        or "503" in err_msg
        or "500" in err_msg
        or "504" in err_msg
        or "Rate limit" in err_msg
        or "rate-limited" in err_msg
        or "UNAVAILABLE" in err_msg
        or "overloaded" in err_msg
        or "high demand" in err_msg
    )


def _mark_batch_failed(batch: List[Dict[str, Any]], reason: str) -> None:
    for article in batch:
        article["is_related"] = False
        article["reason"] = reason
        article["llm_failed"] = True


def _build_client_config() -> tuple[AsyncOpenAI, str, float, int, int, float]:
    gemini_key = os.environ.get("GEMINI_API_KEY")
    openrouter_key = os.environ.get("OPENROUTER_API_KEY")

    if gemini_key:
        model_name = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash-lite")
        print(f"Gemini API (OpenAI互換エンドポイント) を使用します。モデル: {model_name}")
        client = AsyncOpenAI(
            base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
            api_key=gemini_key,
        )

        if os.environ.get("GEMINI_PAID", "false").lower() == "true":
            return client, model_name, 0.1, 5, 3, 2.0

        # 無料枠では RPM 上限を避けるためシーケンシャル実行とする
        post_delay = 12.5 if ("2.5-flash" in model_name and "lite" not in model_name) else 4.5
        return client, model_name, post_delay, 1, 5, 10.0

    if openrouter_key:
        print("OpenRouter API を使用します。")
        client = AsyncOpenAI(
            base_url="https://openrouter.ai/api/v1",
            api_key=openrouter_key,
        )
        return client, "openrouter/free", 0.5, 3, 3, 2.0

    raise ValueError("環境変数 GEMINI_API_KEY または OPENROUTER_API_KEY が設定されていません。")


def run_primary_filter(articles: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    filtered = []
    for article in articles:
        # タイトル内の全角英数字を半角に、半角カタカナを全角に正規化
        normalized_title = unicodedata.normalize("NFKC", article["title"])
        if KEYWORDS_PATTERN.search(normalized_title):
            filtered.append(article)
    return filtered


async def run_secondary_filter_async(articles: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not articles:
        return []

    client, model_name, post_delay, sem_limit, max_retries, initial_retry_delay = _build_client_config()
    batch_size = max(1, int(os.environ.get("LLM_BATCH_SIZE", str(DEFAULT_BATCH_SIZE))))
    batches = [articles[i : i + batch_size] for i in range(0, len(articles), batch_size)]

    print(f"バッチ判定を開始します: {len(articles)} 件 ({len(batches)} バッチ / 最大 {batch_size} 件ずつ)")

    sem = asyncio.Semaphore(sem_limit)
    quota_exhausted = asyncio.Event()

    async def analyze_batch(batch_idx: int, batch: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if quota_exhausted.is_set():
            _mark_batch_failed(batch, "1日の無料枠制限に達したため判定をスキップしました。")
            return batch

        async with sem:
            if quota_exhausted.is_set():
                _mark_batch_failed(batch, "1日の無料枠制限に達したため判定をスキップしました。")
                return batch

            titles_block = "\n".join(f"{idx}: {article['title']}" for idx, article in enumerate(batch))
            prompt = f"以下のニュース記事タイトル (0〜{len(batch) - 1}) をすべて判定してください:\n{titles_block}"

            retry_delay = initial_retry_delay
            for attempt in range(max_retries):
                try:
                    response = await client.chat.completions.create(
                        model=model_name,
                        messages=[
                            {
                                "role": "system",
                                "content": (
                                    "あなたはニュース記事を分類するAIです。提示された各記事が情報技術と社会の関係にまつわっているか判定してください (例: AIの悪用、情報流出)。\n"
                                    "出力は必ず指定されたJSON形式のみとし、Markdownの装飾 (**や```) やJSON以外の説明テキストは一切出力しないでください。\n"
                                    "入力されたすべての番号 (id) について漏れなく結果を返してください。\n"
                                    "期待するJSONフォーマット:\n"
                                    '{"results": [{"id": 0, "is_related": true/false, "reason": "理由の説明"}]}'
                                ),
                            },
                            {
                                "role": "user",
                                "content": prompt,
                            },
                        ],
                        response_format={"type": "json_object"},
                        timeout=45.0,
                    )

                    if not response.choices:
                        raise ValueError("APIレスポンスの choices が空または None です。")

                    json_text = response.choices[0].message.content
                    if not json_text:
                        raise ValueError("APIからの応答が空です。")

                    parsed_result = BatchNewsAnalysis.model_validate_json(_strip_code_fence(json_text))
                    result_map = {item.id: item for item in parsed_result.results}

                    missing_count = 0
                    for idx, article in enumerate(batch):
                        item = result_map.get(idx)
                        if item is not None:
                            article["is_related"] = item.is_related
                            article["reason"] = item.reason
                            article["llm_failed"] = False
                        else:
                            missing_count += 1
                            article["is_related"] = False
                            article["reason"] = "LLM応答に該当記事の判定結果が含まれていませんでした。"
                            article["llm_failed"] = True

                    print(
                        f"バッチ {batch_idx + 1}/{len(batches)} 完了 "
                        f"({len(batch) - missing_count}/{len(batch)} 件判定成功)"
                    )
                    break

                except Exception as e:
                    err_msg = str(e)

                    if _is_daily_quota_error(err_msg):
                        quota_exhausted.set()
                        print(
                            f"1日の無料枠制限に達したため、以降のバッチ判定を中断します "
                            f"(バッチ {batch_idx + 1}/{len(batches)})。"
                        )
                        _mark_batch_failed(batch, "エラーにより判定失敗: 1日の無料枠制限に達しました。")
                        break

                    if _is_transient_error(e, err_msg) and attempt < max_retries - 1:
                        print(
                            f"一時的エラーまたはレートリミットを検出しました ({e})。"
                            f"{retry_delay}秒後に再試行します... (バッチ {batch_idx + 1}/{len(batches)})"
                        )
                        await asyncio.sleep(retry_delay)
                        retry_delay *= 2
                        continue

                    print(f"LLMバッチ判定エラー (バッチ {batch_idx + 1}/{len(batches)}): {e}")
                    _mark_batch_failed(batch, f"エラーにより判定失敗: {e}")
                    break

            if not quota_exhausted.is_set() and batch_idx < len(batches) - 1:
                await asyncio.sleep(post_delay)
            return batch

    tasks = [analyze_batch(idx, batch) for idx, batch in enumerate(batches)]
    batch_results = await asyncio.gather(*tasks)
    return [article for batch in batch_results for article in batch]
