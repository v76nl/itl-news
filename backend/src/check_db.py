import sqlite3
import sys

# Windowsでのエンコーディングエラー対策
if sys.platform.startswith('win'):
    try:
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8')
    except AttributeError:
        pass

from database import DB_PATH

def check_database():
    try:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        
        # テーブルの存在確認
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='articles'")
        if not cursor.fetchone():
            print("エラー: articles テーブルが存在しません。先にメインスクリプトを実行してDBを初期化してください。")
            return

        # 統計情報の取得
        # 全データ数
        cursor.execute("SELECT COUNT(*) FROM articles")
        total_count = cursor.fetchone()[0]

        # 1次フィルター通過数
        cursor.execute("SELECT COUNT(*) FROM articles WHERE word_filter_passed = 1")
        word_passed_count = cursor.fetchone()[0]

        # 2次フィルター通過数 (最終判定が related になったもの)
        cursor.execute("SELECT COUNT(*) FROM articles WHERE ai_filter_passed = 1")
        ai_passed_count = cursor.fetchone()[0]

        print("=" * 60)
        print(" データベース統計情報")
        print("=" * 60)
        print(f" 全データ件数           : {total_count} 件")
        print(f" 1次フィルター通過件数  : {word_passed_count} 件 (ワードフィルター)")
        print(f" 2次フィルター通過件数  : {ai_passed_count} 件 (AIフィルター/最終情報関連記事)")
        print("=" * 60)
        print()

    except Exception as e:
        print(f"データベースの確認中にエラーが発生しました: {e}")
    finally:
        if 'conn' in locals():
            conn.close()

if __name__ == "__main__":
    check_database()
