"""書籍資料的讀取：先查資料庫的 book 表，沒有才去爬，爬到就存起來。

這樣同一本書只會連到書店一次；之後不管誰查、書店網站有沒有開，都直接從資料庫讀。

用法：
    import books
    book, status = books.get_or_fetch("978-986-137-195-5")
"""
from crawler.books import BookLookupError, fetch_book, normalize_isbn
from db import get_db, query

BOOK_COLUMNS = """book_id, isbn, title, author, publisher, publish_date, list_price,
                  cover_url, source_url, fetched_at"""

# get_or_fetch 回傳的狀態
CACHED = "cached"          # 資料庫已經有，沒有連出去
FETCHED = "fetched"        # 剛從書店抓回來並存進資料庫
INVALID = "invalid"        # ISBN 格式或檢查碼不對
NOT_FOUND = "not_found"    # 書店查不到這本書
ERROR = "error"            # 連不上書店，或頁面格式改變


def is_local_isbn(isbn):
    """是不是台灣出版的書。ISBN 的第 4–6 碼是出版地區：957、986、626 都是台灣。"""
    return bool(isbn) and isbn[3:6] in ("957", "986", "626")


def discount(price, list_price, isbn):
    """二手價相當於定價的幾折。

    回傳 {"label": "43 折", "saved": 省下的金額}；下列情況回傳 None（畫面上就不顯示折數）：
      - 沒有定價、二手價不低於定價、或是免費贈送（0 元沒有「幾折」可言）
      - 進口書：書店標的是含運費、匯率的進口價（一本原文精裝書可能標到一萬多元），
        拿來算折數沒有意義，所以只有台灣出版的書才算。
    """
    if not list_price or not price or price >= list_price or not is_local_isbn(isbn):
        return None
    percent = round(price * 100 / list_price)       # 43 → 定價的 43%
    if percent >= 100:
        return None
    if percent < 10:
        label = f"{max(percent, 1) / 10:.1f} 折"     # 5% → 0.5 折
    elif percent % 10 == 0:
        label = f"{percent // 10} 折"                # 50% → 5 折
    else:
        label = f"{percent} 折"                      # 43% → 43 折
    return {"label": label, "saved": list_price - price}


def find_by_isbn(isbn):
    """只查資料庫，不連網路。isbn 要是整理過的 13 碼。"""
    return query(f"SELECT {BOOK_COLUMNS} FROM book WHERE isbn = %s", (isbn,), one=True)


def get_or_fetch(raw_isbn):
    """用 ISBN 取得書籍資料。回傳 (book 或 None, 狀態)。"""
    isbn = normalize_isbn(raw_isbn)
    if isbn is None:
        return None, INVALID

    book = find_by_isbn(isbn)
    if book:
        return book, CACHED

    try:
        fetched = fetch_book(isbn)
    except BookLookupError:
        return None, ERROR
    if fetched is None:
        return None, NOT_FOUND

    conn = get_db()
    with conn.cursor() as cur:
        # INSERT IGNORE：兩個人同時查同一本新書時，後到的那筆會被 isbn 的 UNIQUE 擋下，不會出錯
        cur.execute(
            """INSERT IGNORE INTO book (isbn, title, author, publisher, publish_date,
                                        list_price, cover_url, source_url)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
            (fetched["isbn"], fetched["title"], fetched["author"], fetched["publisher"],
             fetched["publish_date"], fetched["list_price"], fetched["cover_url"],
             fetched["source_url"]),
        )
    conn.commit()
    return find_by_isbn(isbn), FETCHED
