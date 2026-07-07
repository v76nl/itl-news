import asyncio
import os
import re
from typing import List, Dict, Any
from openai import AsyncOpenAI
from pydantic import BaseModel, Field

KEYWORDS_PATTERN = re.compile(
    r"(Google|アプリ|個人情報|プライバシー|セキュリティ|サイバー|データ|通信|ネットワーク|AI|人工知能|開発|システム|ソフトウェア|暗号|流出|脆弱性|IT|ガジェット)",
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
        if KEYWORDS_PATTERN.search(article["title"]):
            filtered.append(article)
    return filtered

async def run_secondary_filter_async(articles: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    gemini_key = os.environ.get("GEMINI_API_KEY")
    openrouter_key = os.environ.get("OPENROUTER_API_KEY")
    
    if gemini_key:
        print("Gemini API (OpenAI互換エンドポイント) を使用します。")
        client = AsyncOpenAI(
            base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
            api_key=gemini_key
        )
        model_name = "gemini-2.5-flash"
    elif openrouter_key:
        print("OpenRouter API を使用します。")
        client = AsyncOpenAI(
            base_url="https://openrouter.ai/api/v1",
            api_key=openrouter_key
        )
        model_name = "openrouter/free"
    else:
        raise ValueError("環境変数 GEMINI_API_KEY または OPENROUTER_API_KEY が設定されていません。")
        
    # 無料APIのレートリミットを避けるため、同時に実行するリクエスト数を制限する
    sem = asyncio.Semaphore(3)
    
    async def analyze_article(article: Dict[str, Any]) -> Dict[str, Any]:
        async with sem:
            max_retries = 3
            retry_delay = 2.0
            for attempt in range(max_retries):
                try:
                    prompt = f"タイトル: {article['title']}\n"
                    
                    response = await client.chat.completions.create(
                        model=model_name,
                        messages=[
                            {
                                "role": "system",
                                "content": (
                                    "あなたはニュース記事を厳密に分類するAIです。提示された記事が情報関連、IT、セキュリティ、コンピュータ科学の主題を扱っているか判定してください。\n"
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
                        
                    # それ以外のレートリミット (429) または一時的なサーバーエラーの場合はリトライ
                    is_rate_limit = "429" in err_msg or "Rate limit" in err_msg or "rate-limited" in err_msg
                    if is_rate_limit and attempt < max_retries - 1:
                        print(f"レートリミットを検出しました。{retry_delay}秒後に再試行します... (タイトル: {article['title']})")
                        await asyncio.sleep(retry_delay)
                        retry_delay *= 2
                        continue
                    
                    print(f"LLM判定エラー ({article['title']}): {e}")
                    article["is_related"] = False
                    article["reason"] = f"エラーにより判定失敗: {e}"
                    break
            
            # APIへの負荷軽減のために少しウェイトを入れる
            await asyncio.sleep(0.5)
            return article

    tasks = [analyze_article(article) for article in articles]
    return await asyncio.gather(*tasks)