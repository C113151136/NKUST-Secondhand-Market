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


try:
    # ---------- 頁面與列表 ----------
    r = app.test_client().get("/orders/my")
    check("訪客 → 導向登入", r.status_code == 302 and "/auth/login" in r.headers["Location"])
    check("導覽列選單有「我的訂單」", 'href="/orders/my"' in text(ca.get("/")))

    for email, cl in [(A, ca), (B, cb)]:
        uid_ = user(email)["user_id"]
        buying = q("""SELECT order_id FROM orders WHERE buyer_id=%s
                      ORDER BY (status IN ('pending','accepted')) DESC, created_at DESC, order_id DESC""", (uid_,))
        selling = q("""SELECT o.order_id FROM orders o JOIN item i ON i.item_id=o.item_id WHERE i.seller_id=%s
                       ORDER BY (o.status IN ('pending','accepted')) DESC, o.created_at DESC, o.order_id DESC""", (uid_,))
        hb, hs = text(cl.get("/orders/my")), text(cl.get("/orders/my?tab=selling"))
        check(f"{email[:10]}：「我買的」與資料庫一致（進行中在前）", order_ids(hb) == [r_["order_id"] for r_ in buying],
              f"{len(buying)} 筆")
        check(f"{email[:10]}：「我賣的」與資料庫一致（進行中在前）", order_ids(hs) == [r_["order_id"] for r_ in selling],
              f"{len(selling)} 筆")
    check("tab 亂填 → 當作「我買的」", order_ids(text(ca.get("/orders/my?tab=hack"))) == order_ids(text(ca.get("/orders/my"))))

    # ---------- B 下單 A 的商品 ----------
    o1 = place(cb, a_items[0]["item_id"])
    o2 = place(cb, a_items[1]["item_id"])
    o3 = place(cc, a_items[2]["item_id"])
    hs = text(ca.get("/orders/my?tab=selling"))
    check("新訂單出現在 A 的「我賣的」最上面，有接受／拒絕按鈕",
          order_ids(hs)[:3] == [o3, o2, o1] and f'action="/orders/{o1}/accept"' in hs and f'action="/orders/{o1}/reject"' in hs)
    check("「我賣的」分頁顯示進行中筆數", re.search(r"我賣的\s*<span[^>]*>\s*(\d+)", hs) is not None)
    hb = text(cb.get("/orders/my"))
    check("B 的「我買的」有這 2 筆、顯示「待賣家確認」、沒有接受按鈕",
          o1 in order_ids(hb) and o2 in order_ids(hb) and "待賣家確認" in hb and f'/orders/{o1}/accept' not in hb)
    h = text(ca.get(f"/items/{a_items[0]['item_id']}"))
    check("賣家看自己被預約的商品 → 有「到我賣的處理」連結", "到「我賣的」處理" in h)

    # ---------- 權限 ----------
    check("接受只接受 POST", ca.get(f"/orders/{o1}/accept").status_code == 405)
    check("買家自己按接受 → 403", cb.post(f"/orders/{o1}/accept").status_code == 403 and order(o1)["status"] == "pending")
    check("不相干的人按拒絕 → 403", cc.post(f"/orders/{o1}/reject").status_code == 403 and order(o1)["status"] == "pending")
    check("不存在的訂單 → 404", ca.post("/orders/999999/accept").status_code == 404)
    raw = FlaskClient(app, app.response_class, use_cookies=True)
    tok = re.search(r'name="csrf_token" value="([^"]+)"', text(raw.get("/auth/login"))).group(1)
    raw.post("/auth/login", data={"email": A, "password": "password123", "csrf_token": tok})
    check("沒帶 CSRF token → 400", raw.post(f"/orders/{o1}/accept").status_code == 400 and order(o1)["status"] == "pending")

    # ---------- 接受 ----------
    r = ca.post(f"/orders/{o1}/accept")
    st = order(o1)
    check("賣家接受 → accepted，商品仍 reserved", st["status"] == "accepted" and st["item_status"] == "reserved")
    check("接受後導回「我賣的」並顯示訊息", r.headers["Location"] == "/orders/my?tab=selling"
          and f"已接受訂單 #{o1}" in text(ca.get("/orders/my?tab=selling")))
    check("買家收到「接受」通知", any(f"#{o1}" in n and "接受" in n for n in notis_for(b["user_id"])))
    check("買家詳細頁顯示「賣家已接受」", "賣家已接受" in text(cb.get(f"/items/{a_items[0]['item_id']}")))
    check("買家「我買的」顯示「已接受・待面交」", "已接受・待面交" in text(cb.get("/orders/my")))
    ca.post(f"/orders/{o1}/reject")
    check("已接受的訂單不能再拒絕", order(o1)["status"] == "accepted"
          and "不能再接受或拒絕" in text(ca.get("/orders/my?tab=selling")))
    ca.post(f"/orders/{o1}/accept")
    check("重複接受 → 提示，不改變", order(o1)["status"] == "accepted")

    # ---------- 拒絕 → 觸發程序把商品改回 available ----------
    r = ca.post(f"/orders/{o2}/reject")
    st = order(o2)
    check("賣家拒絕 → rejected", st["status"] == "rejected")
    check("觸發程序 trg_orders_status_sync：商品自動回到 available", st["item_status"] == "available")
    check("買家收到「婉拒」通知", any(f"#{o2}" in n and "婉拒" in n for n in notis_for(b["user_id"])))
    # 用商品名稱搜尋（不加條件只會顯示第 1 頁的 20 件最新商品，這件比較舊不一定在裡面）
    from urllib.parse import quote
    h = text(cc.get("/search?q=" + quote(a_items[1]["title"])))
    check("拒絕後商品重新出現在搜尋結果", f'href="/items/{a_items[1]["item_id"]}"' in h)
    h = text(cb.get(f"/items/{a_items[1]['item_id']}"))
    check("被拒絕的買家可以再按「我要買」", f'action="/orders/place/{a_items[1]["item_id"]}"' in h)
    hs = text(ca.get("/orders/my?tab=selling"))
    check("已結束的訂單排在進行中之後", order_ids(hs).index(o2) > order_ids(hs).index(o3))
    ca.post(f"/orders/{o2}/accept")
    check("已拒絕的訂單不能再接受", order(o2)["status"] == "rejected")

    # ---------- 空狀態 ----------
    run("INSERT INTO users (email, password_hash, nickname) SELECT 'zz_new@nkust.edu.tw', password_hash, '新' FROM users WHERE email=%s", (A,))
    cn = client("zz_new@nkust.edu.tw")
    check("沒有訂單時顯示空狀態", "你還沒有買過東西" in text(cn.get("/orders/my"))
          and "還沒有人向你下單" in text(cn.get("/orders/my?tab=selling")))
finally:
    with app.app_context():
        execute("DELETE FROM orders WHERE order_id > %s", (max_order,))
        execute("DELETE FROM notification WHERE noti_id > %s", (max_noti,))
        execute("DELETE FROM users WHERE email='zz_new@nkust.edu.tw'")
        for iid in touched:
            execute("UPDATE item SET status='available' WHERE item_id=%s", (iid,))
        for t in ("orders", "notification", "users"):
            execute(f"ALTER TABLE {t} AUTO_INCREMENT = 1")
    n = one("SELECT (SELECT COUNT(*) FROM orders) o, (SELECT COUNT(*) FROM notification) nt, "
            "(SELECT status FROM orders WHERE order_id=48) o48")
    print(f"\n已還原：訂單 {n['o']} 筆、通知 {n['nt']} 則；你的訂單 #48 狀態：{n['o48']}")

print(f"\n{sum(ok for _, ok in results)}/{len(results)} 通過")
