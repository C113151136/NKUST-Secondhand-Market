"""書籍爬蟲與 book 表的測試。

全部用假的網頁內容與假的連線，不會真的連到書店（沒有網路也能跑）。
真的連線的檢查另外手動執行： .venv\\Scripts\\python -m crawler.books 9789861371955
"""
import testenv  # noqa: F401  測試一律用獨立的測試資料庫（要排在載入 app、config 之前）
import os
import sys
from datetime import date

sys.path.insert(0, sys.argv[1])
os.chdir(sys.argv[1])

import pymysql
import requests

import books
from app import app
from crawler import books as crawler
from db import execute, query

app.config["TESTING"] = True
crawler.RETRY_DELAY_SECONDS = 0   # 測試時重試不用等
results = []


def check(label, ok, detail=""):
    ok = bool(ok)
    results.append((label, ok))
    print(("✅" if ok else "❌"), label, detail)


# ---------- ISBN 整理與檢查 ----------
n = crawler.normalize_isbn
check("13 碼 ISBN 原樣通過", n("9789861371955") == "9789861371955")
check("去掉連字號", n("978-986-137-195-5") == "9789861371955")
check("去掉空白", n(" 978 986 137 195 5 ") == "9789861371955")
check("全形數字轉半形", n("９７８９８６１３７１９５５") == "9789861371955")
check("10 碼換算成 13 碼", n("9861371958") == "9789861371955", n("9861371958"))
check("10 碼結尾是 X 也能換算", n("0-8044-2957-X") == "9780804429573", n("0-8044-2957-X"))
check("10 碼的 x 小寫也接受", n("080442957x") == "9780804429573")
check("13 碼檢查碼錯 → None", n("9789861371950") is None)
check("10 碼檢查碼錯 → None", n("9861371959") is None)
check("長度不對 → None", n("97898613719") is None and n("97898613719555") is None)
check("含英文字 → None", n("97898613719AB") is None)
check("空字串、None → None", n("") is None and n(None) is None)

# ---------- 解析搜尋結果頁 ----------
SEARCH_HTML = """
<div class="hot-search">
  <h3><a href="/product/index/015197557">熱門搜尋的書（不是搜尋結果）</a></h3>
</div>
<div class="ProductView"><div class="gridview">
  <div class="Prod"><div class="sProduct" id="Prod013311524">
     <a href="/product/index/013311524">另一個版本</a></div></div>
  <div class="Prod"><div class="sProduct" id="Prod004744718">
     <a href="/product/index/004744718">封面</a><a href="/product/index/004744718">書名</a></div></div>
  <div class="Prod"><div class="sProduct" id="Prod004744718">重複的區塊</div></div>
  <div class="Prod"><div class="sProduct" id="ProdABC">編號不是數字</div></div>
</div></div>
"""
check("只取搜尋結果區塊，依順序、不重複，忽略熱門搜尋",
      crawler.parse_search_results(SEARCH_HTML) == ["013311524", "004744718"],
      crawler.parse_search_results(SEARCH_HTML))
check("沒有結果 → 空 list", crawler.parse_search_results("<html><body>搜尋結果</body></html>") == [])


# ---------- 解析商品頁 ----------
def product_html(isbn="9789861371955", name="被討厭的勇氣：自我啟發之父「阿德勒」的教導",
                 author='[{"@type": "Person", "name": "岸見一郎、古賀史健"}]',
                 price_text="定價 ：NT$ 300 元", image="https://cdnec.sanmin.com.tw/product_images/986/986137195.jpg",
                 published="2014-11-01"):
    return f"""<html><head>
    <script type="application/ld+json">{{ 這段不是合法的 JSON, }}</script>
    <script type="application/ld+json">{{"@type": "BreadcrumbList", "itemListElement": []}}</script>
    <script type="application/ld+json">
    {{ "@context": "http://schema.org", "@type": "Book", "isbn": "{isbn}", "name": "{name}",
       "image": "{image}", "datePublished": "{published}", "author": {author},
       "publisher": [{{"@type": "Organization", "name": "究竟"}}],
       "offers": {{"@type": "Offer", "price": "237"}} }}
    </script></head>
    <body><select><option>定價(高→低)</option></select>
    <div class="w70">{price_text}</div><div>優惠價 ： 79 折 237 元</div></body></html>"""


URL = "https://www.sanmin.com.tw/product/index/004744718"
b = crawler.parse_product_page(product_html(), URL)
check("商品頁：書名、ISBN", b and b["title"].startswith("被討厭的勇氣") and b["isbn"] == "9789861371955")
check("商品頁：作者、出版社", b and b["author"] == "岸見一郎、古賀史健" and b["publisher"] == "究竟", b)
check("商品頁：出版日轉成日期", b and b["publish_date"] == date(2014, 11, 1))
check("商品頁：定價取 300（不是優惠價 237）", b and b["list_price"] == 300, b and b["list_price"])
check("商品頁：封面與來源網址", b and b["cover_url"].endswith("986137195.jpg") and b["source_url"] == URL)

b = crawler.parse_product_page(product_html(price_text="定價：NT$ 1,280 元"), URL)
check("定價有千分位逗號", b and b["list_price"] == 1280, b and b["list_price"])
b = crawler.parse_product_page(product_html(price_text="暫無報價"), URL)
check("頁面沒標定價 → list_price 是 None，其他欄位照常", b and b["list_price"] is None and b["title"])
b = crawler.parse_product_page(product_html(author='[{"name": "甲"}, {"name": "乙"}]'), URL)
check("多位作者用頓號連接", b and b["author"] == "甲、乙", b and b["author"])
b = crawler.parse_product_page(product_html(author='"單一作者"', published="2020/06"), URL)
check("作者是字串、出版日不完整也不會出錯", b and b["author"] == "單一作者" and b["publish_date"] is None, b)
b = crawler.parse_product_page(product_html(image="http://example.com/a.jpg"), URL)
check("封面不是 https → 不採用", b and b["cover_url"] is None)
b = crawler.parse_product_page(product_html(name="書" * 300), URL)
check("書名過長時截到 200 字（符合欄位長度）", b and len(b["title"]) == 200)
b = crawler.parse_product_page(product_html(name="C &amp; C++ 程式設計", author='"O&#39;Reilly"'), URL)
check("書名、作者裡的 &amp; 這類 HTML 寫法會還原", b and b["title"] == "C & C++ 程式設計" and b["author"] == "O'Reilly", b)
check("ISBN 不合法的頁面 → None", crawler.parse_product_page(product_html(isbn="123"), URL) is None)
check("頁面沒有書籍資料 → None", crawler.parse_product_page("<html><body>文具</body></html>", URL) is None)


# ---------- fetch_book：用假的連線 ----------
class FakeResponse:
    def __init__(self, text, status=200):
        self.text, self.status_code, self.encoding = text, status, None

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


class FakeSession:
    """pages：網址 → HTML 字串、(HTML, 狀態碼) 或要丟出的例外。"""

    def __init__(self, pages):
        self.pages, self.calls = pages, []

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, params, timeout))
        page = self.pages[url]
        if isinstance(page, list):      # 清單：每次請求依序取下一個（模擬第一次失敗、第二次成功）
            page = page.pop(0)
        if isinstance(page, Exception):
            raise page
        return FakeResponse(*page) if isinstance(page, tuple) else FakeResponse(page)


P = crawler.PRODUCT_URL.format
s = FakeSession({
    crawler.SEARCH_URL: SEARCH_HTML,
    P("013311524"): product_html(isbn="9787111495482", name="簡體版"),   # 搜尋結果排第一，但 ISBN 不同
    P("004744718"): product_html(),
})
b = crawler.fetch_book("9789861371955", session=s)
check("搜尋結果混入其他版本時，取 ISBN 完全相同的那一本", b and b["source_url"] == P("004744718"), b)
check("搜尋時用 ISBN 搜尋類型", s.calls[0][1] == {"ct": "isbn", "qu": "9789861371955"}, s.calls[0])
check("每個請求都有設逾時", all(call[2] for call in s.calls))
check("只發出 3 個請求（搜尋 1 ＋ 商品頁 2）", len(s.calls) == 3, len(s.calls))

s = FakeSession({crawler.SEARCH_URL: "<html><body>搜尋結果</body></html>"})
check("書店沒有這本書 → None，而且只發出 1 個請求",
      crawler.fetch_book("9789990000009", session=s) is None and len(s.calls) == 1)

s = FakeSession({crawler.SEARCH_URL: SEARCH_HTML,
                 P("013311524"): product_html(isbn="9787111495482"),
                 P("004744718"): product_html(isbn="9780133970777")})
check("搜尋有結果但 ISBN 都不同 → None", crawler.fetch_book("9789861371955", session=s) is None)

many = "".join(f'<div class="sProduct" id="Prod{i:09d}"></div>' for i in range(1, 9))
s = FakeSession({crawler.SEARCH_URL: many,
                 **{P(f"{i:09d}"): product_html(isbn="9780133970777") for i in range(1, 9)}})
crawler.fetch_book("9789861371955", session=s)
check(f"搜尋結果很多時最多只開 {crawler.MAX_CANDIDATES} 個商品頁",
      len(s.calls) == 1 + crawler.MAX_CANDIDATES, len(s.calls))


def raises_lookup_error(pages):
    try:
        crawler.fetch_book("9789861371955", session=FakeSession(pages))
    except crawler.BookLookupError:
        return True
    return False


check("連線逾時 → BookLookupError", raises_lookup_error({crawler.SEARCH_URL: requests.Timeout()}))

# 暫時性的問題（逾時、連線中斷）重試一次；書店明確回覆錯誤就不重試
s = FakeSession({crawler.SEARCH_URL: [requests.Timeout(), SEARCH_HTML],
                 P("013311524"): [requests.ConnectionError(), product_html(isbn="9787111495482")],
                 P("004744718"): product_html()})
b = crawler.fetch_book("9789861371955", session=s)
check("逾時或連線中斷後重試一次就成功", b and b["isbn"] == "9789861371955" and len(s.calls) == 5, len(s.calls))
s = FakeSession({crawler.SEARCH_URL: [requests.Timeout(), requests.Timeout(), SEARCH_HTML]})
try:
    crawler.fetch_book("9789861371955", session=s)
    gave_up = False
except crawler.BookLookupError:
    gave_up = True
check("連續兩次逾時就放棄，不會一直重試", gave_up and len(s.calls) == 2, len(s.calls))
s = FakeSession({crawler.SEARCH_URL: [("擋掉了", 403), SEARCH_HTML]})
try:
    crawler.fetch_book("9789861371955", session=s)
    gave_up = False
except crawler.BookLookupError:
    gave_up = True
check("書店回 403 不重試（只發 1 個請求）", gave_up and len(s.calls) == 1, len(s.calls))
check("書店回 403／500 → BookLookupError",
      raises_lookup_error({crawler.SEARCH_URL: ("擋掉了", 403)})
      and raises_lookup_error({crawler.SEARCH_URL: SEARCH_HTML, P("013311524"): ("壞了", 500)}))
check("商品頁都讀不出書籍資料（頁面改版）→ BookLookupError",
      raises_lookup_error({crawler.SEARCH_URL: SEARCH_HTML,
                           P("013311524"): "<html>改版了</html>", P("004744718"): "<html>改版了</html>"}))

# ---------- 折數規則 ----------
TW = "9786264018906"       # 台灣出版（978-626）
IMPORT = "9780133970777"   # 進口書
dc = books.discount
check("430 元／定價 700 → 61 折，省 270", dc(430, 700, TW) == {"label": "61 折", "saved": 270}, dc(430, 700, TW))
check("剛好整數折：350／700 → 5 折", dc(350, 700, TW)["label"] == "5 折", dc(350, 700, TW))
check("不到一折：30／700 → 0.4 折", dc(30, 700, TW)["label"] == "0.4 折", dc(30, 700, TW))
check("957、986 開頭也是台灣出版", dc(100, 200, "9789571177373") and dc(100, 200, "9789861371955"))
check("二手價不低於定價 → 不顯示折數", dc(700, 700, TW) is None and dc(900, 700, TW) is None)
check("四捨五入後是 100% → 不顯示折數", dc(699, 700, TW) is None)
check("免費贈送（0 元）→ 不顯示折數", dc(0, 700, TW) is None)
check("沒有定價 → 不顯示折數", dc(430, None, TW) is None and dc(430, 0, TW) is None)
check("進口書（定價是含運費的進口價）→ 不顯示折數", dc(430, 13599, IMPORT) is None)
check("不是書（沒有 ISBN）→ 不顯示折數", dc(430, 700, None) is None)

# ---------- books.get_or_fetch：資料庫有就不連出去 ----------
TEST_ISBN = "9789990000009"   # 檢查碼正確但不存在的 ISBN，測試完會刪掉
FAKE_BOOK = {"isbn": TEST_ISBN, "title": "測試用的書", "author": "測試作者", "publisher": "測試出版社",
             "publish_date": date(2026, 1, 2), "list_price": 680,
             "cover_url": "https://example.com/cover.jpg", "source_url": "https://example.com/book"}
calls = []
real_fetch = books.fetch_book


def fake_fetch(result):
    def inner(isbn):
        calls.append(isbn)
        if isinstance(result, Exception):
            raise result
        return result
    return inner


def lookup(raw):
    with app.app_context():
        return books.get_or_fetch(raw)


def book_rows():
    with app.app_context():
        return query("SELECT * FROM book WHERE isbn = %s", (TEST_ISBN,))


with app.app_context():
    linked_before = query("SELECT COUNT(*) AS n FROM item WHERE book_id IS NOT NULL", one=True)["n"]

try:
    with app.app_context():
        execute("DELETE FROM book WHERE isbn = %s", (TEST_ISBN,))

    books.fetch_book = fake_fetch(FAKE_BOOK)
    check("ISBN 格式不對 → invalid，而且完全不連出去",
          lookup("12345") == (None, books.INVALID) and calls == [])

    books.fetch_book = fake_fetch(None)
    check("書店查不到 → not_found，資料庫不新增", lookup(TEST_ISBN) == (None, books.NOT_FOUND) and not book_rows())

    books.fetch_book = fake_fetch(crawler.BookLookupError("連不上"))
    check("連不上書店 → error，資料庫不新增", lookup(TEST_ISBN) == (None, books.ERROR) and not book_rows())

    calls.clear()
    books.fetch_book = fake_fetch(FAKE_BOOK)
    book, status = lookup("978-99900-0000-9")   # 帶連字號輸入
    check("第一次查 → fetched，並存進 book 表", status == books.FETCHED and len(book_rows()) == 1, status)
    check("存進去的欄位正確",
          book and all(book[k] == v for k, v in FAKE_BOOK.items()) and book["book_id"] and book["fetched_at"], book)

    book2, status2 = lookup(TEST_ISBN)
    check("第二次查 → cached，直接讀資料庫", status2 == books.CACHED and book2["book_id"] == book["book_id"], status2)
    check("兩次查詢只連出去 1 次", calls == [TEST_ISBN], calls)

    books.fetch_book = fake_fetch(crawler.BookLookupError("書店掛了"))
    check("書店連不上時，已存的書照樣查得到", lookup(TEST_ISBN)[1] == books.CACHED)

    # ---------- 資料庫的限制 ----------
    def error_code(sql, args=()):
        """執行 SQL，回傳 MySQL 的錯誤代碼；沒有出錯回傳 None。"""
        try:
            with app.app_context():
                execute(sql, args)
        except pymysql.err.MySQLError as e:
            return e.args[0]
        return None

    DUPLICATE, CHECK_VIOLATED, NO_PARENT_ROW, STILL_REFERENCED = 1062, 3819, 1452, 1451

    code = error_code("INSERT INTO book (isbn, title, source_url) VALUES (%s, '重複', 'https://example.com')",
                      (TEST_ISBN,))
    check("同一個 ISBN 不能存兩筆（UNIQUE）", code == DUPLICATE, code)
    code = error_code("INSERT INTO book (isbn, title, list_price, source_url) VALUES ('9789990000016', 'x', -1, 'u')")
    check("定價不能是負數（CHECK）", code == CHECK_VIOLATED, code)

    with app.app_context():
        item_id = query("SELECT item_id FROM item WHERE book_id IS NULL ORDER BY item_id LIMIT 1",
                        one=True)["item_id"]
        no_book = query("SELECT COALESCE(MAX(book_id), 0) + 1000 AS n FROM book", one=True)["n"]
    code = error_code("UPDATE item SET book_id = %s WHERE item_id = %s", (no_book, item_id))
    check("item.book_id 不能指向不存在的書（外鍵）", code == NO_PARENT_ROW, code)

    with app.app_context():
        execute("UPDATE item SET book_id = %s WHERE item_id = %s", (book["book_id"], item_id))
        linked = query("""SELECT b.title, b.list_price FROM item i JOIN book b ON b.book_id = i.book_id
                           WHERE i.item_id = %s""", (item_id,), one=True)
    check("商品可以連到書，JOIN 取得定價", linked == {"title": "測試用的書", "list_price": 680}, linked)
    code = error_code("DELETE FROM book WHERE isbn = %s", (TEST_ISBN,))
    check("還有商品連著的書不能刪（外鍵）", code == STILL_REFERENCED, code)
finally:
    books.fetch_book = real_fetch
    with app.app_context():
        execute("UPDATE item SET book_id = NULL WHERE book_id IN (SELECT book_id FROM book WHERE isbn = %s)",
                (TEST_ISBN,))
        execute("DELETE FROM book WHERE isbn IN (%s, '9789990000016')", (TEST_ISBN,))
        remaining = query("SELECT COUNT(*) AS n FROM book WHERE isbn = %s", (TEST_ISBN,), one=True)["n"]
        linked_after = query("SELECT COUNT(*) AS n FROM item WHERE book_id IS NOT NULL", one=True)["n"]
    check("測試資料已清乾淨", remaining == 0 and linked_after == linked_before, (remaining, linked_after))

print(f"\n{sum(ok for _, ok in results)}/{len(results)} 通過")
