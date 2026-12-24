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


def client_with(email, password):
    c = app.test_client()
    c.post("/auth/login", data={"email": email, "password": password})
    return c


def client(email):
    return client_with(email, "password123")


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


me_a = one("SELECT nickname, password_hash FROM users WHERE user_id=%s", (a["user_id"],))

try:
    # ---------- 個人頁 ----------
    r = guest().get(f"/users/{a['user_id']}")
    h = text(r)
    ua = one("SELECT rating_avg, rating_count FROM users WHERE user_id=%s", (a["user_id"],))
    check("訪客可以看個人頁", r.status_code == 200 and a["nickname"] in h)
    check("顯示信用分數與評價數（與資料庫一致）",
          f"{ua['rating_avg']:.2f}" in h and f"{ua['rating_count']} 則評價" in h if ua["rating_count"] else "尚無評價" in h)
    on_sale = one("SELECT COUNT(*) n FROM item WHERE seller_id=%s AND status='available'", (a["user_id"],))["n"]
    cards = len(re.findall(r'class="card h-100 item-card', h))
    check("販售中商品數與資料庫一致", cards == min(on_sale, 24) and f"（{on_sale}）" in h, f"{cards}/{on_sale}")
    n_rev = one("SELECT COUNT(*) n FROM review WHERE reviewee_id=%s", (a["user_id"],))["n"]
    check("收到的評價筆數一致", h.count("list-group-item") == min(n_rev, 30), f"{n_rev}")
    dist = q("SELECT score, COUNT(*) n FROM review WHERE reviewee_id=%s GROUP BY score", (a["user_id"],))
    check("各星等長條數字正確", all(re.search(rf'{d["score"]} 星</span>.*?<span class="text-muted text-end"[^>]*>{d["n"]}</span>', h, re.S) for d in dist) and len(dist) > 0)
    check("訪客看不到「帳號設定」", "帳號設定" not in h.split("</nav>", 1)[1])
    check("本人看得到「帳號設定」", "帳號設定" in text(ca.get(f"/users/{a['user_id']}")).split("</nav>", 1)[1])
    check("不存在的會員 → 404", guest().get("/users/999999").status_code == 404)
    banned = user(BANNED)
    check("停權會員的個人頁：訪客、會員 404", guest().get(f"/users/{banned['user_id']}").status_code == 404
          and cb.get(f"/users/{banned['user_id']}").status_code == 404)
    cad = client(ADMIN)
    h = text(cad.get(f"/users/{banned['user_id']}"))
    check("停權會員的個人頁：管理員看得到並有提示", "已被停權" in h)
    item = a_items[0]["item_id"]
    check("商品頁賣家名稱連到個人頁", f'href="/users/{a["user_id"]}"' in text(cb.get(f"/items/{item}")))
    check("導覽列有「我的個人頁」「帳號設定」", f'href="/users/{a["user_id"]}"' in text(ca.get("/")) and 'href="/settings"' in text(ca.get("/")))

    # ---------- 修改暱稱 ----------
    check("帳號設定需要登入", guest().get("/settings").status_code == 302)
    ca.post("/settings", data={"form": "nickname", "nickname": "   "})
    h = text(ca.post("/settings", data={"form": "nickname", "nickname": "   "}))
    check("空白暱稱 → 錯誤", "請輸入暱稱" in h and one("SELECT nickname FROM users WHERE user_id=%s", (a["user_id"],))["nickname"] == me_a["nickname"])
    h = text(ca.post("/settings", data={"form": "nickname", "nickname": "字" * 31}))
    check("31 字暱稱 → 錯誤", "最多 30 個字" in h)
    ca.post("/settings", data={"form": "nickname", "nickname": "  <b>新名字</b>  "})
    check("修改成功（去頭尾空白）", one("SELECT nickname FROM users WHERE user_id=%s", (a["user_id"],))["nickname"] == "<b>新名字</b>")
    h = text(ca.get(f"/users/{a['user_id']}"))
    check("新暱稱顯示在導覽列與個人頁，HTML 被跳脫", "&lt;b&gt;新名字&lt;/b&gt;" in h and "<b>新名字</b>" not in h)

    # ---------- 修改密碼 ----------
    h = text(ca.post("/settings", data={"form": "password", "current_password": "wrong", "new_password": "newpass123", "new_password2": "newpass123"}))
    check("目前密碼錯誤 → 錯誤", "目前的密碼不正確" in h)
    h = text(ca.post("/settings", data={"form": "password", "current_password": "password123", "new_password": "short", "new_password2": "short"}))
    check("新密碼太短 → 錯誤", "新密碼需要 8" in h)
    h = text(ca.post("/settings", data={"form": "password", "current_password": "password123", "new_password": "newpass123", "new_password2": "newpass124"}))
    check("兩次新密碼不同 → 錯誤", "兩次輸入的新密碼不一樣" in h)
    check("以上錯誤都沒有改到密碼", one("SELECT password_hash FROM users WHERE user_id=%s", (a["user_id"],))["password_hash"] == me_a["password_hash"])
    other = client(A)     # 同一個帳號在另一台裝置也登入著
    check("改密碼失敗時不會登出", ca.get("/settings").status_code == 200 and other.get("/settings").status_code == 200)
    with ca.session_transaction() as s:
        old_session = dict(s)
        check("session 裡沒有密碼雜湊", me_a["password_hash"] not in str(old_session) and "password_stamp" in old_session)
    r = ca.post("/settings", data={"form": "password", "current_password": "password123", "new_password": "newpass123", "new_password2": "newpass123"})
    check("修改密碼成功 → 導向登入頁", r.status_code == 302 and "/auth/login" in r.location, r.location)
    h = text(ca.get(r.location))
    check("登入頁提示重新登入，並帶入信箱", "密碼已更新，請用新密碼重新登入" in h and f'value="{A}"' in h)
    check("改密碼的瀏覽器已登出", ca.get("/settings").status_code == 302)
    r = other.get("/settings")
    check("其他裝置的登入也失效", r.status_code == 302 and "/auth/login" in r.location)
    check("其他裝置看到失效原因", "登入已失效" in text(other.get("/auth/login")))
    replay = app.test_client()
    with replay.session_transaction() as s:
        s.update(old_session)
    check("拿改密碼前的 session 也不能再用", replay.get("/settings").status_code == 302)
    check("別人的登入不受影響", client(B).get("/settings").status_code == 200)
    ca = client_with(A, "newpass123")
    check("用新密碼重新登入後可以正常使用", ca.get("/settings").status_code == 200)
    g1 = app.test_client(); g1.post("/auth/login", data={"email": A, "password": "newpass123"})
    g2 = app.test_client(); g2.post("/auth/login", data={"email": A, "password": "password123"})
    check("新密碼可以登入、舊密碼不行", "登出" in text(g1.get("/")) and "登出" not in text(g2.get("/")))
    check("不明的表單 → 400", ca.post("/settings", data={"form": "hack"}).status_code == 400)
    check("沒帶 CSRF → 400", raw_login(B).post("/settings", data={"form": "nickname", "nickname": "x"}).status_code == 400)
finally:
    run("UPDATE users SET nickname=%s, password_hash=%s WHERE user_id=%s", (me_a["nickname"], me_a["password_hash"], a["user_id"]))
    print("\n已還原 A 的暱稱與密碼")

print(f"\n{sum(ok for _, ok in results)}/{len(results)} 通過")
