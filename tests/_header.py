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
