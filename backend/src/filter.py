import asyncio
import os
import re
import unicodedata
from typing import List, Dict, Any
from openai import AsyncOpenAI
from pydantic import BaseModel, Field

KEYWORDS_PATTERN = re.compile(
    r"(Google|アプリ|個人情報|プライバシー|セキュリティ|サイバー|データ|通信|ネットワーク|AI|人工知能|開発|システム|ソフトウェア|暗号|流出|脆弱性|漏えい|漏洩|IT|ガジェット|ChatGPT|Claude|Anthropic|ランサムウェア|不正アクセス|マルウェア|ウイルス|ハッキング|不正プログラム|フィッシング)",
    re.IGNORECASE
)

class NewsAnalysis(BaseModel):
    is_related: bool = Field(
        description="記事がITやAI、セキュリティ、データ活用や取扱などに関連している場合はTrue、そうでない場合はFalse"
    )
    reason: str = Field( # ここは将来的に削除予定。とりあえず確認するため。
        description="判定の理由に関する簡潔な日本語の説明"
    )

def run_primary_filter(articles: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    filtered = []
    for article in articles:
        # タイトル内の全角英数字を半角に、半角カタカナを全角に正規化してマッチング精度を向上
        normalized_title = unicodedata.normalize('NFKC', article["title"])
        if KEYWORDS_PATTERN.search(normalized_title):
            filtered.append(article)
    return filtered

async def run_secondary_filter_async(articles: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    gemini_key = os.environ.get("GEMINI_API_KEY")
    openrouter_key = os.environ.get("OPENROUTER_API_KEY")
    
    if gemini_key:
        # 環境変数 GEMINI_MODEL があればそれを使い、なければ無料枠制限の緩い gemini-2.5-flash-lite をデフォルトにする
        model_name = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash-lite")
        print(f"Gemini API (OpenAI互換エンドポイント) を使用します。モデル: {model_name}")
        client = AsyncOpenAI(
            base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
            api_key=gemini_key
        )
        
        # 有料プランの場合はウェイトを最小化する
        if os.environ.get("GEMINI_PAID", "false").lower() == "true":
            post_delay = 0.1
            sem_limit = 5
            max_retries = 3
            initial_retry_delay = 2.0
        else:
            # 無料枠のレートリミットを回避するための間隔を設定
            # 安全のため、無料枠では並列処理をせずシーケンシャル（Semaphore=1）に実行して確実にレートリミット内に抑えます。
            # gemini-2.5-flash は 5 RPM なので約12.5秒、lite系は 15 RPM なので約4.5秒
            sem_limit = 1
            if "2.5-flash" in model_name and "lite" not in model_name:
                post_delay = 12.5
            else:
                post_delay = 4.5
            max_retries = 5  # リトライ上限を多めにして救済する
            initial_retry_delay = 10.0  # レートリミット制限時間を考慮して長めに設定
    elif openrouter_key:
        print("OpenRouter API を使用します。")
        client = AsyncOpenAI(
            base_url="https://openrouter.ai/api/v1",
            api_key=openrouter_key
        )
        model_name = "openrouter/free"
        post_delay = 0.5
        sem_limit = 3
        max_retries = 3
        initial_retry_delay = 2.0
    else:
        raise ValueError("環境変数 GEMINI_API_KEY または OPENROUTER_API_KEY が設定されていません。")
        
    sem = asyncio.Semaphore(sem_limit)
    
    async def analyze_article(article: Dict[str, Any]) -> Dict[str, Any]:
        async with sem:
            retry_delay = initial_retry_delay
            for attempt in range(max_retries):
                try:
                    prompt = f"タイトル: {article['title']}\n"
                    
                    response = await client.chat.completions.create(
                        model=model_name,
                        messages=[
                            {
                                "role": "system",
                                "content": (
                                    "あなたはニュース記事を分類するAIです。提示された記事が情報技術と社会の関係にまつわっているか判定してください。(例: AIの悪用、情報流出)\n"
                                    "出力は必ず指定されたJSON形式のみとし、Markdownの装飾（**や```）や、JSON以外の説明テキストは一切出力しないでください。\n"
                                    "期待するJSONフォーマット:\n"
                                    '{"is_related": true/false, "reason": "理由の説明"}'
                                )
                            },
                            {
                                "role": "user",
                                "content": prompt
                            }
                        ],
                        response_format={"type": "json_object"},
                        timeout=15.0
                    )
                    
                    if not response.choices:
                        raise ValueError("APIレスポンスの choices が空または None です。")
                        
                    json_text = response.choices[0].message.content
                    if not json_text:
                        raise ValueError("APIからの応答が空です。")
                        
                    parsed_result = NewsAnalysis.model_validate_json(json_text)
                    
                    article["is_related"] = parsed_result.is_related
                    article["reason"] = parsed_result.reason
                    break
                    
                except Exception as e:
                    err_msg = str(e)
                    
                    # 1日の無料枠制限に達した場合はリトライを諦めて即座にブレイク
                    if "free-models-per-day" in err_msg:
                        print(f"1日の無料枠制限（free-models-per-day）に達しました。リトライをスキップします。 (タイトル: {article['title']})")
                        article["is_related"] = False
                        article["reason"] = "エラーにより判定失敗: 1日の無料枠制限に達しました。"
                        break
                        
                    # 429 (Rate Limit) や 503/500/504 (過負荷や一時的なサーバーエラー) の場合はリトライ
                    status_code = getattr(e, "status_code", None)
                    is_transient = (
                        status_code in [429, 500, 503, 504] or
                        "429" in err_msg or "503" in err_msg or "500" in err_msg or "504" in err_msg or
                        "Rate limit" in err_msg or "rate-limited" in err_msg or 
                        "UNAVAILABLE" in err_msg or "overloaded" in err_msg or "high demand" in err_msg
                    )
                    
                    if is_transient and attempt < max_retries - 1:
                        print(f"一時的エラーまたはレートリミットを検出しました ({e})。{retry_delay}秒後に再試行します... (タイトル: {article['title']})")
                        await asyncio.sleep(retry_delay)
                        retry_delay *= 2
                        continue
                    
                    print(f"LLM判定エラー ({article['title']}): {e}")
                    article["is_related"] = False
                    article["reason"] = f"エラーにより判定失敗: {e}"
                    break
            
            # APIへの負荷軽減のために少しウェイトを入れる
            await asyncio.sleep(post_delay)
            return article

    tasks = [analyze_article(article) for article in articles]
    return await asyncio.gather(*tasks)