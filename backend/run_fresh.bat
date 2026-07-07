@echo off
chcp 65001 > nul
echo ======================================================
echo  データベースを初期化し、ニュースキュレーターをクリーン実行します
echo ======================================================

set DB_FILE=news_data.db
set JSON_FILE=news.json

if exist %DB_FILE% (
    echo [INFO] 既存のデータベース (%DB_FILE%) を削除しています...
    del %DB_FILE%
)

if exist %JSON_FILE% (
    echo [INFO] 既存のフロントエンド用JSON (%JSON_FILE%) を削除しています...
    del %JSON_FILE%
)

set FRONTEND_JSON=..\frontend\public\news.json
if exist %FRONTEND_JSON% (
    echo [INFO] 既存のフロントエンド公開用JSON (%FRONTEND_JSON%) を削除しています...
    del %FRONTEND_JSON%
)

echo [INFO] メインプログラムを起動します...
uv run src/main.py

echo ======================================================
echo  処理が終了しました。
echo ======================================================
pause
