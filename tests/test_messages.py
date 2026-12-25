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


import json
from datetime import datetime, timedelta

it = [x["item_id"] for x in a_items]
max_conv = one("SELECT COALESCE(MAX(conv_id), 0) m FROM conversation")["m"]
max_msg = one("SELECT COALESCE(MAX(msg_id), 0) m FROM message")["m"]
unread_before = [r["noti_id"] for r in q("SELECT noti_id FROM notification WHERE is_read = FALSE")]
read_before_msgs = [r["msg_id"] for r in q("SELECT msg_id FROM message WHERE is_read = FALSE")]
banned = user(BANNED)


def conv_of(item_id, buyer):
    r = one("SELECT conv_id FROM conversation WHERE item_id=%s AND buyer_id=%s", (item_id, buyer["user_id"]))
    return r and r["conv_id"]


def msgs(cid):
    return q("SELECT sender_id, content, is_read FROM message WHERE conv_id=%s ORDER BY msg_id", (cid,))


def fetch_send(cl, cid, content):
    return cl.post(f"/messages/{cid}", data={"content": content}, headers={"X-Requested-With": "fetch"})


try:
    # 確保 B 對這件商品還沒有對話
    check("準備：B 與 A 的商品還沒有對話", conv_of(it[0], b) is None)
    r = guest().get("/messages")
    check("訊息頁需要登入", r.status_code == 302 and "/auth/login" in r.headers["Location"])
    check("商品頁有「私訊賣家」", f'action="/messages/start/{it[0]}"' in text(cb.get(f"/items/{it[0]}")))

    r = cb.post(f"/messages/start/{it[0]}")
    cid = conv_of(it[0], b)
    check("私訊賣家 → 建立對話並進入", cid is not None and r.headers["Location"] == f"/messages/{cid}")
    cb.post(f"/messages/start/{it[0]}")
    check("再按一次 → 同一個對話（不重複建立）", one("SELECT COUNT(*) n FROM conversation WHERE item_id=%s AND buyer_id=%s", (it[0], b["user_id"]))["n"] == 1)
    ca.post(f"/messages/start/{it[0]}")
    check("不能私訊自己", conv_of(it[0], a) is None and "不能私訊自己" in text(ca.get(f"/items/{it[0]}")))
    check("不存在的商品 → 404", cb.post("/messages/start/999999").status_code == 404)
    b_item = one("SELECT item_id FROM item WHERE seller_id=%s AND status='available' LIMIT 1", (banned["user_id"],))
    if b_item:
        check("停權賣家的商品 → 404", cb.post(f"/messages/start/{b_item['item_id']}").status_code == 404)

    check("空對話：買家的列表有、賣家的列表沒有",
          f'href="/messages/{cid}"' in text(cb.get("/messages")) and f'href="/messages/{cid}"' not in text(ca.get("/messages")))

    # ---------- 傳訊息 ----------
    cb.post(f"/messages/{cid}", data={"content": "   "})
    check("空白訊息 → 拒絕", not msgs(cid) and "不能是空白" in text(cb.get(f"/messages/{cid}")))
    cb.post(f"/messages/{cid}", data={"content": "字" * 1001})
    check("1001 字 → 拒絕", not msgs(cid))
    r = cb.post(f"/messages/{cid}", data={"content": "  你好，請問還在嗎？\n可以算便宜一點嗎  "})
    m = msgs(cid)
    check("傳送成功（去頭尾空白、保留換行）", len(m) == 1 and m[0]["content"] == "你好，請問還在嗎？\n可以算便宜一點嗎"
          and m[0]["sender_id"] == b["user_id"])
    check("傳送後回到對話底部", r.headers["Location"] == f"/messages/{cid}#bottom")
    r = fetch_send(cb, cid, "<script>alert(1)</script>")
    check("用 fetch 傳送 → 回傳 JSON ok", r.status_code == 200 and r.get_json() == {"ok": True})
    r = fetch_send(cb, cid, "")
    check("用 fetch 傳空白 → 400 與錯誤訊息", r.status_code == 400 and "空白" in r.get_json()["error"])
    cb.post(f"/messages/{cid}", data={"content": "字" * 1000})
    check("剛好 1000 字 → 可以", len(msgs(cid)) == 3)

    # ---------- 未讀 ----------
    h = text(ca.get("/"))
    unread_a = one("""SELECT COUNT(*) n FROM message m JOIN conversation c ON c.conv_id=m.conv_id JOIN item i ON i.item_id=c.item_id
                      WHERE (c.buyer_id=%s OR i.seller_id=%s) AND m.sender_id<>%s AND m.is_read=FALSE""",
                   (a["user_id"],) * 3)["n"]
    counts = ca.get("/unread").get_json()
    check("/unread 的數字和導覽列一致", counts["msg"] == unread_a and f'id="navNotiBadge">{counts["noti"]}<' in h, counts)
    check("/unread 不算正打開著的對話（3 則未讀）", ca.get(f"/unread?open={cid}").get_json()["msg"] == unread_a - 3)
    visitor = app.test_client()
    check("沒登入問 /unread → 401，而且不會留下「請先登入」的訊息",
          visitor.get("/unread").status_code == 401 and "請先登入" not in text(visitor.get("/")))
    check("賣家導覽列顯示未讀訊息數", re.search(rf'id="navMsgBadge">{min(unread_a, 99) if unread_a < 100 else "99\\+"}<', h) is not None, str(unread_a))
    h = text(ca.get("/messages"))
    blk = h.split(f'href="/messages/{cid}"')[1].split("</a>")[0]
    check("賣家列表：顯示這個對話、未讀 3、最後一則內容", ">3<" in blk and "字字字" in blk)
    h = text(ca.get(f"/messages/{cid}"))
    check("賣家打開對話 → 看到訊息（HTML 已跳脫）", "&lt;script&gt;alert(1)&lt;/script&gt;" in h and "<script>alert(1)" not in h)
    check("打開後標為已讀", all(x["is_read"] for x in msgs(cid)))
    check("打開後該對話不再顯示未讀", ">3<" not in text(ca.get("/messages")).split(f'href="/messages/{cid}"')[1].split("</a>")[0])
    check("自己傳的訊息在右邊、對方的在左邊",
          h.count("msg-theirs") == 3 and "msg-mine" not in h.split('id="msgList"')[1].split('id="bottom"')[0])

    # ---------- 輪詢 ----------
    last = one("SELECT MAX(msg_id) m FROM message WHERE conv_id=%s", (cid,))["m"]
    d = ca.get(f"/messages/{cid}/poll?after={last}").get_json()
    check("輪詢：沒有新訊息 → html 空、last_id 不變", d["html"].strip() == "" and d["last_id"] == last)
    fetch_send(ca, cid, "還在喔！")
    d = cb.get(f"/messages/{cid}/poll?after={last}").get_json()
    check("輪詢：拿到對方的新訊息", "還在喔！" in d["html"] and d["last_id"] > last and "msg-theirs" in d["html"])
    check("輪詢拿到後標為已讀", msgs(cid)[-1]["is_read"])
    d = cb.get(f"/messages/{cid}/poll?after=0").get_json()
    check("輪詢的 HTML 也有跳脫", "&lt;script&gt;" in d["html"] and "<script>" not in d["html"])

    # ---------- 權限 ----------
    check("第三人看對話 → 403", cc.get(f"/messages/{cid}").status_code == 403)
    check("第三人傳訊息 → 403", cc.post(f"/messages/{cid}", data={"content": "hi"}).status_code == 403)
    check("第三人輪詢 → 403", cc.get(f"/messages/{cid}/poll").status_code == 403)
    check("不存在的對話 → 404", cb.get("/messages/999999").status_code == 404)
    check("沒帶 CSRF → 400", raw_login(B).post(f"/messages/{cid}", data={"content": "x"}).status_code == 400)

    # ---------- 記錄面交約定 ----------
    future = (datetime.now() + timedelta(days=2)).replace(second=0, microsecond=0)
    fs = future.strftime("%Y-%m-%dT%H:%M")
    cb.post(f"/messages/{cid}/meet", data={"meet_time": fs, "meet_place": "建工校區 圖書館"})
    check("沒有訂單時不能記錄約定", "賣家接受訂單後" in text(cb.get(f"/messages/{cid}")))
    check("沒有已接受訂單時沒有「記錄面交約定」按鈕", "記錄面交約定" not in text(cb.get(f"/messages/{cid}")))
    oid = place(cb, it[0])
    cb.post(f"/messages/{cid}/meet", data={"meet_time": fs, "meet_place": "建工校區 圖書館"})
    check("待確認的訂單也不能記錄", one("SELECT meet_time FROM orders WHERE order_id=%s", (oid,))["meet_time"] is None)
    h = text(cb.get(f"/messages/{cid}"))
    check("對話頁顯示訂單狀態與「到我的訂單」", f"訂單 #{oid}" in h and "待賣家確認" in h)
    ca.post(f"/orders/{oid}/accept")
    check("賣家接受後出現「記錄面交約定」", "記錄面交約定" in text(cb.get(f"/messages/{cid}")))
    hs = text(ca.get("/orders/my?tab=selling"))
    check("我的訂單有「傳訊息給買家」", f'action="/messages/order/{oid}"' in hs)
    r = ca.post(f"/messages/order/{oid}")
    check("賣家從訂單開對話 → 同一個對話", r.headers["Location"] == f"/messages/{cid}")
    check("第三人從訂單開對話 → 403", cc.post(f"/messages/order/{oid}").status_code == 403)

    for label, data, msg in [
        ("時間格式錯誤", {"meet_time": "明天", "meet_place": "圖書館"}, "請選擇面交時間"),
        ("過去的時間", {"meet_time": (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M"), "meet_place": "圖書館"}, "不能早於現在"),
        ("超過 60 天", {"meet_time": (datetime.now() + timedelta(days=61)).strftime("%Y-%m-%dT%H:%M"), "meet_place": "圖書館"}, "60 天內"),
        ("沒有地點", {"meet_time": fs, "meet_place": "  "}, "請輸入面交地點"),
        ("地點 101 字", {"meet_time": fs, "meet_place": "字" * 101}, "最多 100 字"),
    ]:
        cb.post(f"/messages/{cid}/meet", data=data)
        check(f"記錄約定：{label} → 拒絕", msg in text(cb.get(f"/messages/{cid}"))
              and one("SELECT meet_time FROM orders WHERE order_id=%s", (oid,))["meet_time"] is None)
    n_before = len(msgs(cid))
    cb.post(f"/messages/{cid}/meet", data={"meet_time": fs, "meet_place": "  建工校區 圖書館  "})
    o = one("SELECT meet_time, meet_place FROM orders WHERE order_id=%s", (oid,))
    check("記錄成功：寫入 orders.meet_time、meet_place", o["meet_time"] == future and o["meet_place"] == "建工校區 圖書館")
    check("對話中多一則 📌 紀錄", len(msgs(cid)) == n_before + 1 and msgs(cid)[-1]["content"].startswith("📌 已記錄面交約定"))
    check("對方收到約定通知", any("面交約定" in n and "建工校區 圖書館" in n for n in notis_for(a["user_id"])))
    check("我的訂單顯示面交時間地點", f"面交：{future.strftime('%m/%d %H:%M')} 建工校區 圖書館" in text(ca.get("/orders/my?tab=selling")))
    h = text(cb.get(f"/messages/{cid}"))
    check("再次打開：按鈕變「修改面交約定」並帶入原值", "修改面交約定" in h and f'value="{fs}"' in h)

    # ---------- 對方被停權 ----------
    run("INSERT INTO conversation (item_id, buyer_id) VALUES (%s, %s)", (it[1], banned["user_id"]))
    bcid = conv_of(it[1], banned)
    run("INSERT INTO message (conv_id, sender_id, content) VALUES (%s, %s, '我是停權前傳的')", (bcid,  banned["user_id"]))
    h = text(ca.get(f"/messages/{bcid}"))
    check("對方停權：看得到舊訊息、沒有輸入框", "我是停權前傳的" in h and 'id="sendForm"' not in h and "已被停權" in h)
    ca.post(f"/messages/{bcid}", data={"content": "hi"})
    check("對方停權：傳送被拒", len(msgs(bcid)) == 1)

    # ---------- 通知 ----------
    check("通知頁需要登入", guest().get("/notifications").status_code == 302)
    unread = one("SELECT COUNT(*) n FROM notification WHERE user_id=%s AND is_read=FALSE", (a["user_id"],))["n"]
    h = text(ca.get("/"))
    check("導覽列顯示未讀通知數", unread > 0 and f'id="navNotiBadge">{min(unread, 99)}<' in h, str(unread))
    h = text(ca.get("/notifications"))
    check("通知頁：未讀的標「新」", h.count("新</span>") == min(unread, 30), f"{h.count('新</span>')}/{unread}")
    newest = one("SELECT content FROM notification WHERE user_id=%s ORDER BY created_at DESC, noti_id DESC LIMIT 1", (a["user_id"],))["content"]
    first_item = re.search(r'<div>(.*?)</div>\s*<div class="small text-muted">', h, re.S).group(1)
    check("第一則就是最新的通知", first_item.strip() == newest.replace("<", "&lt;").replace(">", "&gt;"), first_item[:40])
    page1_ids = [r["noti_id"] for r in q("SELECT noti_id FROM notification WHERE user_id=%s ORDER BY created_at DESC, noti_id DESC LIMIT 30", (a["user_id"],))]
    marks = ",".join(["%s"] * len(page1_ids))
    check("看過的那一頁標為已讀", one(f"SELECT COUNT(*) n FROM notification WHERE noti_id IN ({marks}) AND is_read=FALSE", page1_ids)["n"] == 0)
    total_a = one("SELECT COUNT(*) n FROM notification WHERE user_id=%s", (a["user_id"],))["n"]
    pages = max((total_a + 29) // 30, 1)
    check("超過頁數 → 404", ca.get(f"/notifications?page={pages + 1}").status_code == 404)
    run("UPDATE notification SET is_read=FALSE WHERE user_id=%s", (a["user_id"],))
    ca.post("/notifications/read-all")
    check("全部標為已讀", one("SELECT COUNT(*) n FROM notification WHERE user_id=%s AND is_read=FALSE", (a["user_id"],))["n"] == 0)
    check("訂單通知連到我的訂單", 'href="/orders/my"' in text(ca.get("/notifications")))
    check("別人的通知看不到", "建工校區 圖書館" not in text(cc.get("/notifications")))

    # ---------- 通知內容過長自動截斷 ----------
    from routes.orders import notify
    with app.test_request_context():
        notify(c_["user_id"], "長" * 300)
    row = one("SELECT content FROM notification WHERE user_id=%s ORDER BY noti_id DESC LIMIT 1", (c_["user_id"],))
    check("通知超過 255 字 → 截斷不報錯", len(row["content"]) == 255 and row["content"].endswith("…"))
finally:
    run("DELETE FROM message WHERE conv_id > %s OR msg_id > %s", (max_conv, max_msg))
    run("DELETE FROM conversation WHERE conv_id > %s", (max_conv,))
    run("DELETE FROM orders WHERE order_id > %s", (max_order,))
    run("DELETE FROM notification WHERE noti_id > %s", (max_noti,))
    for iid in touched:
        run("UPDATE item SET status='available' WHERE item_id=%s", (iid,))
    # 還原「看過就標已讀」改到的種子資料
    run("UPDATE notification SET is_read = TRUE")
    if unread_before:
        run(f"UPDATE notification SET is_read = FALSE WHERE noti_id IN ({','.join(['%s'] * len(unread_before))})", unread_before)
    run("UPDATE message SET is_read = TRUE")
    if read_before_msgs:
        run(f"UPDATE message SET is_read = FALSE WHERE msg_id IN ({','.join(['%s'] * len(read_before_msgs))})", read_before_msgs)
    for t in ("message", "conversation", "orders", "notification"):
        run(f"ALTER TABLE {t} AUTO_INCREMENT = 1")
    print("\n已還原對話、訊息、訂單、通知與已讀狀態")

print(f"\n{sum(ok for _, ok in results)}/{len(results)} 通過")
