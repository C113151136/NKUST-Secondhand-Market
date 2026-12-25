import testenv  # noqa: F401  測試一律用獨立的測試資料庫（要排在載入 app、config 之前）
import os
import re
import sys
sys.path.insert(0, sys.argv[1])
os.chdir(sys.argv[1])

from app import app
from db import query, execute

app.config["TESTING"] = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testlib import use_csrf_client
use_csrf_client(app)
results = []


def check(label, ok, detail=""):
    results.append((label, ok))
    print(("✅" if ok else "❌"), label, detail)


def text(r):
    return r.get_data(as_text=True)


def login(c, email):
    r = c.post("/auth/login", data={"email": email, "password": "password123"})
    assert r.status_code == 302, f"登入失敗 {email}"


def one(sql, args=()):
    with app.app_context():
        return query(sql, args, one=True)


avail = one("""SELECT i.*, u.email AS seller_email FROM item i JOIN users u ON u.user_id=i.seller_id
               WHERE i.status='available' ORDER BY i.item_id LIMIT 1""")
reserved = one("SELECT item_id FROM item WHERE status='reserved' LIMIT 1")
sold = one("SELECT item_id FROM item WHERE status='sold' LIMIT 1")
removed = one("""SELECT i.item_id, u.email AS seller_email FROM item i JOIN users u ON u.user_id=i.seller_id
                 WHERE i.status='removed' LIMIT 1""")
other = one("""SELECT email FROM users WHERE role='member' AND status='active'
               AND email NOT IN (%s, %s) LIMIT 1""",
            (avail["seller_email"], removed["seller_email"]))["email"]
iid = avail["item_id"]
url = f"/items/{iid}"
# 範例商品現在都有封面：先把這件商品原本的圖暫時移開，測完原樣放回
with app.app_context():
    orig_imgs = query("SELECT image_id, file_path, sort_order FROM item_image WHERE item_id=%s", (iid,))

try:
    with app.app_context():
        execute("DELETE FROM item_image WHERE item_id=%s", (iid,))
    guest = app.test_client()
    r = guest.get(url)
    h = text(r)
    check("詳細頁可開啟", r.status_code == 200)
    check("顯示標題、價格、說明", avail["title"] in h and f"${avail['price']:,}" in h
          and avail["description"].split("\n")[0] in h)
    check("說明保留換行（原文換行 + pre-line 樣式）", "\n" in avail["description"]
          and re.search(r'item-description">[^<]*\n', h) is not None)

    fav = one("SELECT COUNT(*) n FROM favorite WHERE item_id=%s", (iid,))["n"]
    sold_n = one("""SELECT COUNT(*) n FROM orders o JOIN item i ON i.item_id=o.item_id
                    WHERE i.seller_id=%s AND o.status='completed'""", (avail["seller_id"],))["n"]
    check("收藏數與資料庫相符", f"{fav} 人" in h, f"{fav} 人")
    check("賣家已成交筆數與資料庫相符", f"已成交 {sold_n} 筆" in h, f"{sold_n} 筆")
    check("沒有圖片時顯示佔位圖", "item-cover-empty" in h and "carousel" not in h)
    check("訪客看到「登入後購買」並帶回原頁", f'/auth/login?next=/items/{iid}' in h.replace("%2F", "/"))

    check("首頁卡片連到詳細頁", 'href="/items/' in text(guest.get("/")) and "stretched-link" in text(guest.get("/")))
    check("不存在的商品回 404", guest.get("/items/999999").status_code == 404)
    check("網址不是數字回 404", guest.get("/items/abc").status_code == 404)
    check("已預約的商品顯示「已被預約」", "已被預約" in text(guest.get(f"/items/{reserved['item_id']}")))
    check("已售出的商品顯示「已售出」", "已售出" in text(guest.get(f"/items/{sold['item_id']}")))

    rurl = f"/items/{removed['item_id']}"
    check("已下架：訪客看不到（404）", guest.get(rurl).status_code == 404)
    c_other = app.test_client(); login(c_other, other)
    check("已下架：其他會員看不到（404）", c_other.get(rurl).status_code == 404)
    c_seller_r = app.test_client(); login(c_seller_r, removed["seller_email"])
    r = c_seller_r.get(rurl)
    check("已下架：賣家本人看得到並有提示", r.status_code == 200 and "已下架" in text(r))
    c_admin = app.test_client(); login(c_admin, "admin@nkust.edu.tw")
    check("已下架：管理員看得到", c_admin.get(rurl).status_code == 200)

    h = text(c_other.get(url))
    check("其他會員看到「我要買」（尚未開放）", "我要買" in h and "登入後購買" not in h)
    c_seller = app.test_client(); login(c_seller, avail["seller_email"])
    check("賣家看自己可購買的商品顯示「編輯商品」", "編輯商品" in text(c_seller.get(url)))
    h = text(c_seller_r.get(rurl))
    check("賣家看自己下架的商品顯示「重新上架」，不能編輯", "重新上架" in h and "編輯商品" not in h)

    # 暫時加兩張圖、說明改成 HTML
    with app.app_context():
        execute("INSERT INTO item_image (item_id, file_path, sort_order) VALUES (%s,'uploads/b.jpg',1),(%s,'uploads/a.jpg',0)",
                (iid, iid))
        execute("UPDATE item SET description=%s WHERE item_id=%s", ("<img src=x onerror=alert(1)>", iid))
    h = text(guest.get(url))
    check("多張圖時顯示輪播與縮圖", "carousel-item" in h and h.count("detail-thumb") == 2)
    check("圖片依 sort_order 排序（封面在前）", h.find("uploads/a.jpg") < h.find("uploads/b.jpg"))
    check("說明中的 HTML 被跳脫", "<img src=x onerror" not in h and "&lt;img src=x" in h)
finally:
    with app.app_context():
        execute("DELETE FROM item_image WHERE item_id=%s", (iid,))
        for im in orig_imgs:   # 原本的封面原樣放回（同一個 image_id）
            execute("INSERT INTO item_image (image_id, item_id, file_path, sort_order) VALUES (%s, %s, %s, %s)",
                    (im["image_id"], iid, im["file_path"], im["sort_order"]))
        execute("ALTER TABLE item_image AUTO_INCREMENT = 1")
        execute("UPDATE item SET description=%s WHERE item_id=%s", (avail["description"], iid))
    back = one("SELECT description FROM item WHERE item_id=%s", (iid,))["description"]
    imgs = one("SELECT COUNT(*) n FROM item_image")["n"]
    print(f"\n已還原：商品 #{iid} 說明{'相同' if back == avail['description'] else '不同！'}，item_image {imgs} 筆")

print(f"\n{sum(ok for _, ok in results)}/{len(results)} 通過")
