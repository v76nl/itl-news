import os
import sqlite3
from typing import List, Dict, Any
import json

DB_PATH = "news_data.db"

def get_connection():
    """データベースへの接続を取得する。"""
    return sqlite3.connect(DB_PATH)

def initialize_database():
    """データベースのテーブルを初期化する。"""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS articles (
                url TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                pub_date TEXT,
                is_related INTEGER NOT NULL,
                reason TEXT,
                word_filter_passed INTEGER,
                ai_filter_passed INTEGER,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.commit()

def filter_cached_urls(urls: List[str]) -> List[str]:
    """すでに対象URLがデータベースに存在するか確認し、未登録のURLのみを返す。"""
    if not urls:
        return []
    
    with get_connection() as conn:
        cursor = conn.cursor()
        # プレースホルダーの作成
        placeholders = ",".join("?" for _ in urls)
        cursor.execute(f"SELECT url FROM articles WHERE url IN ({placeholders})", urls)
        existing_urls = {row[0] for row in cursor.fetchall()}
    
    return [url for url in urls if url not in existing_urls]

def save_articles(articles: List[Dict[str, Any]]):
    """判定済みの記事データを一括してデータベースに保存する。"""
    with get_connection() as conn:
        cursor = conn.cursor()
        for article in articles:
            word_passed = 1 if article.get("word_filter_passed") else 0
            ai_val = article.get("ai_filter_passed")
            ai_passed = None if ai_val is None else (1 if ai_val else 0)
            
            cursor.execute("""
                INSERT OR IGNORE INTO articles (url, title, pub_date, is_related, reason, word_filter_passed, ai_filter_passed)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                article["url"],
                article["title"],
                article.get("pub_date"),
                1 if article["is_related"] else 0,
                article.get("reason"),
                word_passed,
                ai_passed
            ))
        conn.commit()

def export_related_articles_to_json(output_path: str):
    with get_connection() as conn:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("""
            SELECT title, url, pub_date, reason 
            FROM articles 
            WHERE is_related = 1 
            ORDER BY created_at DESC
        """)
        rows = cursor.fetchall()
        articles_list = [dict(row) for row in rows]
        
    parent_dir = os.path.dirname(output_path)
    if parent_dir:
        os.makedirs(parent_dir, exist_ok=True)

    tmp_path = f"{output_path}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(articles_list, f, ensure_ascii=False, indent=4)
    os.replace(tmp_path, output_path)