"""教科書專區的測試：ISBN 查詢 API、依書瀏覽、比價頁、商品頁的書籍資料、刊登與編輯時連到書。

需要查書的地方都換成假的爬蟲，不會真的連到書店。
"""
import testenv  # noqa: F401  測試一律用獨立的測試資料庫（要排在載入 app、config 之前）
import os
import re
import sys
from datetime import date

sys.path.insert(0, sys.argv[1])
os.chdir(sys.argv[1])

import books
import routes.books as book_routes
from app import app
from crawler import books as crawler
from db import execute, query

app.config["TESTING"] = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testimages import PNG, upload
from testlib import uploads_cleanup, uploads_snapshot, use_csrf_client

use_csrf_client(app)
results = []


def check(label, ok, detail=""):
    ok = bool(ok)
    results.append((label, ok))
    print(("✅" if ok else "❌"), label, detail)


def text(r):
    return r.get_data(as_text=True)


def one(sql, args=()):
    with app.app_context():
        return query(sql, args, one=True)


def q(sql, args=()):
    with app.app_context():
        return query(sql, args)


def run(sql, args=()):
    with app.app_context():
        return execute(sql, args)


def client(email=None):
    c = app.test_client()
    if email:
        c.post("/auth/login", data={"email": email, "password": "password123"})
    return c


MEMBER = "c113151001@nkust.edu.tw"
TEST_ISBN, TEST_ISBN2 = "9789990000009", "9789990000016"   # 檢查碼正確但不存在的 ISBN
FAKE_BOOK = {"isbn": TEST_ISBN, "title": "測試用教科書", "author": "測試作者", "publisher": "測試出版社",
             "publish_date": date(2026, 1, 2), "list_price": 600,
             "cover_url": "https://example.com/cover.jpg", "source_url": "https://example.com/book"}
BOOK_CATEGORY = str(one("SELECT category_id FROM category WHERE name = '書籍'")["category_id"])
OTHER_CATEGORY = str(one("SELECT category_id FROM category WHERE name <> '書籍' ORDER BY category_id LIMIT 1")["category_id"])

max_item_before = one("SELECT MAX(item_id) m FROM item")["m"]
disk_before = uploads_snapshot(app)
real_fetch, real_limit = books.fetch_book, book_routes.FETCH_LIMIT
fetch_calls = []


def fake_fetch(result):
    def inner(isbn):
        fetch_calls.append(isbn)
        if isinstance(result, Exception):
            raise result
        return dict(result, isbn=isbn) if result else None
    return inner


def no_network(isbn):
    fetch_calls.append(isbn)
    raise AssertionError("這個測試不應該連到書店")


# ---- 目前資料庫裡「有人在賣」的書（可購買、賣家沒被停權），用 Python 另外算一次當標準答案 ----
def on_sale_books():
    rows = q("""SELECT b.book_id, b.isbn, b.title, b.list_price, i.item_id, i.price, i.created_at
                  FROM book b
                  JOIN item  i ON i.book_id = b.book_id AND i.status = 'available'
                  JOIN users u ON u.user_id = i.seller_id AND u.status = 'active'""")
    agg = {}
    for r in rows:
        a = agg.setdefault(r["book_id"], dict(book_id=r["book_id"], isbn=r["isbn"], title=r["title"],
                                              list_price=r["list_price"], items=[]))
        a["items"].append(r)
    for a in agg.values():
        a["on_sale"] = len(a["items"])
        a["min_price"] = min(i["price"] for i in a["items"])
        a["latest"] = max(i["created_at"] for i in a["items"])
    return agg


def book_ids_on(h):
    return [int(x) for x in re.findall(r'href="/books/(\d+)"\s*class="stretched-link', h)]


def offer_ids_on(h):
    block = h.split('id="bookOffers"', 1)[1] if 'id="bookOffers"' in h else ""
    return [int(x) for x in re.findall(r'href="/items/(\d+)"', block)]


try:
    books.fetch_book = no_network
    agg = on_sale_books()
    multi = next((a for a in sorted(agg.values(), key=lambda a: a["book_id"]) if a["on_sale"] >= 2), None)
    check("測試資料裡有「兩個人以上在賣」的書", multi is not None, f"{len(agg)} 本書有人在賣")
    guest, member = client(), client(MEMBER)

    # ---------- 教科書專區（依書瀏覽）----------
    r = guest.get("/books/")
    h = text(r)
    check("訪客可以開教科書專區", r.status_code == 200 and "教科書專區" in h)
    check("導覽列有教科書專區的連結", 'href="/books/"' in text(guest.get("/")))
    check("書的數量正確（只算有人在賣的）", f"共 {len(agg)} 本" in h, re.findall(r"共 \d+ 本", h))
    check("列出的書就是有人在賣的那些", set(book_ids_on(h)) == set(agg), book_ids_on(h))

    expected = {
        "sellers": sorted(agg.values(), key=lambda a: (-a["on_sale"], -a["latest"].timestamp(), a["book_id"])),
        "new": sorted(agg.values(), key=lambda a: (-a["latest"].timestamp(), a["book_id"])),
        "price": sorted(agg.values(), key=lambda a: (a["min_price"], a["book_id"])),
        "discount": sorted(agg.values(), key=lambda a: (a["list_price"] is None,
                                                        a["min_price"] / a["list_price"] if a["list_price"] else 0,
                                                        a["book_id"])),
    }
    for sort, rows in expected.items():
        got = book_ids_on(text(guest.get(f"/books/?sort={sort}")))
        check(f"排序 {sort} 的順序正確", got == [a["book_id"] for a in rows][:book_routes.PER_PAGE], got)
    check("預設排序是「最多人在賣」", book_ids_on(h) == [a["book_id"] for a in expected["sellers"]][:book_routes.PER_PAGE])
    check("排序亂填時用預設排序", book_ids_on(text(guest.get("/books/?sort=xx"))) == book_ids_on(h))

    a0 = expected["sellers"][0]
    card = h.split(f'href="/books/{a0["book_id"]}"', 1)[1].split('<div class="col">', 1)[0]
    d0 = books.discount(a0["min_price"], a0["list_price"], a0["isbn"])
    check("書卡顯示最低二手價、幾人在賣", f"${a0['min_price']:,}" in card and f"{a0['on_sale']} 人在賣" in card)
    check("書卡顯示定價與折數", d0 and d0["label"] in card and f"定價 ${a0['list_price']:,}" in card, d0)

    keyword = multi["title"][:2]
    got = set(book_ids_on(text(guest.get("/books/", query_string={"q": keyword}))))
    want = {a["book_id"] for a in agg.values()
            if keyword in a["title"] or keyword in (one("SELECT CONCAT_WS(' ', author, publisher) s FROM book WHERE book_id=%s",
                                                        (a["book_id"],))["s"] or "")}
    check(f"用書名關鍵字「{keyword}」找書", got == want and multi["book_id"] in got, (got, want))
    check("關鍵字含 % 不會被當成萬用字元", book_ids_on(text(guest.get("/books/", query_string={"q": "%"}))) == [])
    check("找不到時顯示提示", "找不到符合" in text(guest.get("/books/", query_string={"q": "不存在的書xyz"})))
    r = guest.get("/books/", query_string={"q": multi["isbn"]})
    check("輸入站上有的 ISBN → 直接到那本書的比價頁",
          r.status_code == 302 and r.headers["Location"].endswith(f"/books/{multi['book_id']}"), r.headers.get("Location"))
    hx = text(guest.get("/books/", query_string={"q": "978-99900-0000-9"}))
    check("輸入站上沒有的 ISBN → 提示沒人賣，並可以直接用這個 ISBN 刊登",
          f"還沒有人賣 ISBN {TEST_ISBN}" in hx and f'href="/items/new?isbn={TEST_ISBN}"' in hx)
    check("超過頁數 → 404", guest.get("/books/?page=99").status_code == 404)

    # ---------- 一本書的比價頁 ----------
    info = one("SELECT * FROM book WHERE book_id = %s", (multi["book_id"],))
    r = guest.get(f"/books/{multi['book_id']}")
    h = text(r)
    check("比價頁顯示書名、ISBN、作者、出版社",
          r.status_code == 200 and all(str(info[k]) in h for k in ("title", "isbn", "author", "publisher")))
    check("比價頁顯示定價", f"${info['list_price']:,}" in h)
    check("比價頁附上資料來源連結（另開分頁、不帶來源）",
          f'href="{info["source_url"]}" target="_blank" rel="noopener noreferrer"' in h)
    by_price = sorted(multi["items"], key=lambda i: (i["price"], -i["created_at"].timestamp(), i["item_id"]))
    check("在賣的商品由便宜到貴排列", offer_ids_on(h) == [i["item_id"] for i in by_price], offer_ids_on(h))
    cheapest = sum(1 for i in multi["items"] if i["price"] == multi["min_price"])
    check("最便宜的標上「最低價」", h.count('text-bg-success">最低價') == cheapest, h.count("最低價"))
    dm = books.discount(multi["min_price"], info["list_price"], info["isbn"])
    check("比價頁顯示最低價是幾折、省多少", dm and dm["label"] in h and f"省 ${dm['saved']:,}" in h, dm)
    sold = one("""SELECT COUNT(*) n, ROUND(AVG(o.final_price)) avg FROM orders o JOIN item i ON i.item_id = o.item_id
                   WHERE i.book_id = %s AND o.status = 'completed'""", (multi["book_id"],))
    check("比價頁顯示過去成交紀錄",
          (f"{sold['n']} <span" in h and f"平均 ${int(sold['avg']):,}" in h) if sold["n"] else "還沒有成交紀錄" in h, sold)
    check("比價頁有「我也有這本要賣」", f'href="/items/new?isbn={info["isbn"]}"' in h)
    check("不存在的書 → 404", guest.get("/books/99999999").status_code == 404)

    # 已被預約、賣家被停權的商品不算在內
    first, second = by_price[0], by_price[1]
    seller_of_second = one("SELECT seller_id FROM item WHERE item_id = %s", (second["item_id"],))["seller_id"]
    try:
        run("UPDATE item SET status = 'reserved' WHERE item_id = %s", (first["item_id"],))
        run("UPDATE users SET status = 'banned' WHERE user_id = %s", (seller_of_second,))
        hidden = {first["item_id"]} | {r["item_id"] for r in q(
            "SELECT item_id FROM item WHERE book_id = %s AND seller_id = %s", (multi["book_id"], seller_of_second))}
        got = set(offer_ids_on(text(guest.get(f"/books/{multi['book_id']}"))))
        check("比價頁不列出已被預約的、賣家被停權的商品", not (got & hidden), got & hidden)
        left = on_sale_books()
        check("教科書專區的統計也跟著排除", set(book_ids_on(text(guest.get("/books/")))) == set(left))
    finally:
        run("UPDATE item SET status = 'available' WHERE item_id = %s", (first["item_id"],))
        run("UPDATE users SET status = 'active' WHERE user_id = %s", (seller_of_second,))

    nobody = one("""SELECT b.book_id FROM book b WHERE NOT EXISTS
                      (SELECT 1 FROM item i WHERE i.book_id = b.book_id AND i.status = 'available') LIMIT 1""")
    if nobody:
        check("沒人在賣的書：比價頁照樣能開，顯示沒有人在賣",
              "目前沒有人在賣這本書" in text(guest.get(f"/books/{nobody['book_id']}")))

    # ---------- 商品頁、商品卡、首頁 ----------
    it = multi["items"][0]
    h = text(guest.get(f"/items/{it['item_id']}"))
    di = books.discount(it["price"], info["list_price"], info["isbn"])
    check("書的商品頁有「書籍資料」區塊", 'id="bookInfo"' in h and info["isbn"] in h and info["publisher"] in h)
    check("商品頁顯示折數與省多少", di and 'id="bookDiscount"' in h and di["label"] in h and f"省 ${di['saved']:,}" in h, di)
    check("商品頁可以連到比價頁，並寫出還有幾人在賣",
          f'href="/books/{multi["book_id"]}"' in h and f"還有 {multi['on_sale'] - 1} 個人在賣這本書" in h)
    check("商品頁不放書店的封面圖（沒有網路也要能顯示）", info["cover_url"] not in h)
    plain = one("SELECT item_id FROM item WHERE book_id IS NULL AND status = 'available' ORDER BY item_id LIMIT 1")
    check("不是書的商品頁沒有書籍資料區塊", 'id="bookInfo"' not in text(guest.get(f"/items/{plain['item_id']}")))

    listed = q("""SELECT v.item_id, v.price, v.book_list_price, v.book_isbn FROM v_item_card v
                   WHERE v.category_id = %s AND v.status = 'available' AND v.seller_status = 'active'""", (BOOK_CATEGORY,))
    with_discount = sum(1 for r in listed if books.discount(r["price"], r["book_list_price"], r["book_isbn"]))
    h = text(guest.get(f"/search?category={BOOK_CATEGORY}"))
    check("搜尋結果的書籍商品卡顯示折數", len(listed) <= 20 and h.count("book-discount") == with_discount > 0,
          (h.count("book-discount"), with_discount))
    check("非書籍的商品卡沒有折數", "book-discount" not in text(guest.get(f"/search?category={OTHER_CATEGORY}")))

    h = text(guest.get("/"))
    strip = h.split('id="hotBooks"', 1)[1].split("</section>", 1)[0] if 'id="hotBooks"' in h else ""
    top4 = [a["book_id"] for a in expected["sellers"]][:4]
    check("首頁有教科書專區精選（最多人在賣的 4 本）",
          [int(x) for x in re.findall(r'href="/books/(\d+)"', strip)] == top4, strip[:80])
    check("首頁精選不放外部圖片", "<img" not in strip and "http" not in strip)
    check("首頁第 2 頁沒有精選區塊", 'id="hotBooks"' not in text(guest.get("/?page=2")))
    check("首頁商品卡數量不受精選影響（一頁 20 件）", h.count('class="card h-100 item-card') == 20, h.count("item-card"))

    r = guest.get("/search", query_string={"q": info["isbn"]})
    check("搜尋框輸入 ISBN → 直接到比價頁",
          r.status_code == 302 and r.headers["Location"].endswith(f"/books/{multi['book_id']}"))
    check("搜尋框輸入站上沒有的 ISBN → 照常顯示搜尋結果頁", guest.get("/search", query_string={"q": TEST_ISBN}).status_code == 200)
    check("以上瀏覽都沒有連到書店", fetch_calls == [], fetch_calls)

    # ---------- ISBN 查詢 API ----------
    r = guest.get(f"/books/lookup?isbn={info['isbn']}")
    check("未登入不能用 ISBN 查詢", r.status_code == 302 and "/auth/login" in r.headers["Location"])

    j = member.get("/books/lookup?isbn=12345").get_json()
    check("格式不對 → 回覆錯誤訊息", j["ok"] is False and j["status"] == "invalid" and "格式不對" in j["message"], j)

    j = member.get("/books/lookup", query_string={"isbn": info["isbn"][:3] + "-" + info["isbn"][3:]}).get_json()
    check("資料庫已有的書 → cached，不連書店", j["ok"] and j["status"] == "cached" and fetch_calls == [], j.get("status"))
    check("回覆書名、作者、出版社、定價、封面、來源",
          all(j["book"][k] == info[k] for k in ("isbn", "title", "author", "publisher", "list_price", "cover_url", "source_url")), j["book"])
    check("回覆出版年月與是否為台灣出版", j["book"]["publish_date"] == info["publish_date"].strftime("%Y/%m") and j["book"]["is_local"] is True)
    check("回覆站上行情（幾人在賣、最低價）",
          j["market"] == {"on_sale": multi["on_sale"], "min_price": multi["min_price"]}, j["market"])

    run("DELETE FROM book WHERE isbn IN (%s, %s)", (TEST_ISBN, TEST_ISBN2))
    book_routes._recent_fetches.clear()
    books.fetch_book = fake_fetch(None)
    j = member.get(f"/books/lookup?isbn={TEST_ISBN}").get_json()
    check("書店查不到 → not_found", j["ok"] is False and j["status"] == "not_found" and "查不到" in j["message"], j)
    books.fetch_book = fake_fetch(crawler.BookLookupError("x"))
    j = member.get(f"/books/lookup?isbn={TEST_ISBN}").get_json()
    check("連不上書店 → error", j["ok"] is False and j["status"] == "error" and "連不上" in j["message"], j)

    fetch_calls.clear()
    books.fetch_book = fake_fetch(FAKE_BOOK)
    j = member.get(f"/books/lookup?isbn={TEST_ISBN}").get_json()
    check("第一次查到 → fetched，並存進資料庫",
          j["ok"] and j["status"] == "fetched" and one("SELECT COUNT(*) n FROM book WHERE isbn=%s", (TEST_ISBN,))["n"] == 1, j)
    check("沒人賣的書：行情是 0 人、不是台灣出版", j["market"]["on_sale"] == 0 and j["book"]["is_local"] is False, j)
    j = member.get(f"/books/lookup?isbn={TEST_ISBN}").get_json()
    check("再查一次 → cached，只連了書店 1 次", j["status"] == "cached" and fetch_calls == [TEST_ISBN], fetch_calls)

    # 查詢次數限制：一分鐘內「真的連出去」的次數有上限；資料庫已有的書不算
    book_routes._recent_fetches.clear()
    book_routes.FETCH_LIMIT = 3
    books.fetch_book = fake_fetch(None)
    codes = [member.get(f"/books/lookup?isbn={TEST_ISBN2}").status_code for _ in range(4)]
    check("連出去的查詢超過上限 → 第 4 次被擋（429）", codes == [200, 200, 200, 429], codes)
    r = member.get(f"/books/lookup?isbn={TEST_ISBN}")
    check("被擋的期間，資料庫已有的書照樣查得到", r.status_code == 200 and r.get_json()["status"] == "cached")
    other = client("c113151002@nkust.edu.tw")
    check("限制是每個人分開算", other.get(f"/books/lookup?isbn={TEST_ISBN2}").status_code == 200)
    book_routes.FETCH_LIMIT = real_limit
    book_routes._recent_fetches.clear()

    # ---------- 刊登時連到書 ----------
    GOOD = {"title": "測試用 二手課本", "description": "書況良好", "price": "250", "item_condition": "good",
            "category_id": BOOK_CATEGORY, "campus_id": "1"}

    def post_new(**over):
        return member.post("/items/new", data={**GOOD, "images": upload(PNG, "a.png"), **over},
                           content_type="multipart/form-data")

    def newest():
        return one("SELECT * FROM item WHERE item_id > %s ORDER BY item_id DESC LIMIT 1", (max_item_before,))

    def item_count():
        return one("SELECT COUNT(*) n FROM item")["n"]

    h = text(member.get("/items/new"))
    check("刊登頁有 ISBN 欄位與「帶入書籍資料」按鈕", 'id="isbn"' in h and 'id="isbnLookup"' in h and 'data-autofill="0"' in h)
    h = text(member.get(f"/items/new?isbn={info['isbn']}"))
    check("從比價頁過來：ISBN 已填好，並會自動帶入", f'value="{info["isbn"]}"' in h and 'data-autofill="1"' in h)

    books.fetch_book = no_network
    fetch_calls.clear()
    before = item_count()
    r = post_new(isbn=info["isbn"][:3] + "-" + info["isbn"][3:])
    new = newest()
    check("填 ISBN 刊登（資料庫已有的書）→ 商品連到那本書",
          r.status_code == 302 and new and new["book_id"] == multi["book_id"] and fetch_calls == [], (r.status_code, new and new["book_id"]))
    check("新刊登的書出現在比價頁", new["item_id"] in offer_ids_on(text(guest.get(f"/books/{multi['book_id']}"))))

    r = post_new()
    check("不填 ISBN 照常刊登，不連任何書", r.status_code == 302 and newest()["book_id"] is None)

    before = item_count()
    h = text(post_new(isbn="1234567890123"))
    check("ISBN 檢查碼不對 → 顯示錯誤，不刊登", "ISBN 格式不對" in h and item_count() == before)
    h = text(post_new(isbn=info["isbn"], category_id=OTHER_CATEGORY))
    check("填了 ISBN 但分類不是書籍 → 顯示錯誤，不刊登", "分類請選「書籍」" in h and item_count() == before)
    check("表單有錯時，查到的書仍然顯示在預覽（不用重查）",
          info["title"] in h.split('id="isbnPreview"', 1)[1][:1500]
          and 'isbn-preview d-flex gap-3 mt-3 "' in h.replace("  ", " "), "預覽區塊")

    run("DELETE FROM book WHERE isbn = %s", (TEST_ISBN,))
    h = text(post_new(isbn=TEST_ISBN, title=""))
    check("其他欄位有錯時，先不連書店查新書", "請輸入商品名稱" in h and fetch_calls == [], fetch_calls)

    books.fetch_book = fake_fetch(None)
    h = text(post_new(isbn=TEST_ISBN))
    check("送出時書店查不到 → 顯示錯誤，不刊登", "書店查不到這個 ISBN" in h and item_count() == before)
    books.fetch_book = fake_fetch(crawler.BookLookupError("x"))
    h = text(post_new(isbn=TEST_ISBN))
    check("送出時連不上書店 → 顯示錯誤，不刊登", "目前連不上書店網站" in h and item_count() == before)

    books.fetch_book = fake_fetch(FAKE_BOOK)
    r = post_new(isbn=TEST_ISBN, price="300")
    new = newest()
    fake_id = one("SELECT book_id FROM book WHERE isbn = %s", (TEST_ISBN,))
    check("沒按「帶入」直接送出新書的 ISBN → 送出時查書、存書、連上",
          r.status_code == 302 and fake_id and new["book_id"] == fake_id["book_id"], (r.status_code, fake_id))
    h = text(guest.get(f"/items/{new['item_id']}"))
    check("進口書（非台灣 ISBN）：顯示進口價，不算折數", "進口價" in h and 'id="bookDiscount"' not in h)

    # ---------- 編輯時改變連到的書 ----------
    books.fetch_book = no_network
    item_id = new["item_id"]
    h = text(member.get(f"/items/{item_id}/edit"))
    check("編輯頁帶出目前的 ISBN 與書籍預覽", f'value="{TEST_ISBN}"' in h and "測試用教科書" in h.split('id="isbnPreview"', 1)[1][:1500])

    def post_edit(**over):
        data = {**GOOD, "price": "300", **over}
        return member.post(f"/items/{item_id}/edit", data=data, content_type="multipart/form-data")

    r = post_edit(isbn=info["isbn"])
    check("編輯時換成另一本書", r.status_code == 302
          and one("SELECT book_id FROM item WHERE item_id=%s", (item_id,))["book_id"] == multi["book_id"])
    r = post_edit(isbn="")
    check("編輯時清空 ISBN → 不再連到書", r.status_code == 302
          and one("SELECT book_id FROM item WHERE item_id=%s", (item_id,))["book_id"] is None)
    h = text(post_edit(isbn="97812"))
    check("編輯時 ISBN 格式不對 → 顯示錯誤，不儲存", "ISBN 格式不對" in h
          and one("SELECT book_id FROM item WHERE item_id=%s", (item_id,))["book_id"] is None)
finally:
    books.fetch_book = real_fetch
    book_routes.FETCH_LIMIT = real_limit
    book_routes._recent_fetches.clear()
    with app.app_context():
        execute("DELETE FROM item WHERE item_id > %s", (max_item_before,))   # item_image 會跟著刪
        execute("DELETE FROM book WHERE isbn IN (%s, %s)", (TEST_ISBN, TEST_ISBN2))
        execute("ALTER TABLE item AUTO_INCREMENT = 1")
        left = query("SELECT COUNT(*) AS n FROM book WHERE isbn IN (%s, %s)", (TEST_ISBN, TEST_ISBN2), one=True)["n"]
    uploads_cleanup(app, disk_before)
    check("測試資料已清乾淨", left == 0 and one("SELECT MAX(item_id) m FROM item")["m"] == max_item_before
          and uploads_snapshot(app) == disk_before)

print(f"\n{sum(ok for _, ok in results)}/{len(results)} 通過")
