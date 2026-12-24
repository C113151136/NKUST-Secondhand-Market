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
a_items = q("SELECT item_id, title FROM item WHERE seller_id=%s AND status='available' ORDER BY item_id LIMIT 5",
            (a["user_id"],))
touched = [x["item_id"] for x in a_items]
ca, cb, cc = client(A), client(B), client(C)


def place(cl, item_id):
    cl.post(f"/orders/place/{item_id}")
    return one("SELECT MAX(order_id) m FROM orders")["m"]


def notis_for(uid_):
    return [r["content"] for r in q("SELECT content FROM notification WHERE noti_id > %s AND user_id=%s ORDER BY noti_id",
                                    (max_noti, uid_))]


def st(oid):
    return one("""SELECT o.status, o.buyer_confirmed bc, o.seller_confirmed sc, i.status AS item_status
                    FROM orders o JOIN item i ON i.item_id=o.item_id WHERE order_id=%s""", (oid,))


def flashed(cl, tab):
    return text(cl.get(f"/orders/my?tab={tab}"))


def block(h, oid):
    """「我的訂單」裡某一筆訂單的 HTML 區塊。"""
    start = h.index(f"訂單 #{oid} ·")
    nxt = re.search(r"訂單 #\d+ ·", h[start + 5:])
    return h[start: start + 5 + nxt.start()] if nxt else h[start:]


try:
    it = [x["item_id"] for x in a_items]
    check("準備：A 有 5 件可購買商品", len(it) == 5)

    # ---------- 取消：待確認 ----------
    o1 = place(cb, it[0])
    hb = text(cb.get("/orders/my"))
    check("買家「我買的」待確認訂單有「取消訂單」按鈕", f'action="/orders/{o1}/cancel"' in block(hb, o1))
    check("待確認訂單沒有「面交完成」按鈕", f'/orders/{o1}/confirm' not in hb)
    hs = text(ca.get("/orders/my?tab=selling"))
    check("賣家看待確認訂單：只有接受／拒絕，沒有取消", f'/orders/{o1}/cancel' not in hs and f'/orders/{o1}/reject' in hs)
    h = text(cb.get(f"/items/{it[0]}"))
    check("詳細頁「你已預約」有連到我的訂單", "到「我的訂單」查看或取消" in h)

    check("取消只接受 POST", cb.get(f"/orders/{o1}/cancel").status_code == 405)
    check("不相干的人取消 → 403", cc.post(f"/orders/{o1}/cancel").status_code == 403 and st(o1)["status"] == "pending")
    check("不存在的訂單取消 → 404", cb.post("/orders/999999/cancel").status_code == 404)
    ca.post(f"/orders/{o1}/cancel")
    check("賣家取消待確認訂單 → 不允許（請用拒絕）",
          st(o1)["status"] == "pending" and "請用「拒絕」" in flashed(ca, "selling"))

    r = cb.post(f"/orders/{o1}/cancel")
    s = st(o1)
    check("買家取消待確認訂單 → cancelled", s["status"] == "cancelled")
    check("觸發程序：商品自動回到 available", s["item_status"] == "available")
    check("取消後導回「我買的」", r.headers["Location"] == "/orders/my?tab=buying")
    check("顯示取消成功訊息", f"已取消訂單 #{o1}" in flashed(cb, "buying"))
    check("賣家收到「買家取消」通知", any(f"#{o1}" in n and "買家取消" in n for n in notis_for(a["user_id"])))
    cb.post(f"/orders/{o1}/cancel")
    check("已取消的訂單再取消 → 提示「不能取消」", "不能取消" in flashed(cb, "buying"))
    check("已取消的訂單沒有任何操作按鈕", f"/orders/{o1}/" not in block(text(cb.get("/orders/my")), o1))

    # ---------- 取消：已接受（賣家取消） ----------
    o2 = place(cb, it[1])
    ca.post(f"/orders/{o2}/accept")
    hs = text(ca.get("/orders/my?tab=selling"))
    check("已接受訂單：賣家有「取消」與「面交完成」",
          f'action="/orders/{o2}/cancel"' in block(hs, o2) and f'action="/orders/{o2}/confirm"' in block(hs, o2))
    hb = text(cb.get("/orders/my"))
    check("已接受訂單：買家有「取消」與「面交完成」",
          f'action="/orders/{o2}/cancel"' in block(hb, o2) and f'action="/orders/{o2}/confirm"' in block(hb, o2))
    check("已接受訂單顯示雙方確認進度", "面交完成確認" in block(hb, o2))
    r = ca.post(f"/orders/{o2}/cancel")
    s = st(o2)
    check("賣家取消已接受訂單 → cancelled、商品 available", s["status"] == "cancelled" and s["item_status"] == "available")
    check("賣家取消後導回「我賣的」", r.headers["Location"] == "/orders/my?tab=selling")
    check("買家收到「賣家取消」通知", any(f"#{o2}" in n and "賣家取消" in n for n in notis_for(b["user_id"])))

    # ---------- 面交完成 ----------
    o3 = place(cb, it[2])
    cb.post(f"/orders/{o3}/confirm")
    check("待確認的訂單按完成 → 不允許", st(o3)["bc"] == 0 and "不是「已接受」" in flashed(cb, "buying"))
    ca.post(f"/orders/{o3}/accept")

    check("面交完成只接受 POST", cb.get(f"/orders/{o3}/confirm").status_code == 405)
    check("不相干的人按完成 → 403", cc.post(f"/orders/{o3}/confirm").status_code == 403 and st(o3)["bc"] == 0)
    check("不存在的訂單按完成 → 404", cb.post("/orders/999999/confirm").status_code == 404)

    r = cb.post(f"/orders/{o3}/confirm")
    s = st(o3)
    check("買家按完成 → buyer_confirmed=1，訂單仍 accepted", s["bc"] == 1 and s["sc"] == 0 and s["status"] == "accepted")
    check("商品仍 reserved", s["item_status"] == "reserved")
    check("顯示「等待對方」訊息", "等待對方" in flashed(cb, "buying") and r.headers["Location"] == "/orders/my?tab=buying")
    check("賣家收到「請你也確認」通知", any(f"#{o3}" in n and "請你也" in n for n in notis_for(a["user_id"])))
    blk = block(text(cb.get("/orders/my")), o3)
    check("買家畫面：顯示「你已確認，等待賣家確認」，按鈕消失",
          "你已確認，等待賣家確認" in blk and f"/orders/{o3}/confirm" not in blk and f"/orders/{o3}/cancel" not in blk)
    check("進度：買家打勾、賣家未打勾",
          re.search(r"bi-check-circle-fill\"></i> 買家", blk) is not None and re.search(r"bi-circle\"></i> 賣家", blk) is not None)
    cb.post(f"/orders/{o3}/confirm")
    check("重複按完成 → 提示已確認過", "你已經確認過了" in flashed(cb, "buying") and st(o3)["status"] == "accepted")
    cb.post(f"/orders/{o3}/cancel")
    check("自己已確認後不能取消", st(o3)["status"] == "accepted" and "不能再取消" in flashed(cb, "buying"))

    r = ca.post(f"/orders/{o3}/confirm")
    s = st(o3)
    check("賣家也按完成 → completed", s["status"] == "completed" and s["sc"] == 1)
    check("觸發程序：商品自動變 sold", s["item_status"] == "sold")
    check("顯示「交易完成」並導回「我賣的」",
          "交易完成" in flashed(ca, "selling") and r.headers["Location"] == "/orders/my?tab=selling")
    check("買家收到「交易完成」通知", any(f"#{o3}" in n and "交易完成" in n for n in notis_for(b["user_id"])))
    ca.post(f"/orders/{o3}/cancel")
    check("已完成的訂單不能取消", st(o3)["status"] == "completed" and "不能取消" in flashed(ca, "selling"))
    ca.post(f"/orders/{o3}/confirm")
    check("已完成的訂單再按完成 → 不改變", st(o3)["status"] == "completed")
    check("已完成訂單顯示「已完成」徽章", "已完成" in block(text(cb.get("/orders/my")), o3))
    h = text(cc.get(f"/items/{it[2]}"))
    check("商品詳細頁顯示「已售出」", "已售出" in h and f"/orders/place/{it[2]}" not in h)

    # ---------- 對方已確認，另一方仍可取消（例如其實沒拿到商品） ----------
    o4 = place(cb, it[3])
    ca.post(f"/orders/{o4}/accept")
    ca.post(f"/orders/{o4}/confirm")
    cb.post(f"/orders/{o4}/cancel")
    s = st(o4)
    check("賣家已確認、買家未確認 → 買家仍可取消", s["status"] == "cancelled" and s["item_status"] == "available")

    # ---------- CSRF ----------
    o5 = place(cb, it[4])
    ca.post(f"/orders/{o5}/accept")
    raw = FlaskClient(app, app.response_class, use_cookies=True)
    tok = re.search(r'name="csrf_token" value="([^"]+)"', text(raw.get("/auth/login"))).group(1)
    raw.post("/auth/login", data={"email": B, "password": "password123", "csrf_token": tok})
    check("取消沒帶 CSRF token → 400", raw.post(f"/orders/{o5}/cancel").status_code == 400 and st(o5)["status"] == "accepted")
    check("完成沒帶 CSRF token → 400", raw.post(f"/orders/{o5}/confirm").status_code == 400 and st(o5)["bc"] == 0)
finally:
    with app.app_context():
        execute("DELETE FROM orders WHERE order_id > %s", (max_order,))
        execute("DELETE FROM notification WHERE noti_id > %s", (max_noti,))
        for iid in touched:
            execute("UPDATE item SET status='available' WHERE item_id=%s", (iid,))
        for t in ("orders", "notification"):
            execute(f"ALTER TABLE {t} AUTO_INCREMENT = 1")
    n = one("SELECT (SELECT COUNT(*) FROM orders) o, (SELECT COUNT(*) FROM notification) nt, "
            "(SELECT status FROM orders WHERE order_id=48) o48")
    print(f"\n已還原：訂單 {n['o']} 筆、通知 {n['nt']} 則；你的訂單 #48 狀態：{n['o48']}")

print(f"\n{sum(ok for _, ok in results)}/{len(results)} 通過")
