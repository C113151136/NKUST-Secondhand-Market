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


max_review = one("SELECT COALESCE(MAX(review_id), 0) m FROM review")["m"]


def rating(u):
    return one("SELECT rating_avg, rating_count FROM users WHERE user_id=%s", (u["user_id"],))


def expected_rating(u):
    return one("SELECT ROUND(AVG(score), 2) avg_, COUNT(*) n FROM review WHERE reviewee_id=%s", (u["user_id"],))


def completed(buyer_cl, item_id):
    oid = place(buyer_cl, item_id)
    ca.post(f"/orders/{oid}/accept")
    buyer_cl.post(f"/orders/{oid}/confirm")
    ca.post(f"/orders/{oid}/confirm")
    return oid


def flashed(cl, tab):
    return text(cl.get(f"/orders/my?tab={tab}"))


def block(h, oid):
    start = h.index(f"訂單 #{oid} ·")
    nxt = re.search(r"訂單 #\d+ ·", h[start + 5:])
    return h[start: start + 5 + nxt.start()] if nxt else h[start:]


def reviews_of(oid):
    return q("SELECT reviewer_id, reviewee_id, score, comment FROM review WHERE order_id=%s ORDER BY review_id", (oid,))


try:
    it = [x["item_id"] for x in a_items]
    check("準備：A 有 5 件可購買商品", len(it) == 5)
    o1 = completed(cb, it[0])
    check("準備：訂單已完成", one("SELECT status FROM orders WHERE order_id=%s", (o1,))["status"] == "completed")

    # ---------- 畫面 ----------
    blk = block(text(cb.get("/orders/my")), o1)
    check("已完成未評價：顯示「待評價」", "待評價" in blk)
    check("有評價表單與 5 顆星選項", f'action="/orders/{o1}/review"' in blk and len(re.findall(r'name="score" value="[1-5]"', blk)) == 5)
    check("未評價的已完成訂單不會變淡", "order-inactive" not in text(cb.get("/orders/my")).split(f"訂單 #{o1} ·")[0].rsplit("list-group-item", 1)[1])

    # ---------- 權限與條件 ----------
    check("評價只接受 POST", cb.get(f"/orders/{o1}/review").status_code == 405)
    check("不相干的人評價 → 403", cc.post(f"/orders/{o1}/review", data={"score": "5"}).status_code == 403 and not reviews_of(o1))
    check("不存在的訂單 → 404", cb.post("/orders/999999/review", data={"score": "5"}).status_code == 404)
    o2 = place(cb, it[1])
    cb.post(f"/orders/{o2}/review", data={"score": "5"})
    check("未完成的訂單不能評價", not reviews_of(o2) and "完成後才能評價" in flashed(cb, "buying"))
    for bad in ["", "0", "6", "3.5", "abc", "-1", "５"]:
        cb.post(f"/orders/{o1}/review", data={"score": bad})
    check("星等不是 1–5（空白、0、6、小數、文字、全形）→ 全部拒絕",
          not reviews_of(o1) and "請選擇 1 到 5 顆星" in flashed(cb, "buying"))
    cb.post(f"/orders/{o1}/review", data={"score": "4", "comment": "字" * 501})
    check("留言 501 字 → 拒絕", not reviews_of(o1) and "最多 500 字" in flashed(cb, "buying"))

    # ---------- 買家評賣家 ----------
    before_a = rating(a)
    r = cb.post(f"/orders/{o1}/review", data={"score": "4", "comment": "  東西很新，人很準時  "})
    rv = reviews_of(o1)
    check("買家評價成功：寫入 1 筆，評價對象是賣家",
          len(rv) == 1 and rv[0]["reviewer_id"] == b["user_id"] and rv[0]["reviewee_id"] == a["user_id"] and rv[0]["score"] == 4)
    check("留言前後空白已去掉", rv and rv[0]["comment"] == "東西很新，人很準時")
    check("導回「我買的」並顯示感謝", r.headers["Location"] == "/orders/my?tab=buying" and "感謝你的評價" in flashed(cb, "buying"))
    after_a, exp_a = rating(a), expected_rating(a)
    check("觸發程序：賣家 rating_count +1", after_a["rating_count"] == before_a["rating_count"] + 1,
          f"{before_a['rating_count']} → {after_a['rating_count']}")
    check("觸發程序：賣家 rating_avg = 所有評價平均", after_a["rating_avg"] == exp_a["avg_"] and after_a["rating_count"] == exp_a["n"],
          f"{after_a['rating_avg']} / {exp_a['avg_']}")
    check("賣家收到評價通知", any(f"#{o1}" in n and "4 星" in n for n in notis_for(a["user_id"])))
    h = text(cc.get(f"/items/{it[4]}"))  # A 的另一件可購買商品
    check("商品詳細頁的賣家分數同步更新", f"{after_a['rating_avg']:.2f}（{after_a['rating_count']} 則評價）" in h)

    cb.post(f"/orders/{o1}/review", data={"score": "1", "comment": "改評"})
    check("重複評價 → 拒絕，分數不變", len(reviews_of(o1)) == 1 and reviews_of(o1)[0]["score"] == 4
          and rating(a) == after_a and "已經評價過" in flashed(cb, "buying"))
    blk = block(text(cb.get("/orders/my")), o1)
    check("評價後：顯示「你給賣家」4 顆實心星與留言，表單消失",
          "你給賣家" in blk and blk.count("bi-star-fill") == 4 and "東西很新" in blk and f'/orders/{o1}/review' not in blk)
    check("評價後：顯示「賣家還沒評價你」、沒有待評價", "賣家還沒評價你" in blk and "待評價" not in blk)

    # ---------- 賣家評買家（留言空白 → NULL） ----------
    before_b = rating(b)
    blk = block(text(ca.get("/orders/my?tab=selling")), o1)
    check("賣家那邊也有評價表單", f'action="/orders/{o1}/review"' in blk)
    r = ca.post(f"/orders/{o1}/review", data={"score": "2", "comment": "   "})
    rv = reviews_of(o1)
    check("賣家評價成功，對象是買家、留言存 NULL",
          len(rv) == 2 and rv[1]["reviewee_id"] == b["user_id"] and rv[1]["score"] == 2 and rv[1]["comment"] is None)
    check("賣家評價後導回「我賣的」", r.headers["Location"] == "/orders/my?tab=selling")
    after_b, exp_b = rating(b), expected_rating(b)
    check("觸發程序：買家分數更新", after_b["rating_count"] == before_b["rating_count"] + 1
          and after_b["rating_avg"] == exp_b["avg_"])
    blk = block(text(cb.get("/orders/my")), o1)
    check("買家看到「賣家給你」2 顆星", "賣家給你" in blk and blk.split("賣家給你")[1].count("bi-star-fill") == 2)
    check("雙方都評完 → 訂單變淡", "order-inactive" in text(cb.get("/orders/my")).split(f"訂單 #{o1} ·")[0].rsplit("list-group-item", 1)[1])

    # ---------- XSS ----------
    o3 = completed(cb, it[2])
    cb.post(f"/orders/{o3}/review", data={"score": "5", "comment": "<script>alert(1)</script>"})
    h = text(ca.get("/orders/my?tab=selling"))
    check("留言裡的 HTML 會被跳脫", "&lt;script&gt;alert(1)&lt;/script&gt;" in h and "<script>alert(1)" not in h)

    # ---------- 兩人同時評同一個賣家 ----------
    o4 = completed(cc, it[3])
    o5 = completed(cb, it[4])
    import threading
    codes = []

    def go(cl, oid, sc):
        codes.append(cl.post(f"/orders/{oid}/review", data={"score": sc}).status_code)

    ths = [threading.Thread(target=go, args=(cc, o4, "1")), threading.Thread(target=go, args=(cb, o5, "5"))]
    [t.start() for t in ths]
    [t.join() for t in ths]
    fin, exp = rating(a), expected_rating(a)
    check("兩人同時評價：都成功（沒有錯誤頁）", codes == [302, 302], str(codes))
    check("兩人同時評價：分數與實際評價一致", fin["rating_count"] == exp["n"] and fin["rating_avg"] == exp["avg_"]
          and fin["rating_count"] == after_a["rating_count"] + 3, f"{fin}")

    # ---------- CSRF ----------
    raw = FlaskClient(app, app.response_class, use_cookies=True)
    tok = re.search(r'name="csrf_token" value="([^"]+)"', text(raw.get("/auth/login"))).group(1)
    raw.post("/auth/login", data={"email": A, "password": "password123", "csrf_token": tok})
    n0 = len(reviews_of(o5))
    check("沒帶 CSRF token → 400", raw.post(f"/orders/{o5}/review", data={"score": "3"}).status_code == 400
          and len(reviews_of(o5)) == n0)
finally:
    with app.app_context():
        execute("DELETE FROM review WHERE review_id > %s", (max_review,))
        execute("DELETE FROM orders WHERE order_id > %s", (max_order,))
        execute("DELETE FROM notification WHERE noti_id > %s", (max_noti,))
        for iid in touched:
            execute("UPDATE item SET status='available' WHERE item_id=%s", (iid,))
        # 觸發程序只在新增時重算，刪除測試評價後要手動把分數算回來
        for u in (a, b, c_):
            execute("""UPDATE users SET
                         rating_avg   = COALESCE((SELECT ROUND(AVG(score), 2) FROM review WHERE reviewee_id = %s), 0),
                         rating_count = (SELECT COUNT(*) FROM review WHERE reviewee_id = %s)
                       WHERE user_id = %s""", (u["user_id"], u["user_id"], u["user_id"]))
        for t in ("review", "orders", "notification"):
            execute(f"ALTER TABLE {t} AUTO_INCREMENT = 1")
    n = one("SELECT (SELECT COUNT(*) FROM orders) o, (SELECT COUNT(*) FROM review) rv, "
            "(SELECT status FROM orders WHERE order_id=48) o48")
    print(f"\n已還原：訂單 {n['o']} 筆、評價 {n['rv']} 則；你的訂單 #48 狀態：{n['o48']}")

print(f"\n{sum(ok for _, ok in results)}/{len(results)} 通過")
