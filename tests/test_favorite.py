import testenv  # noqa: F401  測試一律用獨立的測試資料庫（要排在載入 app、config 之前）
import os
import re
import sys
sys.path.insert(0, sys.argv[1])
os.chdir(sys.argv[1])

from flask.testing import FlaskClient
from app import app
from db import query, execute

app.config["TESTING"] = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testlib import use_csrf_client
use_csrf_client(app)

results = []
A, B, C = "c113151001@nkust.edu.tw", "c113151002@nkust.edu.tw", "c113151003@nkust.edu.tw"


def check(label, ok, detail=""):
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


def user(email):
    return one("SELECT user_id, nickname FROM users WHERE email=%s", (email,))


def client(email):
    c = app.test_client()
    c.post("/auth/login", data={"email": email, "password": "password123"})
    return c


def order_ids(h):
    return [int(x) for x in re.findall(r"訂單 #(\d+) ·", h)]


def order(oid):
    return one("SELECT o.status, i.status AS item_status FROM orders o JOIN item i ON i.item_id=o.item_id WHERE order_id=%s",
               (oid,))


a, b, c_ = user(A), user(B), user(C)
max_order = one("SELECT MAX(order_id) m FROM orders")["m"]
max_noti = one("SELECT MAX(noti_id) m FROM notification")["m"]
a_items = q("SELECT item_id, title FROM item WHERE seller_id=%s AND status='available' ORDER BY item_id LIMIT 3",
            (a["user_id"],))
touched = [x["item_id"] for x in a_items]
ca, cb, cc = client(A), client(B), client(C)


def place(cl, item_id):
    cl.post(f"/orders/place/{item_id}")
    return one("SELECT MAX(order_id) m FROM orders")["m"]


def notis_for(uid_):
    return [r["content"] for r in q("SELECT content FROM notification WHERE noti_id > %s AND user_id=%s ORDER BY noti_id",
                                    (max_noti, uid_))]


ADMIN = "admin@nkust.edu.tw"
BANNED = "c113151030@nkust.edu.tw"


def flashed(cl, path="/"):
    return text(cl.get(path))


def guest():
    return FlaskClient(app, app.response_class, use_cookies=True)


def raw_login(email):
    """不自動帶 CSRF token 的已登入客戶端（測試 CSRF 用）。"""
    raw = guest()
    tok = re.search(r'name="csrf_token" value="([^"]+)"', text(raw.get("/auth/login"))).group(1)
    raw.post("/auth/login", data={"email": email, "password": "password123", "csrf_token": tok})
    return raw


it = [x["item_id"] for x in a_items]
orig = {i: one("SELECT status, price FROM item WHERE item_id=%s", (i,)) for i in it}
# 種子資料的停權會員沒有商品，所以測試期間暫時停權賣家 10（finally 會還原）
banned = user("c113151010@nkust.edu.tw")
banned_item = one("SELECT item_id FROM item WHERE seller_id=%s AND status='available' LIMIT 1", (banned["user_id"],))


def fav(uid_, iid):
    return one("SELECT 1 x FROM favorite WHERE user_id=%s AND item_id=%s", (uid_, iid)) is not None


def favcount(iid):
    return one("SELECT COUNT(*) n FROM favorite WHERE item_id=%s", (iid,))["n"]


try:
    check("準備：停權測試用的賣家有可購買商品", banned_item is not None)
    run("UPDATE users SET status='banned' WHERE user_id=%s", (banned["user_id"],))
    for i in it:
        run("DELETE FROM favorite WHERE user_id=%s AND item_id=%s", (b["user_id"], i))
    r = guest().get(f"/items/{it[0]}")
    check("訪客看到的收藏按鈕是登入連結", "/auth/login?next=" in text(r) and "bi-heart" in text(r))
    r = app.test_client().post(f"/items/{it[0]}/favorite")
    check("訪客按收藏 → 導向登入", r.status_code == 302 and "/auth/login" in r.headers["Location"])

    n0 = favcount(it[0])
    r = cb.post(f"/items/{it[0]}/favorite")
    check("收藏成功：寫入 favorite", fav(b["user_id"], it[0]) and favcount(it[0]) == n0 + 1)
    check("導回商品頁並顯示訊息", r.headers["Location"] == f"/items/{it[0]}")
    h = text(cb.get(f"/items/{it[0]}"))
    check("商品頁顯示「已收藏」與新的收藏數", "已收藏" in h and f"{n0 + 1} 人" in h)
    cb.post(f"/items/{it[0]}/favorite")
    check("再按一次 → 取消收藏", not fav(b["user_id"], it[0]) and favcount(it[0]) == n0)
    check("顯示「已取消收藏」", "已取消收藏" in text(cb.get(f"/items/{it[0]}")))

    ca.post(f"/items/{it[0]}/favorite")
    check("不能收藏自己的商品", not fav(a["user_id"], it[0]) and "不能收藏自己的商品" in text(ca.get(f"/items/{it[0]}")))
    check("賣家自己的商品頁沒有收藏按鈕", 'action="/items/%d/favorite"' % it[0] not in text(ca.get(f"/items/{it[0]}")))
    check("不存在的商品 → 404", cb.post("/items/999999/favorite").status_code == 404)
    run("UPDATE item SET status='removed' WHERE item_id=%s", (it[1],))
    check("已下架商品 → 404", cb.post(f"/items/{it[1]}/favorite").status_code == 404)
    run("UPDATE item SET status='available' WHERE item_id=%s", (it[1],))
    check("停權賣家的商品 → 404", cb.post(f"/items/{banned_item['item_id']}/favorite").status_code == 404)
    r = cb.post(f"/items/{it[0]}/favorite", data={"next": "https://evil.example/"})
    check("next 是外部網址 → 改回商品頁", r.headers["Location"] == f"/items/{it[0]}")
    r = cb.post(f"/items/{it[0]}/favorite", data={"next": "/my/favorites"})
    check("next 是站內網址 → 照用", r.headers["Location"] == "/my/favorites")

    # ---------- 收藏清單 ----------
    cb.post(f"/items/{it[1]}/favorite"); cb.post(f"/items/{it[2]}/favorite"); cb.post(f"/items/{it[0]}/favorite")
    run("UPDATE item SET status='reserved' WHERE item_id=%s", (it[1],))
    run("UPDATE item SET status='removed' WHERE item_id=%s", (it[2],))
    run("INSERT IGNORE INTO favorite (user_id, item_id) VALUES (%s, %s)", (b["user_id"], banned_item["item_id"]))
    h = text(cb.get("/my/favorites"))
    links = re.findall(r'href="/items/(\d+)"\s+class="stretched-link', h)
    check("收藏清單：有可購買與已預約的商品", str(it[0]) in links and str(it[1]) in links)
    check("收藏清單：已下架的不顯示", str(it[2]) not in links)
    check("收藏清單：停權賣家的商品不顯示", str(banned_item["item_id"]) not in links)
    check("可購買的排在前面、已預約有標示", links.index(str(it[0])) < links.index(str(it[1])) and "已被預約" in h)
    expected = q("""SELECT f.item_id FROM favorite f JOIN item i ON i.item_id=f.item_id JOIN users u ON u.user_id=i.seller_id
                    WHERE f.user_id=%s AND i.status<>'removed' AND u.status='active'""", (b["user_id"],))
    check("收藏清單筆數與資料庫一致", len(links) == len(expected), f"{len(links)}/{len(expected)}")
    r = cb.post(f"/items/{it[0]}/favorite", data={"next": "/my/favorites"})
    check("在清單上取消收藏 → 回到清單且消失", r.headers["Location"] == "/my/favorites"
          and not re.search(rf'href="/items/{it[0]}"\s+class="stretched-link', text(cb.get("/my/favorites"))))
    check("導覽列有「我的收藏」", 'href="/my/favorites"' in text(cb.get("/")))
    check("收藏清單需要登入", guest().get("/my/favorites").status_code == 302)

    # ---------- 降價通知（觸發程序 trg_item_price_drop） ----------
    run("UPDATE item SET status='available' WHERE item_id=%s", (it[1],))
    p = orig[it[1]]["price"]
    run("UPDATE item SET price=%s WHERE item_id=%s", (p + 10, it[1]))
    check("漲價 → 不通知", not [n for n in notis_for(b["user_id"]) if "降價" in n])
    run("UPDATE item SET price=%s WHERE item_id=%s", (max(p - 1, 0), it[1]))
    nn = [n for n in notis_for(b["user_id"]) if "降價" in n]
    check("降價 → 收藏者收到降價通知", len(nn) == 1 and f"${p + 10:,}" in nn[0] and f"${max(p - 1, 0):,}" in nn[0], str(nn))
    check("降價通知不會發給沒收藏的人", not [n for n in notis_for(c_["user_id"]) if "降價" in n])
    check("通知類型是 price_drop", one("SELECT type FROM notification WHERE noti_id > %s AND user_id=%s ORDER BY noti_id DESC LIMIT 1",
                                         (max_noti, b["user_id"]))["type"] == "price_drop")
    check("沒帶 CSRF → 400", raw_login(B).post(f"/items/{it[0]}/favorite").status_code == 400)
finally:
    run("UPDATE users SET status='active' WHERE user_id=%s", (banned["user_id"],))
    for i, o in orig.items():
        run("UPDATE item SET status=%s, price=%s WHERE item_id=%s", (o["status"], o["price"], i))
        run("DELETE FROM favorite WHERE user_id=%s AND item_id=%s", (b["user_id"], i))
    if banned_item:
        run("DELETE FROM favorite WHERE user_id=%s AND item_id=%s", (b["user_id"], banned_item["item_id"]))
    run("DELETE FROM notification WHERE noti_id > %s", (max_noti,))
    run("ALTER TABLE notification AUTO_INCREMENT = 1")
    print("\n已還原商品狀態、價格、收藏與通知")

print(f"\n{sum(ok for _, ok in results)}/{len(results)} 通過")
