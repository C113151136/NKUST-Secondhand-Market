"""瀏覽器實測：教科書專區 → 比價頁 → 刊登時輸入 ISBN 帶入書籍資料 → 商品頁的書籍資料 → 手機版畫面。

其中「第一次查一本新書」會真的連到網路書店（爬蟲），需要網路；其他步驟用資料庫已有的書。
用法：.venv\\Scripts\\python tests\\pw_book.py <專案根目錄>
"""
import testenv  # noqa: F401  測試一律用獨立的測試資料庫（要排在載入 app、config 之前）
import os
import re
import sys
from urllib.parse import quote

sys.path.insert(0, sys.argv[1]); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pwlib import BASE, browser, login, new_page, server, shot
from app import app
from db import execute, query
from testlib import uploads_cleanup, uploads_snapshot

MEMBER = "c113151001@nkust.edu.tw"
ITEM_PAGE = re.compile(r"/items/\d+$")      # 商品頁的網址（送出成功後會到這裡）
LIVE_ISBN = "9789861371955"     # 《被討厭的勇氣》：測試前後都會從 book 表刪掉，確保每次都是「第一次查」
PHOTO = os.path.join(sys.argv[1], "sql", "seed_images", "book-stack.jpg")


def one(sql, a=()):
    with app.app_context():
        return query(sql, a, one=True)


def run(sql, a=()):
    with app.app_context():
        return execute(sql, a)


errors, results = [], []


def check(label, ok, d=""):
    results.append(bool(ok))
    print("✅" if ok else "❌", label, d)


# 一本有兩個人以上在賣的書（比價頁才有東西可比）
book = one("""SELECT b.book_id, b.isbn, b.title, b.list_price, COUNT(*) AS on_sale, MIN(i.price) AS min_price
                FROM book b
                JOIN item  i ON i.book_id = b.book_id AND i.status = 'available'
                JOIN users u ON u.user_id = i.seller_id AND u.status = 'active'
               GROUP BY b.book_id HAVING COUNT(*) >= 2 ORDER BY b.book_id LIMIT 1""")
max_item = one("SELECT MAX(item_id) m FROM item")["m"]
disk_before = uploads_snapshot(app)
run("DELETE FROM book WHERE isbn = %s AND NOT EXISTS (SELECT 1 FROM item WHERE item.book_id = book.book_id)", (LIVE_ISBN,))

COVERS_JS = """() => { const imgs = [...document.querySelectorAll('.book-cover img')];
                       return {total: imgs.length, loaded: imgs.filter(i => i.complete && i.naturalWidth > 0).length}; }"""

try:
    with server(), browser() as b:
        # ---------- 訪客：首頁精選 → 教科書專區 → 比價頁 ----------
        pg = new_page(b, errors)
        pg.goto(BASE + "/"); pg.wait_for_load_state("networkidle")
        check("首頁有教科書專區精選", pg.locator("#hotBooks .book-tile").count() > 0, f"{pg.locator('#hotBooks .book-tile').count()} 本")
        print(shot(pg, "book_home", full=False))

        pg.click("nav a[href='/books/']"); pg.wait_for_load_state("networkidle")
        cards = pg.locator(".book-card").count()
        check("從導覽列進教科書專區，有列出書", cards > 0, f"{cards} 本")
        covers = pg.evaluate(COVERS_JS)
        check("書的封面圖有顯示（需要網路；沒網路時會顯示書本圖示）", covers["loaded"] > 0, covers)
        print(shot(pg, "book_index"))

        with pg.expect_navigation():        # 換排序會送出表單，要等新頁面載入
            pg.select_option("#sortSelect", "discount")
        check("切換排序會重新查詢", "sort=discount" in pg.url, pg.url)

        # 搜尋框打了 ISBN 但還沒按「找書」就換排序：只重排目前的列表，不能跳到那本書的比價頁
        title_word, fan = quote(book["title"][:3]), quote("電風扇")
        for path, box in ((f"/books/?q={title_word}&sort=new", "#bookSearchForm input[name=q]"),
                          (f"/search?q={fan}&sort=price_desc", "#filterForm input[name=q]"),
                          ("/books/", "#bookSearchForm input[name=q]"),
                          ("/search?campus=1&page=1", "#filterForm input[name=q]")):
            pg.goto(BASE + path)
            new_sort = "price" if path.startswith("/books") else "price_asc"
            pg.fill(box, book["isbn"])
            with pg.expect_navigation():
                pg.select_option("#sortSelect", new_sort)
            check(f"{path} 打了 ISBN 沒送出就換排序，留在原本的列表",
                  pg.url.startswith(BASE + path.split("?")[0] + "?") and f"sort={new_sort}" in pg.url
                  and book["isbn"] not in pg.url and "page=" not in pg.url
                  and all(p in pg.url for p in (f"q={title_word}", f"q={fan}", "campus=1") if p in path), pg.url)
            pg.go_back(); pg.wait_for_load_state("networkidle")
            check(f"{path} 按上一頁回來，選單顯示的是這一頁的排序",
                  pg.input_value("#sortSelect") == pg.evaluate("document.querySelector('form input[name=sort]').value"),
                  pg.input_value("#sortSelect"))
        pg.goto(BASE + "/books/?sort=discount")

        pg.fill("#bookSearchForm input[name=q]", book["isbn"]); pg.press("#bookSearchForm input[name=q]", "Enter")
        pg.wait_for_load_state("networkidle")
        check("在教科書專區輸入 ISBN → 直接到比價頁", pg.url.endswith(f"/books/{book['book_id']}"), pg.url)
        check("比價頁列出所有在賣的商品", pg.locator("#bookOffers a").count() == book["on_sale"],
              f"{pg.locator('#bookOffers a').count()} / {book['on_sale']}")
        check("比價頁標出最低價", pg.locator("#bookOffers .text-bg-success").count() >= 1)
        print(shot(pg, "book_detail"))

        pg.locator("#bookOffers a").first.click(); pg.wait_for_load_state("networkidle")
        check("點進最便宜的那件商品，商品頁有書籍資料與折數",
              pg.locator("#bookInfo").count() == 1 and pg.locator("#bookDiscount").count() == 1)
        print(shot(pg, "book_item"))

        # ---------- 會員：刊登時輸入 ISBN ----------
        login(pg, MEMBER)
        pg.goto(BASE + "/items/new")
        check("還沒查書時，預覽是收起來的", not pg.locator("#isbnPreview").is_visible())

        pg.fill("#isbn", "12345"); pg.click("#isbnLookup")
        pg.wait_for_function("document.getElementById('isbnMessage').textContent.includes('格式不對')")
        check("ISBN 格式不對 → 當場顯示錯誤訊息", not pg.locator("#isbnPreview").is_visible())

        # 資料庫已有的書（不連書店）
        pg.fill("#isbn", book["isbn"]); pg.press("#isbn", "Enter")
        pg.wait_for_selector("#isbnPreview:not(.d-none)")
        check("在 ISBN 欄按 Enter 是查書，不會送出表單", pg.url.endswith("/items/new"))
        check("帶入：商品名稱填好書名", pg.input_value("#title") == book["title"], pg.input_value("#title"))
        check("帶入：分類自動選「書籍」", pg.locator("#category_id option:checked").inner_text() == "書籍")
        check("帶入：商品說明預填作者、出版社、ISBN",
              all(x in pg.input_value("#description") for x in ("作者：", "出版社：", f"ISBN：{book['isbn']}")))
        check("帶入：預覽顯示定價與站上行情",
              f"定價 ${book['list_price']:,}" in pg.inner_text("#isbnPrice")
              and f"{book['on_sale']} 個人在賣" in pg.inner_text("#isbnMarket"), pg.inner_text("#isbnMarket"))
        check("帶入：提示資料庫已經有這本書", "資料庫已經有" in pg.inner_text("#isbnMessage"))
        pg.fill("#price", str(book["list_price"] // 2))
        check("輸入售價 → 即時提示是定價的幾折", "5 折" in pg.inner_text("#isbnHint"), pg.inner_text("#isbnHint"))
        check("折數提示緊接在價格欄下方",
              0 <= pg.locator("#isbnHint").bounding_box()["y"] - sum(pg.locator("#price").bounding_box()[k] for k in ("y", "height")) <= 10)
        pg.fill("#price", str(book["list_price"] + 100))
        check("售價高於定價 → 提醒不容易賣出", "不低於新書定價" in pg.inner_text("#isbnHint"))
        pg.wait_for_timeout(1500)
        print(shot(pg, "book_form_cached"))

        pg.fill("#isbn", book["isbn"][:-1])
        check("改了 ISBN，舊的預覽與折數提示會收起來",
              not pg.locator("#isbnPreview").is_visible() and pg.inner_text("#isbnHint") == "")

        # 帶入一本之後換另一本：系統帶入的內容要跟著換，自己打的字保留
        second = one("SELECT isbn, title, author FROM book WHERE book_id <> %s AND author IS NOT NULL ORDER BY book_id LIMIT 1",
                     (book["book_id"],))

        def look_up(value):
            pg.fill("#isbn", value); pg.click("#isbnLookup"); pg.wait_for_selector("#isbnPreview:not(.d-none)")

        def filled_with(b, other):
            text = pg.input_value("#description")
            return (pg.input_value("#title") == b["title"] and f"ISBN：{b['isbn']}" in text and other["isbn"] not in text
                    and text.count("作者：") == 1 and text.endswith("書況：九成新"))

        pg.goto(BASE + "/items/new")
        look_up(book["isbn"])
        pg.fill("#description", pg.input_value("#description") + "九成新"); pg.fill("#price", "180")
        look_up(second["isbn"])
        check("換另一本書：名稱與說明換成新的書，自己打的書況與價格保留",
              filled_with(second, book) and pg.input_value("#price") == "180", repr(pg.input_value("#description")))
        pg.click("form[enctype] button[type=submit]"); pg.wait_for_load_state("networkidle")      # 沒選圖片 → 表單重新顯示
        check("缺圖片送出 → 表單重新顯示，內容還在", filled_with(second, book) and pg.locator("#images.is-invalid").count() == 1)
        look_up(book["isbn"])
        check("表單重新顯示之後再換另一本書，也會更新", filled_with(book, second), repr(pg.input_value("#description")))
        pg.fill("#title", book["title"] + " 附筆記"); look_up(second["isbn"])
        check("名稱後面自己加的字保留，書名換新", pg.input_value("#title") == second["title"] + " 附筆記", pg.input_value("#title"))
        pg.fill("#title", "學長的課本"); look_up(book["isbn"])
        check("名稱整個是自己取的就不動，並提醒確認",
              pg.input_value("#title") == "學長的課本" and "保留你自己填的" in pg.inner_text("#isbnMessage"), pg.inner_text("#isbnMessage"))

        # 改了 ISBN 沒按「帶入」就送出 → 先不送出，自動帶入並請使用者確認；選好的圖片還在
        pg.goto(BASE + "/items/new")
        look_up(book["isbn"])
        pg.fill("#price", "180"); pg.select_option("#item_condition", "good"); pg.select_option("#campus_id", index=1)
        pg.set_input_files("#images", PHOTO)
        pg.fill("#isbn", second["isbn"]); pg.click("form[enctype] button[type=submit]")
        pg.wait_for_selector("#isbnPreview:not(.d-none)"); pg.wait_for_timeout(300)
        check("沒按帶入就送出：沒有刊登，名稱換成新的書並請使用者確認",
              one("SELECT MAX(item_id) m FROM item")["m"] == max_item and pg.input_value("#title") == second["title"]
              and "確認下面的內容後再送出" in pg.inner_text("#isbnMessage"), pg.inner_text("#isbnMessage"))
        check("訊息在畫面上看得到，選好的圖片還在",
              pg.evaluate("document.querySelector('#isbn').getBoundingClientRect().top > document.querySelector('nav').getBoundingClientRect().bottom")
              and pg.evaluate("document.querySelector('#images').files.length") == 1)
        print(shot(pg, "book_form_confirm", full=False))
        pg.fill("#isbn", "9786264018900"); pg.click("form[enctype] button[type=submit]")
        pg.wait_for_function("document.querySelector('#isbnMessage').classList.contains('text-danger')")
        check("ISBN 打錯就送出：當場提示，不刊登", "ISBN 格式不對" in pg.inner_text("#isbnMessage")
              and one("SELECT MAX(item_id) m FROM item")["m"] == max_item)
        pg.fill("#isbn", second["isbn"][:3] + "-" + second["isbn"][3:]); pg.click("form[enctype] button[type=submit]")
        pg.wait_for_url(ITEM_PAGE, timeout=10000)
        added = one("SELECT i.item_id, i.title, b.isbn FROM item i JOIN book b USING (book_id) ORDER BY i.item_id DESC LIMIT 1")
        check("ISBN 改回帶入過的那本（有沒有連字號都可以）→ 直接刊登，名稱與書一致",
              added["item_id"] > max_item and added["isbn"] == second["isbn"] and added["title"] == second["title"], added)
        run("DELETE FROM item WHERE item_id = %s", (added["item_id"],))

        # 有填 ISBN → 分類鎖定為書籍；清空 → 回到原本選的分類
        def category_state():
            return (pg.locator("#category_id option:checked").inner_text(), pg.locator("#category_id").is_disabled(),
                    pg.locator("#categoryLockHint").is_visible(),
                    pg.evaluate("new FormData(document.querySelector('form[enctype]')).getAll('category_id').length"))

        pg.goto(BASE + "/items/new")
        pg.select_option("#category_id", label="3C 電子")
        check("沒填 ISBN：分類可以自由選", category_state() == ("3C 電子", False, False, 1), category_state())
        pg.fill("#isbn", "978")
        check("填了 ISBN：分類鎖定為書籍並顯示說明，仍會送出分類", category_state() == ("書籍", True, True, 1), category_state())
        pg.fill("#isbn", "")
        check("清空 ISBN：解除鎖定，回到原本選的分類", category_state() == ("3C 電子", False, False, 1), category_state())

        # 第一次查一本新書：真的連到網路書店
        pg.goto(BASE + "/items/new")
        pg.fill("#isbn", "978-986-137-195-5"); pg.click("#isbnLookup")
        try:
            pg.wait_for_selector("#isbnPreview:not(.d-none)", timeout=40000)
            fetched = True
        except Exception:
            fetched = False
        check("第一次查新書：連到網路書店抓回資料（需要網路）", fetched, pg.inner_text("#isbnMessage"))
        if fetched:
            check("新書：書名、作者正確", "被討厭的勇氣" in pg.input_value("#title") and "岸見一郎" in pg.inner_text("#isbnMeta"),
                  pg.input_value("#title"))
            check("新書：提示已從網路書店查到並存進資料庫", "已從網路書店查到" in pg.inner_text("#isbnMessage"))
            check("新書：已經存進 book 表", one("SELECT list_price FROM book WHERE isbn = %s", (LIVE_ISBN,)) == {"list_price": 300})
            check("新書：ISBN 欄位整理成 13 碼", pg.input_value("#isbn") == LIVE_ISBN)
            pg.fill("#price", "120"); pg.select_option("#item_condition", "good"); pg.select_option("#campus_id", index=1)
            pg.fill("#description", pg.input_value("#description") + "幾乎沒有畫記。")
            pg.set_input_files("#images", PHOTO)
            pg.wait_for_timeout(1500)
            print(shot(pg, "book_form_fetched"))
            pg.click("form[enctype] button[type=submit]"); pg.wait_for_load_state("networkidle")
            new = one("SELECT item_id, book_id FROM item WHERE item_id > %s ORDER BY item_id DESC LIMIT 1", (max_item,))
            check("送出後刊登成功，商品連到這本書", new and new["book_id"] and f"/items/{new['item_id']}" in pg.url, pg.url)
            check("新商品頁顯示 4 折與書籍資料", "4 折" in pg.inner_text("#bookDiscount") and LIVE_ISBN in pg.inner_text("#bookInfo"),
                  pg.locator("#bookDiscount").inner_text() if pg.locator("#bookDiscount").count() else "沒有折數")
            check("鎖定的分類有正確存成「書籍」",
                  one("SELECT c.name FROM item i JOIN category c USING (category_id) WHERE i.item_id = %s", (new["item_id"],))["name"] == "書籍")
            print(shot(pg, "book_item_new"))

            # 從比價頁按「我也有這本要賣」
            pg.click("#bookInfo a"); pg.wait_for_load_state("networkidle")
            pg.click("text=我也有這本要賣"); pg.wait_for_selector("#isbnPreview:not(.d-none)")
            check("從比價頁按「我也有這本要賣」→ 刊登頁自動帶入這本書",
                  pg.input_value("#isbn") == LIVE_ISBN and "被討厭的勇氣" in pg.input_value("#title"))
            check("這次是直接讀資料庫，並顯示站上已有 1 個人在賣",
                  "資料庫已經有" in pg.inner_text("#isbnMessage") and "1 個人在賣" in pg.inner_text("#isbnMarket"))

            # 編輯：帶出原本的書
            pg.goto(BASE + f"/items/{new['item_id']}/edit")
            check("編輯頁帶出原本的 ISBN 與書籍預覽",
                  pg.input_value("#isbn") == LIVE_ISBN and pg.locator("#isbnPreview").is_visible())
            check("編輯頁：有 ISBN 的商品一打開就鎖定分類", category_state() == ("書籍", True, True, 1), category_state())
            pg.fill("#isbn", ""); pg.select_option("#category_id", label="其他")
            pg.click("form[enctype] button[type=submit]"); pg.wait_for_load_state("networkidle")
            check("編輯頁：清空 ISBN 後可以改成別的分類並儲存",
                  one("SELECT c.name, i.book_id FROM item i JOIN category c USING (category_id) WHERE i.item_id = %s",
                      (new["item_id"],)) == {"name": "其他", "book_id": None}, pg.url)

        # ---------- 手機版 ----------
        m = new_page(b, errors, 390, 844)
        m.goto(BASE + "/books/"); m.wait_for_load_state("networkidle"); m.wait_for_timeout(800)
        check("手機版教科書專區不會橫向捲動", m.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
        print(shot(m, "book_index_mobile", full=False))
        m.goto(BASE + f"/books/{book['book_id']}"); m.wait_for_load_state("networkidle")
        check("手機版比價頁不會橫向捲動", m.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
        print(shot(m, "book_detail_mobile", full=False))
        login(m, MEMBER)
        m.goto(BASE + f"/items/new?isbn={book['isbn']}"); m.wait_for_selector("#isbnPreview:not(.d-none)")
        check("手機版刊登頁不會橫向捲動", m.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
        print(shot(m, "book_form_mobile", full=False))
finally:
    run("DELETE FROM item WHERE item_id > %s", (max_item,))
    run("ALTER TABLE item AUTO_INCREMENT = 1")
    run("DELETE FROM book WHERE isbn = %s", (LIVE_ISBN,))
    uploads_cleanup(app, disk_before)

check("測試資料已清乾淨", one("SELECT MAX(item_id) m FROM item")["m"] == max_item
      and one("SELECT COUNT(*) n FROM book WHERE isbn = %s", (LIVE_ISBN,))["n"] == 0 and uploads_snapshot(app) == disk_before)
check("沒有 JS 錯誤或伺服器錯誤", not errors, str(errors[:3]))
print(f"\n{sum(results)}/{len(results)} 通過")
