import asyncio
import os
import re
import unicodedata
from dataclasses import dataclass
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


# 1日の上限に達したエラー。再試行しても回復しないため、残りのバッチも打ち切る
_DAILY_QUOTA_MARKERS = ("free-models-per-day", "PerDay")
_TRANSIENT_STATUS_CODES = {429, 500, 503, 504}
# status_code を持たない例外のための予備判定。数字は単語として現れた場合だけ見る (「15000 tokens」の 500 に反応しないように)
_TRANSIENT_CODE_IN_MESSAGE = re.compile(r"\b(?:429|500|503|504)\b")
_TRANSIENT_PHRASES = ("Rate limit", "rate-limited", "UNAVAILABLE", "overloaded", "high demand")

QUOTA_SKIP_REASON = "1日の無料枠制限に達したため判定をスキップしました。"
QUOTA_FAIL_REASON = "エラーにより判定失敗: 1日の無料枠制限に達しました。"
MISSING_RESULT_REASON = "LLM応答に該当記事の判定結果が含まれていませんでした。"

# 判定基準のあとに付ける、応答の形式の指示
JSON_FORMAT_INSTRUCTIONS = (
    "出力は必ず指定されたJSON形式のみとし、Markdownの装飾 (**や```) やJSON以外の説明テキストは一切出力しないでください。\n"
    "入力されたすべての番号 (id) について漏れなく結果を返してください。\n"
    "期待するJSONフォーマット:\n"
    '{"results": [{"id": 0, "is_related": true/false, "reason": "理由の説明"}]}'
)

SYSTEM_PROMPT = (
    "あなたはニュース記事を分類するAIです。提示された各記事が情報技術と社会の関係にまつわっているか判定してください (例: AIの悪用、情報流出)。\n"
    + JSON_FORMAT_INSTRUCTIONS
)

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_GEMINI_MODEL = "gemini-2.5-flash-lite"
OPENROUTER_MODEL = "openrouter/free"
REQUEST_TIMEOUT_SECONDS = 45.0

# 無料枠の1分あたりのリクエスト上限を超えないよう、運用しながら決めた待機秒数。2.5-flash は上限が低いため長くとる
GEMINI_FREE_INTERVAL_SECONDS = 4.5
GEMINI_FREE_FLASH_INTERVAL_SECONDS = 12.5


@dataclass
class LLMConfig:
    client: AsyncOpenAI
    model: str
    post_delay: float  # バッチを1つ終えてから次を送るまでの待機秒数
    concurrency: int
    max_retries: int
    initial_retry_delay: float  # 一時的エラーの再試行の初回待機秒数 (以降は倍にする)


def _is_daily_quota_error(err_msg: str) -> bool:
    return any(marker in err_msg for marker in _DAILY_QUOTA_MARKERS)


def _is_transient_error(err: Exception, err_msg: str) -> bool:
    if _is_daily_quota_error(err_msg):
        return False
    if getattr(err, "status_code", None) in _TRANSIENT_STATUS_CODES:
        return True
    return bool(_TRANSIENT_CODE_IN_MESSAGE.search(err_msg)) or any(p in err_msg for p in _TRANSIENT_PHRASES)


def _mark_batch_failed(batch: List[Dict[str, Any]], reason: str) -> None:
    for article in batch:
        article["is_related"] = False
        article["reason"] = reason
        article["llm_failed"] = True


def _gemini_free_interval(model: str) -> float:
    is_full_flash = "2.5-flash" in model and "lite" not in model
    return GEMINI_FREE_FLASH_INTERVAL_SECONDS if is_full_flash else GEMINI_FREE_INTERVAL_SECONDS


def has_api_key() -> bool:
    return bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("OPENROUTER_API_KEY"))


def _build_llm_config() -> LLMConfig:
    gemini_key = os.environ.get("GEMINI_API_KEY")
    openrouter_key = os.environ.get("OPENROUTER_API_KEY")

    if gemini_key:
        model = os.environ.get("GEMINI_MODEL", DEFAULT_GEMINI_MODEL)
        print(f"Gemini API (OpenAI互換エンドポイント) を使用します。モデル: {model}")
        client = AsyncOpenAI(base_url=GEMINI_BASE_URL, api_key=gemini_key)
        if os.environ.get("GEMINI_PAID", "false").lower() == "true":
            return LLMConfig(client, model, post_delay=0.1, concurrency=5, max_retries=3, initial_retry_delay=2.0)
        # 無料枠ではリクエスト上限を避けるため1件ずつ順に送る
        return LLMConfig(client, model, post_delay=_gemini_free_interval(model), concurrency=1, max_retries=5, initial_retry_delay=10.0)

    if openrouter_key:
        print("OpenRouter API を使用します。")
        client = AsyncOpenAI(base_url=OPENROUTER_BASE_URL, api_key=openrouter_key)
        return LLMConfig(client, OPENROUTER_MODEL, post_delay=0.5, concurrency=3, max_retries=3, initial_retry_delay=2.0)

    raise ValueError("環境変数 GEMINI_API_KEY または OPENROUTER_API_KEY が設定されていません。")


def run_primary_filter(articles: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    filtered = []
    for article in articles:
        # タイトル内の全角英数字を半角に、半角カタカナを全角に正規化
        normalized_title = unicodedata.normalize("NFKC", article["title"])
        if KEYWORDS_PATTERN.search(normalized_title):
            filtered.append(article)
    return filtered


def _build_messages(batch: List[Dict[str, Any]], system_prompt: str = SYSTEM_PROMPT) -> List[Dict[str, str]]:
    titles_block = "\n".join(f"{idx}: {article['title']}" for idx, article in enumerate(batch))
    prompt = f"以下のニュース記事タイトル (0〜{len(batch) - 1}) をすべて判定してください:\n{titles_block}"
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": prompt},
    ]


async def _request_batch(config: LLMConfig, batch: List[Dict[str, Any]], system_prompt: str) -> BatchNewsAnalysis:
    response = await config.client.chat.completions.create(
        model=config.model,
        messages=_build_messages(batch, system_prompt),
        response_format={"type": "json_object"},
        timeout=REQUEST_TIMEOUT_SECONDS,
    )
    if not response.choices:
        raise ValueError("APIレスポンスの choices が空または None です。")
    json_text = response.choices[0].message.content
    if not json_text:
        raise ValueError("APIからの応答が空です。")
    return BatchNewsAnalysis.model_validate_json(_strip_code_fence(json_text))


def _apply_results(batch: List[Dict[str, Any]], analysis: BatchNewsAnalysis) -> int:
    """判定結果を記事に書き戻し、結果が返ってこなかった記事の件数を返す。"""
    result_map = {item.id: item for item in analysis.results}
    missing_count = 0
    for idx, article in enumerate(batch):
        item = result_map.get(idx)
        if item is None:
            missing_count += 1
            article["is_related"] = False
            article["reason"] = MISSING_RESULT_REASON
            article["llm_failed"] = True
        else:
            article["is_related"] = item.is_related
            article["reason"] = item.reason
            article["llm_failed"] = False
    return missing_count


async def run_secondary_filter_async(
    articles: List[Dict[str, Any]], system_prompt: str = SYSTEM_PROMPT
) -> List[Dict[str, Any]]:
    """記事をバッチに分けてLLMで判定し、is_related・reason・llm_failed を書き込んで返す。system_prompt は判定方式の比較用に差し替えられる。"""
    if not articles:
        return []

    config = _build_llm_config()
    batch_size = max(1, int(os.environ.get("LLM_BATCH_SIZE", str(DEFAULT_BATCH_SIZE))))
    batches = [articles[i : i + batch_size] for i in range(0, len(articles), batch_size)]

    print(f"バッチ判定を開始します: {len(articles)} 件 ({len(batches)} バッチ / 最大 {batch_size} 件ずつ)")

    sem = asyncio.Semaphore(config.concurrency)
    quota_exhausted = asyncio.Event()

    async def judge_batch_with_retry(label: str, batch: List[Dict[str, Any]]) -> None:
        retry_delay = config.initial_retry_delay
        for attempt in range(config.max_retries):
            try:
                missing_count = _apply_results(batch, await _request_batch(config, batch, system_prompt))
                for article in batch:
                    if not article["llm_failed"]:
                        article["judged_by"] = config.model
                print(f"バッチ {label} 完了 ({len(batch) - missing_count}/{len(batch)} 件判定成功)")
                return
            except Exception as e:
                err_msg = str(e)

                if _is_daily_quota_error(err_msg):
                    quota_exhausted.set()
                    print(f"1日の無料枠制限に達したため、以降のバッチ判定を中断します (バッチ {label})。")
                    _mark_batch_failed(batch, QUOTA_FAIL_REASON)
                    return

                if _is_transient_error(e, err_msg) and attempt < config.max_retries - 1:
                    print(f"一時的エラーまたはレートリミットを検出しました ({e})。{retry_delay}秒後に再試行します... (バッチ {label})")
                    await asyncio.sleep(retry_delay)
                    retry_delay *= 2
                    continue

                print(f"LLMバッチ判定エラー (バッチ {label}): {e}")
                _mark_batch_failed(batch, f"エラーにより判定失敗: {e}")
                return

    async def analyze_batch(batch_idx: int, batch: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if quota_exhausted.is_set():
            _mark_batch_failed(batch, QUOTA_SKIP_REASON)
            return batch

        async with sem:
            if quota_exhausted.is_set():
                _mark_batch_failed(batch, QUOTA_SKIP_REASON)
                return batch

            await judge_batch_with_retry(f"{batch_idx + 1}/{len(batches)}", batch)

            if not quota_exhausted.is_set() and batch_idx < len(batches) - 1:
                await asyncio.sleep(config.post_delay)
            return batch

    batch_results = await asyncio.gather(*(analyze_batch(idx, batch) for idx, batch in enumerate(batches)))
    return [article for batch in batch_results for article in batch]
