"""用爬蟲產生測試資料要用的書籍檔 seed_books.json。

用法（在專案根目錄，需要網路）：
    .venv\\Scripts\\python sql\\fetch_seed_books.py

seed.py 灌測試資料時讀的是 seed_books.json，不會連網路；
所以這支程式只有想換書單時才需要重跑，平常重建資料庫用不到。
書單都是三民網路書店查得到、台灣出版的書（每本書是用書名關鍵字搜尋後人工挑的）。
"""
import json
import os
import sys
import time

SQL_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(SQL_DIR))
from crawler.books import BookLookupError, fetch_book  # noqa: E402

OUTPUT = os.path.join(SQL_DIR, "seed_books.json")
DELAY_SECONDS = 1   # 每本書之間停一下，不要連續打書店的網站

ISBNS = [
    "9786264018906",  # 微積分
    "9789867696359",  # 計算機概論
    "9789866637247",  # 資料庫系統：設計、實作與管理
    "9786267395486",  # 經濟學
    "9789869155472",  # 多益高分特訓
    "9786267554432",  # 會計學
    "9786263921818",  # 輕鬆學Python程式設計
    "9786264011426",  # 統計學
    "9789862487273",  # 日檢N3聽解總合對策
    "9786269882427",  # 離散數學
    "9786269646838",  # 行銷管理
    "9789863457268",  # 電子學（含電子學概要）
]


def main():
    books = []
    for isbn in ISBNS:
        try:
            book = fetch_book(isbn)
        except BookLookupError as error:
            sys.exit(f"✗ {isbn} 抓取失敗：{error}（seed_books.json 沒有更動）")
        if book is None:
            sys.exit(f"✗ 書店查不到 {isbn}（seed_books.json 沒有更動）")
        book["publish_date"] = book["publish_date"].isoformat() if book["publish_date"] else None
        books.append(book)
        print(f"✓ {isbn}  定價 {book['list_price']}  {book['title']}")
        time.sleep(DELAY_SECONDS)

    with open(OUTPUT, "w", encoding="utf-8") as f:
        json.dump(books, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"已寫入 {OUTPUT}（{len(books)} 本）")


if __name__ == "__main__":
    main()
