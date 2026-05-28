import asyncio
import os
import re
from typing import List, Dict, Any
from openai import AsyncOpenAI
from pydantic import BaseModel, Field

KEYWORDS_PATTERN = re.compile(
    r"(Google|アプリ|情報|セキュリティ|サイバー|データ|通信|ネットワーク|AI|人工知能|開発|システム|ソフトウェア|暗号|IT|ガジェット)",
    re.IGNORECASE
)

class NewsAnalysis(BaseModel):
    is_related: bool = Field(
        description="記事が情報技術、IT、セキュリティ、データ活用などの主題に関連している場合はTrue、そうでない場合はFalse"
    )
    reason: str = Field(
        description="判定の理由に関する簡潔な日本語の説明"
    )

def run_primary_filter(articles: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    filtered = []
    for article in articles:
        if KEYWORDS_PATTERN.search(article["title"]):
            filtered.append(article)
    return filtered

async def run_secondary_filter_async(articles: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    api_key = os.environ.get("OPENROUTER_API_KEY")
    if not api_key:
        raise ValueError("環境変数 OPENROUTER_API_KEY が設定されていません。")
        
    client = AsyncOpenAI(
        base_url="https://openrouter.ai/api/v1",
        api_key=api_key
    )
    
    async def analyze_article(article: Dict[str, Any]) -> Dict[str, Any]:
        try:
            prompt = f"タイトル: {article['title']}\n"
            
            # .parse から .create に変更し、JSON Mode を強制する
            response = await client.chat.completions.create(
                # model="openai/gpt-oss-120b:free",
                # model="openai/gpt-oss-120b:free"
                model="deepseek/deepseek-v4-flash:free",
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
                response_format={"type": "json_object"}
            )
            
            # 返ってきた生のJSON文字列を取得
            json_text = response.choices[0].message.content
            if not json_text:
                raise ValueError("APIからの応答が空です。")
                
            # Pydanticモデルを用いて手動でパースとバリデーションを行う
            parsed_result = NewsAnalysis.model_validate_json(json_text)
            
            article["is_related"] = parsed_result.is_related
            article["reason"] = parsed_result.reason
            
        except Exception as e:
            print(f"LLM判定エラー ({article['title']}): {e}")
            article["is_related"] = False
            article["reason"] = f"エラーにより判定失敗: {e}"
            
        return article

    tasks = [analyze_article(article) for article in articles]
    return await asyncio.gather(*tasks)