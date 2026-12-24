"""書籍資料爬蟲：用 ISBN 到三民網路書店抓書名、作者、出版社、出版日、定價、封面。

怎麼抓（查一本書通常只發出 2 個請求）：
  1. 搜尋頁  https://www.sanmin.com.tw/search/index/?ct=isbn&qu=<ISBN>
     用 BeautifulSoup 找出每個搜尋結果的區塊 <div class="sProduct" id="Prod商品編號">。
  2. 商品頁  https://www.sanmin.com.tw/product/index/<商品編號>
     頁面裡有一段給搜尋引擎讀的書籍資料（<script type="application/ld+json">，schema.org 的 Book 格式），
     從中取書名、作者、出版社、出版日、封面圖網址。
     那段資料裡的價格是優惠價，不是定價；定價另外從頁面文字「定價：NT$ 300 元」取得。

爬蟲禮儀：
  - 三民的 robots.txt 明確允許 /search/ 與 /product/。
  - 只有使用者查 ISBN 時才抓，一次最多看 MAX_CANDIDATES 個搜尋結果。
  - 抓過的書會存進資料庫的 book 表（見 books.py），同一本書不會抓第二次。
  - 使用 requests 預設的 User-Agent，不偽裝成瀏覽器。

單獨測試（不需要啟動網站）：
    .venv\\Scripts\\python -m crawler.books 9789861371955
"""
import html as html_lib
import json
import re
import sys
import time
import unicodedata
from datetime import date

import requests
from bs4 import BeautifulSoup

BASE_URL = "https://www.sanmin.com.tw"
SEARCH_URL = BASE_URL + "/search/index/"
PRODUCT_URL = BASE_URL + "/product/index/{}"
TIMEOUT = (5, 10)       # (連線, 讀取) 最多等幾秒
MAX_CANDIDATES = 3      # 一次查詢最多打開幾個搜尋結果
RETRIES = 1             # 逾時或連線中斷時再試幾次
RETRY_DELAY_SECONDS = 1

# 對應 book 表的欄位長度
TITLE_MAX, AUTHOR_MAX, PUBLISHER_MAX, URL_MAX = 200, 200, 100, 500


class BookLookupError(Exception):
    """連不上書店，或頁面格式改變而讀不出資料。
    （書店沒有這本書不算錯誤，fetch_book 會回傳 None。）"""


# ---------------------------------------------------------
# ISBN 檢查
# ---------------------------------------------------------
def _isbn13_check_digit(first12):
    """ISBN-13 的檢查碼：前 12 碼依序乘 1、3、1、3…相加，用 10 減去總和的個位數。"""
    total = sum(int(ch) * (1 if i % 2 == 0 else 3) for i, ch in enumerate(first12))
    return (10 - total % 10) % 10


def normalize_isbn(raw):
    """整理使用者輸入的 ISBN，回傳 13 碼字串；格式或檢查碼不對回傳 None。

    - 去掉連字號與空白，全形數字轉半形：「978-986-137-195-5」→「9789861371955」
    - 舊式的 10 碼 ISBN 換算成 13 碼（前面加 978，重算檢查碼）
    """
    s = unicodedata.normalize("NFKC", raw or "")
    s = re.sub(r"[\s\-]", "", s).upper()

    if re.fullmatch(r"[0-9]{9}[0-9X]", s):
        # ISBN-10 的檢查：各碼依序乘 10、9、…、1，總和要能被 11 整除（X 代表 10）
        total = sum((10 - i) * (10 if ch == "X" else int(ch)) for i, ch in enumerate(s))
        if total % 11 != 0:
            return None
        s = "978" + s[:9]
        s += str(_isbn13_check_digit(s))

    if not re.fullmatch(r"[0-9]{13}", s):
        return None
    if _isbn13_check_digit(s[:12]) != int(s[12]):
        return None
    return s


# ---------------------------------------------------------
# 解析網頁（只處理 HTML 字串，不連網路，方便測試）
# ---------------------------------------------------------
def parse_search_results(html):
    """從搜尋結果頁取出商品編號（依頁面上的順序，不重複）。沒有結果回傳空 list。"""
    soup = BeautifulSoup(html, "html.parser")
    product_ids = []
    for block in soup.select('div.sProduct[id^="Prod"]'):
        product_id = block["id"][len("Prod"):]
        if product_id.isdigit() and product_id not in product_ids:
            product_ids.append(product_id)
    return product_ids


def _find_book_data(soup):
    """找出頁面中 schema.org Book 格式的那段 JSON。"""
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or tag.get_text() or "")
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("@type") == "Book":
            return data
    return None


def _names(value):
    """作者、出版社可能是 {"name": …}、清單或單純的字串，統一整理成「甲、乙」。"""
    if not value:
        return None
    items = value if isinstance(value, list) else [value]
    names = [item.get("name") if isinstance(item, dict) else str(item) for item in items]
    names = [name.strip() for name in names if name and name.strip()]
    # 書店的資料有時寫成「甲 、 乙」，把頓號兩邊多餘的空白拿掉
    return re.sub(r"\s*、\s*", "、", "、".join(names)) or None


def _parse_date(text):
    """'2014-11-01' 或 '2014/11/01' → date；讀不出來回傳 None。"""
    try:
        return date.fromisoformat((text or "").strip().replace("/", "-")[:10])
    except ValueError:
        return None


def _clip(text, max_length):
    """整理文字欄位：把 &amp; 這類 HTML 寫法還原、連續空白縮成一個、截到欄位長度。"""
    text = re.sub(r"\s+", " ", html_lib.unescape(text or "")).strip()
    return text[:max_length] or None


def parse_product_page(html, url):
    """從商品頁取出書籍資料。頁面裡沒有書籍資料（例如不是書，或格式改了）回傳 None。"""
    soup = BeautifulSoup(html, "html.parser")
    data = _find_book_data(soup)
    if data is None:
        return None

    isbn = normalize_isbn(str(data.get("isbn", "")))
    title = _clip(data.get("name"), TITLE_MAX)
    if not isbn or not title:
        return None

    # 定價在頁面文字裡，例如「定價 ：NT$ 300 元」
    price_match = re.search(r"定價\s*[:：]\s*NT\$\s*([0-9,]+)", soup.get_text(" ", strip=True))
    list_price = int(price_match.group(1).replace(",", "")) if price_match else None

    cover_url = data.get("image") if isinstance(data.get("image"), str) else None
    if cover_url and not (cover_url.startswith("https://") and len(cover_url) <= URL_MAX):
        cover_url = None

    return {
        "isbn": isbn,
        "title": title,
        "author": _clip(_names(data.get("author")), AUTHOR_MAX),
        "publisher": _clip(_names(data.get("publisher")), PUBLISHER_MAX),
        "publish_date": _parse_date(data.get("datePublished")),
        "list_price": list_price,
        "cover_url": cover_url,
        "source_url": url,
    }


# ---------------------------------------------------------
# 連線抓取
# ---------------------------------------------------------
def _get(session, url, params=None):
    """抓一個網頁。逾時或連線中斷這種暫時性的問題會重試一次；
    書店明確回覆錯誤（例如 403、404、500）就不重試，直接當作失敗。"""
    for attempt in range(1 + RETRIES):
        try:
            response = session.get(url, params=params, timeout=TIMEOUT)
            response.raise_for_status()
        except (requests.Timeout, requests.ConnectionError) as e:
            if attempt == RETRIES:
                raise BookLookupError(f"連不上書店網站（{type(e).__name__}）") from e
            time.sleep(RETRY_DELAY_SECONDS)
        except requests.RequestException as e:
            raise BookLookupError(f"連不上書店網站（{type(e).__name__}）") from e
        else:
            response.encoding = "utf-8"   # 三民的頁面是 UTF-8
            return response.text


def fetch_book(isbn, session=None):
    """用 13 碼 ISBN 到三民網路書店查書。

    找到 → 回傳 dict（isbn、title、author、publisher、publish_date、list_price、cover_url、source_url）
    書店沒有這本書 → 回傳 None
    連不上或頁面格式改變 → 丟出 BookLookupError
    """
    session = session or requests.Session()
    product_ids = parse_search_results(_get(session, SEARCH_URL, params={"ct": "isbn", "qu": isbn}))

    readable = 0
    for product_id in product_ids[:MAX_CANDIDATES]:
        url = PRODUCT_URL.format(product_id)
        book = parse_product_page(_get(session, url), url)
        if book is None:
            continue
        readable += 1
        if book["isbn"] == isbn:    # 搜尋結果可能混入其他版本，ISBN 完全相同才算
            return book

    if product_ids and readable == 0:
        raise BookLookupError("書店頁面的格式可能改變了，讀不出書籍資料")
    return None


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("用法：python -m crawler.books <ISBN>")
    isbn13 = normalize_isbn(sys.argv[1])
    if isbn13 is None:
        sys.exit("ISBN 格式不對（要 10 或 13 碼，且檢查碼正確）")
    try:
        result = fetch_book(isbn13)
    except BookLookupError as error:
        sys.exit(f"查詢失敗：{error}")
    if result is None:
        sys.exit(f"三民網路書店查不到 ISBN {isbn13}")
    for key, value in result.items():
        print(f"{key:13s} {value}")
