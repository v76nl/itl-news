import os
import subprocess
import sys

def main():
    db_path = "news_data.db"
    json_path = "news.json"
    
    # 既存のDBファイルを削除
    if os.path.exists(db_path):
        print(f"既存のデータベースファイル ({db_path}) を削除しています...")
        try:
            os.remove(db_path)
            print("削除成功。")
        except Exception as e:
            print(f"データベースファイルの削除に失敗しました: {e}")
            sys.exit(1)
            
    # 既存のJSONファイルを削除
    for path in [json_path, "../frontend/public/news.json"]:
        if os.path.exists(path):
            print(f"既存の {path} を削除しています...")
            try:
                os.remove(path)
                print("削除成功。")
            except Exception as e:
                print(f"ファイルの削除に失敗しました ({path}): {e}")
    
    # メイン処理を実行
    print("メイン処理 (src/main.py) を実行します...")
    try:
        # Windowsのシェル経由での呼び出しにも対応
        subprocess.run(["uv", "run", "src/main.py"], shell=True, check=True)
    except subprocess.CalledProcessError as e:
        print(f"メイン処理の実行中にエラーが発生しました: {e}")
        sys.exit(e.returncode)

if __name__ == "__main__":
    main()
