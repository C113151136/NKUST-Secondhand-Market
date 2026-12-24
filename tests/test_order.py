import testenv  # noqa: F401  測試一律用獨立的測試資料庫（要排在載入 app、config 之前）
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from http.cookiejar import CookieJar

ROOT = sys.argv[1]
sys.path.insert(0, ROOT)
os.chdir(ROOT)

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


def run(sql, args=()):
    with app.app_context():
        return execute(sql, args)


def uid(email):
    return one("SELECT user_id, nickname FROM users WHERE email=%s", (email,))


def client(email):
    c = app.test_client()
    c.post("/auth/login", data={"email": email, "password": "password123"})
    return c


def item_status(iid):
    return one("SELECT status FROM item WHERE item_id=%s", (iid,))["status"]


def orders_of(iid):
    with app.app_context():
        return query("SELECT * FROM orders WHERE item_id=%s AND order_id > %s", (iid, max_order))


a, b, cc = uid(A), uid(B), uid(C)
max_order = one("SELECT MAX(order_id) m FROM orders")["m"]
max_noti = one("SELECT MAX(noti_id) m FROM notification")["m"]
max_item = one("SELECT MAX(item_id) m FROM item")["m"]
# A 的兩件可購買商品
with app.app_context():
    a_items = query("SELECT item_id, title, price FROM item WHERE seller_id=%s AND status='available' ORDER BY item_id LIMIT 2",
                    (a["user_id"],))
it, it2 = a_items
touched = [it["item_id"], it2["item_id"]]
url = f"/items/{it['item_id']}"
place_url = f"/orders/place/{it['item_id']}"

ca, cb, cc_ = client(A), client(B), client(C)
try:
    print("【A】Flask 測試客戶端\n")
    # ---------- 詳細頁按鈕 ----------
    h = text(cb.get(url))
    check("其他會員看到「我要買」表單（含 CSRF、確認視窗）",
          f'action="{place_url}"' in h and 'name="csrf_token"' in h and "確定要預約購買" in h)
    check("訪客看到「登入後購買」", "登入後購買" in text(app.test_client().get(url)))
    check("賣家看到「編輯商品」而不是「我要買」", "編輯商品" in text(ca.get(url)) and f'action="{place_url}"' not in text(ca.get(url)))

    # ---------- 權限與防護 ----------
    check("GET 下單 → 405", cb.get(place_url).status_code == 405)
    r = app.test_client().post(place_url)
    check("訪客下單 → 導向登入、沒有訂單", r.status_code == 302 and "/auth/login" in r.headers["Location"] and not orders_of(it["item_id"]))
    raw = FlaskClient(app, app.response_class, use_cookies=True)
    tok = re.search(r'name="csrf_token" value="([^"]+)"', text(raw.get("/auth/login"))).group(1)
    raw.post("/auth/login", data={"email": B, "password": "password123", "csrf_token": tok})
    r = raw.post(place_url)
    check("沒帶 CSRF token 下單 → 400、沒有訂單", r.status_code == 400 and not orders_of(it["item_id"]))
    check("不存在的商品 → 404", cb.post("/orders/place/999999").status_code == 404)

    # ---------- 下單成功 ----------
    r = cb.post(place_url)
    rows = orders_of(it["item_id"])
    check("B 下單 → 導回詳細頁", r.status_code == 302 and r.headers["Location"] == url)
    check("建立 1 筆 pending 訂單，成交價＝商品價格", len(rows) == 1 and rows[0]["status"] == "pending"
          and rows[0]["buyer_id"] == b["user_id"] and rows[0]["final_price"] == it["price"]
          and not rows[0]["buyer_confirmed"] and not rows[0]["seller_confirmed"])
    check("商品變成 reserved", item_status(it["item_id"]) == "reserved")
    noti = one("SELECT * FROM notification WHERE noti_id > %s AND user_id=%s", (max_noti, a["user_id"]))
    check("賣家收到通知（含買家暱稱、商品名稱、訂單編號）",
          noti is not None and noti["type"] == "order" and b["nickname"] in noti["content"]
          and it["title"] in noti["content"] and f"#{rows[0]['order_id']}" in noti["content"],
          noti["content"] if noti else "")
    h = text(cb.get(url))
    check("B 看到成功訊息與「你已預約」", "預約成功" in h and "你已預約這件商品" in h and "等待賣家確認" in h)
    h = text(cc_.get(url))
    check("C 看到「已被預約」（不能按）", "已被預約</button>" in h and f'action="{place_url}"' not in h)
    check("首頁不再出現這件商品", f'href="{url}"' not in text(cc_.get("/")))

    # ---------- 失敗情況 ----------
    r = cc_.post(place_url, follow_redirects=True)
    check("C 再下單 → 「手慢了」，沒有新訂單", "手慢了" in text(r) and len(orders_of(it["item_id"])) == 1)
    r = cb.post(place_url, follow_redirects=True)
    check("B 重複下單 → 提示「你已經預約過」（不是「手慢了」），沒有新訂單",
          "你已經預約過這件商品了" in text(r) and "手慢了" not in text(r) and len(orders_of(it["item_id"])) == 1)
    r = ca.post(f"/orders/place/{it2['item_id']}", follow_redirects=True)
    check("A 買自己的商品 → 擋下", "不能購買自己的商品" in text(r) and not orders_of(it2["item_id"]))
    run("UPDATE item SET status='removed' WHERE item_id=%s", (it2["item_id"],))
    r = cb.post(f"/orders/place/{it2['item_id']}", follow_redirects=False)
    check("已下架的商品 → 擋下", not orders_of(it2["item_id"]))
    run("UPDATE item SET status='available' WHERE item_id=%s", (it2["item_id"],))
    run("UPDATE users SET status='banned' WHERE user_id=%s", (a["user_id"],))
    r = cb.post(f"/orders/place/{it2['item_id']}", follow_redirects=True)
    run("UPDATE users SET status='active' WHERE user_id=%s", (a["user_id"],))
    check("賣家已停權 → 擋下（SELLER_BANNED）", "賣家帳號已被停權" in text(r) and not orders_of(it2["item_id"])
          and item_status(it2["item_id"]) == "available")

    run("UPDATE orders SET status='accepted' WHERE item_id=%s AND order_id > %s", (it["item_id"], max_order))
    check("賣家接受後，B 的詳細頁顯示「賣家已接受」", "賣家已接受" in text(cb.get(url)))
finally:
    with app.app_context():
        execute("DELETE FROM orders WHERE order_id > %s", (max_order,))
        execute("DELETE FROM notification WHERE noti_id > %s", (max_noti,))
        execute("UPDATE users SET status='active' WHERE user_id=%s", (a["user_id"],))
        for iid in touched:
            execute("UPDATE item SET status='available' WHERE item_id=%s", (iid,))
        for t in ("orders", "notification"):
            execute(f"ALTER TABLE {t} AUTO_INCREMENT = 1")


# =====================================================================
print("\n【B】真的啟動伺服器（Demo 模式：鎖定後停 3 秒），兩人透過 HTTP 同時下單\n")
PORT = 5055
BASE = f"http://127.0.0.1:{PORT}"
env = {**os.environ, "ORDER_LOCK_DEMO_SECONDS": "3", "PYTHONIOENCODING": "utf-8"}
server = subprocess.Popen([sys.executable, "-c", f"from app import app; app.run(port={PORT}, threaded=True)"],
                          cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class Browser:
    """用 urllib＋cookie 模擬一個瀏覽器。"""

    def __init__(self):
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))

    def get(self, path):
        return self.opener.open(BASE + path, timeout=30).read().decode("utf-8")

    def post(self, path, data):
        body = urllib.parse.urlencode(data).encode()
        return self.opener.open(BASE + path, data=body, timeout=30).read().decode("utf-8")

    def token(self, html):
        return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)

    def login(self, email):
        h = self.get("/auth/login")
        self.post("/auth/login", {"email": email, "password": "password123", "csrf_token": self.token(h)})


try:
    for _ in range(40):  # 等伺服器啟動
        try:
            urllib.request.urlopen(BASE + "/", timeout=1)
            break
        except Exception:
            time.sleep(0.25)
    target = it2["item_id"]
    browsers = {"B": Browser(), "C": Browser()}
    browsers["B"].login(B)
    browsers["C"].login(C)
    tokens = {n: br.token(br.get(f"/items/{target}")) for n, br in browsers.items()}

    out = {}

    def buy(name):
        t0 = time.time()
        html = browsers[name].post(f"/orders/place/{target}", {"csrf_token": tokens[name]})
        msg = "成功" if "預約成功" in html else ("手慢了" if "手慢了" in html else "其他")
        out[name] = (msg, time.time() - t0)

    threads = [threading.Thread(target=buy, args=(n,)) for n in ("B", "C")]
    for t in threads:
        t.start()
        time.sleep(0.3)  # C 晚 0.3 秒按下
    for t in threads:
        t.join()
    for n in ("B", "C"):
        print(f"  {n}：{out[n][0]}，等了 {out[n][1]:.1f} 秒")
    rows = orders_of(target)
    msgs = sorted(m for m, _ in out.values())
    check("真實伺服器：兩人同時下單，只有一人成功、一人「手慢了」", msgs == ["成功", "手慢了"])
    check("資料庫只有 1 筆訂單，商品 reserved", len(rows) == 1 and item_status(target) == "reserved")
    check("後到的人有排隊等待（約 2.7 秒，等先到的人放開鎖）", 2.0 < out["C"][1] < 4.5, f"{out['C'][1]:.1f} 秒")
finally:
    server.terminate()
    server.wait(timeout=10)
    with app.app_context():
        execute("DELETE FROM orders WHERE order_id > %s", (max_order,))
        execute("DELETE FROM notification WHERE noti_id > %s", (max_noti,))
        for iid in touched:
            execute("UPDATE item SET status='available' WHERE item_id=%s", (iid,))
        for t in ("orders", "notification"):
            execute(f"ALTER TABLE {t} AUTO_INCREMENT = 1")
    n = one("SELECT (SELECT COUNT(*) FROM orders) o, (SELECT COUNT(*) FROM notification) nt, "
            "(SELECT COUNT(*) FROM item WHERE status='available') av", ())
    print(f"\n已還原：訂單 {n['o']} 筆、通知 {n['nt']} 則、可購買商品 {n['av']} 件；伺服器已關閉")

print(f"\n{sum(ok for _, ok in results)}/{len(results)} 通過")
