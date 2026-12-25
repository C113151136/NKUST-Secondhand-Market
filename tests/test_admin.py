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


from urllib.parse import quote

it = [x["item_id"] for x in a_items]
S10 = "c113151010@nkust.edu.tw"
s10 = user(S10)
s10_items = [r["item_id"] for r in q("SELECT item_id FROM item WHERE seller_id=%s AND status='available' ORDER BY item_id LIMIT 2", (s10["user_id"],))]
adm = user(ADMIN)
cad = client(ADMIN)
c10 = client(S10)
max_report = one("SELECT COALESCE(MAX(report_id), 0) m FROM report")["m"]
orig_items = {i: one("SELECT status FROM item WHERE item_id=%s", (i,))["status"] for i in it + s10_items}
pending_before = [r["report_id"] for r in q("SELECT report_id FROM report WHERE status='pending'")]


def item_status(i):
    return one("SELECT status FROM item WHERE item_id=%s", (i,))["status"]


def reports_of(i):
    return q("SELECT report_id, reporter_id, reason, status FROM report WHERE item_id=%s AND report_id > %s ORDER BY report_id", (i, max_report))


def index_total():
    return int(re.search(r"共 (\d+) 件商品", text(app.test_client().get("/"))).group(1))


try:
    check("準備：賣家 10 有 2 件可購買商品", len(s10_items) == 2)
    # ---------- 權限 ----------
    for path in ["/admin/", "/admin/reports", "/admin/users"]:
        r = guest().get(path)
        check(f"訪客 {path} → 導向登入", r.status_code == 302 and "/auth/login" in r.headers["Location"])
        check(f"一般會員 {path} → 403", cb.get(path).status_code == 403)
        check(f"管理員 {path} → 200", cad.get(path).status_code == 200)
    check("一般會員停權別人 → 403", cb.post(f"/admin/users/{c_['user_id']}/ban").status_code == 403
          and user(C) and one("SELECT status FROM users WHERE user_id=%s", (c_["user_id"],))["status"] == "active")
    check("一般會員下架別人商品 → 403", cb.post(f"/admin/items/{it[0]}/remove").status_code == 403 and item_status(it[0]) == "available")
    check("導覽列：管理員有「管理後台」、會員沒有", 'href="/admin/"' in text(cad.get("/")) and 'href="/admin/"' not in text(cb.get("/")))

    # ---------- 統計 ----------
    h = text(cad.get("/admin/"))
    t = one("""SELECT (SELECT COUNT(*) FROM orders WHERE status='completed') done,
                      (SELECT COALESCE(SUM(final_price),0) FROM orders WHERE status='completed') amount,
                      (SELECT COUNT(*) FROM item WHERE status='available') avail""")
    check("成交總金額與資料庫一致", f"${int(t['amount']):,}" in h, f"${int(t['amount']):,}")
    check("完成訂單數一致", f"{t['done']} 筆完成訂單" in h)
    cat_rows = re.findall(r"<tr><td>([^<]+)</td><td class=\"text-end\">(\d+)</td>", h)
    check("各分類成交加總 = 完成訂單數", sum(int(n) for _, n in cat_rows[:5]) == t["done"], str(cat_rows[:5]))
    running = re.findall(r'<td class="text-end">(\d+)</td></tr>', h.split("累計成交")[1].split("</table>")[0])
    check("每月累計的最後一筆 = 完成訂單數", len(running) > 0 and int(running[-1]) == t["done"], str(running))
    check("每月累計遞增", running == sorted(running, key=int))
    hot = q("""SELECT category_id, favorite_count FROM v_item_card WHERE status='available' AND seller_status='active' AND favorite_count>0""")
    best = {}
    for r_ in hot:
        best[r_["category_id"]] = max(best.get(r_["category_id"], 0), r_["favorite_count"])
    # 每個分類的第 1 名收藏數都要等於該分類最高值
    names = {r_["category_id"]: r_["name"] for r_ in q("SELECT category_id, name FROM category")}
    ranks1 = re.findall(r"<td>([^<]+)</td>\s*<td>#1</td>\s*<td[^>]*>\s*<a[^>]*>[^<]*</a></td>\s*<td class=\"text-end\"><i class=\"bi bi-heart-fill text-danger\"></i> (\d+)</td>", h)
    got = {}
    for cat, n in ranks1:
        got.setdefault(cat, set()).add(int(n))
    check("熱門商品：每個分類的第 1 名收藏數 = 該分類最高收藏數",
          got == {names[cid]: {v} for cid, v in best.items()}, f"{got}")
    hot_rows = re.findall(r"<td>([^<]+)</td>\s*<td>#(\d)</td>", h.split("各分類熱門商品")[1].split("</table>")[0])
    per_cat = {}
    for cat, rk in hot_rows:
        per_cat.setdefault(cat, []).append(int(rk))
    check("熱門商品：每個分類最多 3 件、名次 1,2,3 不重複", all(v == list(range(1, len(v) + 1)) and len(v) <= 3 for v in per_cat.values()), str(per_cat))
    seller_rows = re.findall(r"<td>#(\d+)</td>\s*<td><a href=\"/users/\d+\">[^<]*</a></td>\s*<td class=\"text-end\">(\d+)</td>", h)
    exp = q("""SELECT u.user_id, COUNT(*) n FROM orders o JOIN item i ON i.item_id=o.item_id JOIN users u ON u.user_id=i.seller_id
               WHERE o.status='completed' GROUP BY u.user_id""")
    counts_sorted = sorted((r_["n"] for r_ in exp), reverse=True)
    exp_rank = [(1 + sum(1 for c in counts_sorted if c > n), n) for n in counts_sorted]
    exp_rank = [(rk, n) for rk, n in exp_rank if rk <= 5]
    check("賣家排行：名次符合 RANK 規則（同分同名次、跳號）", [(int(rk), int(n)) for rk, n in seller_rows] == exp_rank, f"{seller_rows[:6]}")

    # ---------- 檢舉 ----------
    check("商品頁有檢舉按鈕（非賣家）", 'data-bs-target="#reportModal"' in text(cb.get(f"/items/{it[0]}")))
    check("賣家自己的商品頁沒有檢舉", 'id="reportModal"' not in text(ca.get(f"/items/{it[0]}")))
    cb.post(f"/items/{it[0]}/report", data={"category": "亂寫"})
    check("原因不在選項中 → 拒絕", not reports_of(it[0]))
    cb.post(f"/items/{it[0]}/report", data={"category": "其他", "detail": "  "})
    check("選「其他」沒寫說明 → 拒絕", not reports_of(it[0]) and "請說明原因" in text(cb.get(f"/items/{it[0]}")))
    cb.post(f"/items/{it[0]}/report", data={"category": "疑似詐騙", "detail": "字" * 301})
    check("說明 301 字 → 拒絕", not reports_of(it[0]))
    ca.post(f"/items/{it[0]}/report", data={"category": "疑似詐騙"})
    check("不能檢舉自己的商品", not reports_of(it[0]))
    r = cb.post(f"/items/{it[0]}/report", data={"category": "疑似詐騙", "detail": "要求先匯款"})
    rp = reports_of(it[0])
    check("檢舉成功：寫入 report", len(rp) == 1 and rp[0]["reason"] == "【疑似詐騙】要求先匯款" and rp[0]["status"] == "pending")
    check("顯示感謝訊息", "已送出檢舉" in text(cb.get(f"/items/{it[0]}")))
    check("管理員收到檢舉通知", any("新檢舉" in n for n in notis_for(adm["user_id"])))
    cb.post(f"/items/{it[0]}/report", data={"category": "商品資訊不實"})
    check("同一人重複檢舉 → 拒絕", len(reports_of(it[0])) == 1 and "已經檢舉過" in text(cb.get(f"/items/{it[0]}")))
    cc.post(f"/items/{it[0]}/report", data={"category": "商品資訊不實"})
    check("不同人可以檢舉同一件", len(reports_of(it[0])) == 2)
    h = text(cad.get("/admin/reports"))
    check("檢舉列表：顯示這筆並標出共被檢舉 2 次", f"檢舉 #{rp[0]['report_id']}" in h and "共被檢舉 2 次" in h)
    check("後台導覽顯示待處理數", f">{len(pending_before) + 2}</span>" in h)

    # 不成立
    rid = rp[0]["report_id"]
    cad.post(f"/admin/reports/{rid}/resolve", data={"action": "dismiss"})
    check("標為不成立 → resolved，商品不動", reports_of(it[0])[0]["status"] == "resolved" and item_status(it[0]) == "available")
    check("檢舉人收到處理結果", any("檢舉不成立" in n for n in notis_for(b["user_id"])))
    cad.post(f"/admin/reports/{rid}/resolve", data={"action": "dismiss"})
    check("已處理的再處理 → 提示", "已經處理過" in text(cad.get("/admin/reports")))
    check("不明的動作 → 400", cad.post(f"/admin/reports/{reports_of(it[0])[1]['report_id']}/resolve", data={"action": "x"}).status_code == 400)
    check("不存在的檢舉 → 404", cad.post("/admin/reports/999999/resolve", data={"action": "dismiss"}).status_code == 404)

    # 下架商品（有進行中的訂單）
    oid = place(cb, it[0])
    cb.post(f"/items/{it[0]}/report", data={"category": "重複刊登"})
    rid2 = reports_of(it[0])[1]["report_id"]
    cad.post(f"/admin/reports/{rid2}/resolve", data={"action": "remove_item"})
    check("下架：商品 removed", item_status(it[0]) == "removed")
    check("下架：進行中的訂單被取消", one("SELECT status FROM orders WHERE order_id=%s", (oid,))["status"] == "cancelled")
    check("下架：這件商品所有待處理檢舉都結案", all(x["status"] == "resolved" for x in reports_of(it[0])) and len(reports_of(it[0])) == 3)
    check("下架：賣家與買家都收到通知", any("已被管理員下架" in n for n in notis_for(a["user_id"]))
          and any(f"#{oid}" in n and "取消" in n for n in notis_for(b["user_id"])))
    check("下架後一般會員看不到（404）、管理員看得到", cc.get(f"/items/{it[0]}").status_code == 404 and cad.get(f"/items/{it[0]}").status_code == 200)

    # 從商品頁下架
    h = text(cad.get(f"/items/{it[1]}"))
    check("管理員在商品頁看得到「下架這件商品」", "下架這件商品" in h)
    check("一般會員看不到管理員操作", "下架這件商品" not in text(cb.get(f"/items/{it[1]}")))
    cad.post(f"/admin/items/{it[1]}/remove", data={"reason": "  圖片與商品不符  "})
    check("商品頁下架成功，賣家收到含原因的通知", item_status(it[1]) == "removed"
          and any("圖片與商品不符" in n for n in notis_for(a["user_id"])))
    cad.post(f"/admin/items/{it[1]}/remove", data={})
    check("再下架一次 → 提示本來就是下架", "本來就是下架" in text(cad.get(f"/items/{it[1]}")))

    # 管理員下架的商品，賣家不能自己重新上架
    for i, how in ((it[0], "檢舉成立"), (it[1], "商品頁")):
        ca.post(f"/items/{i}/relist")
        check(f"管理員下架（{how}）→ 賣家不能重新上架", item_status(i) == "removed" and "不能重新上架" in flashed(ca))
    # 賣家被檢舉後搶先自己下架：管理員判定成立後，也不能再重新上架
    cb.post(f"/items/{it[2]}/report", data={"category": "疑似詐騙"})
    rid4 = reports_of(it[2])[0]["report_id"]
    ca.post(f"/items/{it[2]}/remove")
    n_before = len(notis_for(a["user_id"]))
    cad.post(f"/admin/reports/{rid4}/resolve", data={"action": "remove_item"})
    check("搶先下架的商品：檢舉成立後賣家收到通知", len(notis_for(a["user_id"])) == n_before + 1
          and "已被管理員下架" in notis_for(a["user_id"])[-1])
    ca.post(f"/items/{it[2]}/relist")
    check("搶先下架的商品：檢舉成立後不能重新上架", item_status(it[2]) == "removed" and "不能重新上架" in flashed(ca))
    run("UPDATE item SET status='available', removed_by_admin=FALSE WHERE item_id=%s", (it[2],))   # 後面的停權測試要用

    # ---------- 停權 ----------
    total0 = index_total()
    # 這時候賣家 10 有幾件商品出現在首頁；停權後這幾件都要消失
    s10_shown0 = one("SELECT COUNT(*) n FROM item WHERE seller_id=%s AND status='available'", (s10["user_id"],))["n"]
    oid2 = place(cb, s10_items[0])        # B 向賣家 10 下單
    oid3 = place(c10, it[2])              # 賣家 10 當買家向 A 下單
    check("準備：兩筆進行中訂單", None not in (oid2, oid3) and oid2 != oid3 and item_status(it[2]) == "reserved")
    title10 = one("SELECT title FROM item WHERE item_id=%s", (s10_items[1],))["title"]
    found_before = f'href="/items/{s10_items[1]}"' in text(app.test_client().get("/search?q=" + quote(title10)))
    cb.post(f"/items/{s10_items[1]}/report", data={"category": "違禁品或不當物品"})
    rid3 = reports_of(s10_items[1])[0]["report_id"]
    cad.post(f"/admin/reports/{rid3}/resolve", data={"action": "ban_seller"})
    check("停權賣家並下架：users.status = banned", one("SELECT status FROM users WHERE user_id=%s", (s10["user_id"],))["status"] == "banned")
    check("被檢舉的商品 removed", item_status(s10_items[1]) == "removed")
    check("賣家的其他進行中訂單（當賣家、當買家）都取消",
          one("SELECT status FROM orders WHERE order_id=%s", (oid2,))["status"] == "cancelled"
          and one("SELECT status FROM orders WHERE order_id=%s", (oid3,))["status"] == "cancelled")
    check("觸發程序：A 被預約的商品回到 available", item_status(it[2]) == "available")
    check("交易對象收到取消通知", any(f"#{oid2}" in n and "停權" in n for n in notis_for(b["user_id"]))
          and any(f"#{oid3}" in n and "停權" in n for n in notis_for(a["user_id"])))
    n10 = notis_for(s10["user_id"])
    check("被停權者不會收到訂單取消通知（只收到商品下架說明）",
          not [n for n in n10 if "停權" in n or "取消" in n] and any("已被管理員下架" in n for n in n10), str(n10))
    r = c10.get("/")
    check("被停權者已登入的工作階段被登出", "已被停權" in text(r) and "登出" not in text(c10.get("/")))
    g10 = app.test_client(); g10.post("/auth/login", data={"email": S10, "password": "password123"})
    check("被停權者無法登入", "登出" not in text(g10.get("/")))
    s10_avail = one("SELECT COUNT(*) n FROM item WHERE seller_id=%s AND status='available'", (s10["user_id"],))["n"]
    # 少掉：停權者原本顯示在首頁的每一件（含之後被下架的那 1 件；A 被預約的商品已回到可購買，不影響）
    check("首頁商品總數少了停權者的可購買商品", index_total() == total0 - s10_shown0,
          f"{total0} → {index_total()}（停權者原本 {s10_shown0} 件，現在可購買 {s10_avail} 件但都不顯示）")
    check("搜尋結果不顯示停權者商品", found_before and f'href="/items/{s10_items[0]}"' not in text(app.test_client().get(
        "/search?q=" + quote(one("SELECT title FROM item WHERE item_id=%s", (s10_items[0],))["title"]))))
    check("停權者商品頁：會員 404、管理員看得到並有提示", cb.get(f"/items/{s10_items[0]}").status_code == 404
          and "賣家帳號已被停權" in text(cad.get(f"/items/{s10_items[0]}")))
    check("停權者不能被下單（預存程序擋下）", cb.post(f"/orders/place/{s10_items[0]}").status_code in (302, 404)
          and one("SELECT COUNT(*) n FROM orders WHERE item_id=%s AND status='pending'", (s10_items[0],))["n"] == 0)
    h = text(cad.get("/admin/users?status=banned"))
    check("會員管理：篩選停權，有解除按鈕", s10["nickname"] in h and f'/admin/users/{s10["user_id"]}/unban' in h)
    cad.post(f"/admin/users/{s10['user_id']}/ban")
    check("重複停權 → 提示", "已經是停權狀態" in text(cad.get("/admin/users")))

    # 解除停權
    cad.post(f"/admin/users/{s10['user_id']}/unban", data={"next": "/admin/users?status=banned"})
    check("解除停權：status active", one("SELECT status FROM users WHERE user_id=%s", (s10["user_id"],))["status"] == "active")
    check("解除後收到通知", any("解除停權" in n for n in notis_for(s10["user_id"])))
    # 解除後，停權者目前可購買的商品全部回到首頁；被下架的那 1 件不會回來
    s10_now = one("SELECT COUNT(*) n FROM item WHERE seller_id=%s AND status='available'", (s10["user_id"],))["n"]
    check("解除後商品重新出現（被下架的那 1 件除外）",
          index_total() == total0 - s10_shown0 + s10_now and s10_now >= s10_shown0 - 1
          and item_status(s10_items[1]) == "removed",
          f"{index_total()} / {total0}（停權者原本 {s10_shown0} 件，現在 {s10_now} 件）")
    g10 = app.test_client(); g10.post("/auth/login", data={"email": S10, "password": "password123"})
    check("解除後可以登入", "登出" in text(g10.get("/")))
    cad.post(f"/admin/users/{s10['user_id']}/unban")
    check("對正常帳號解除 → 提示", "不是停權狀態" in text(cad.get("/admin/users")))

    # 其他保護
    cad.post(f"/admin/users/{adm['user_id']}/ban")
    check("不能停權自己", one("SELECT status FROM users WHERE user_id=%s", (adm["user_id"],))["status"] == "active" and "不能停權自己" in text(cad.get("/admin/users")))
    run("INSERT INTO users (email, password_hash, nickname, role) SELECT 'zz_admin2@nkust.edu.tw', password_hash, '副管理員', 'admin' FROM users WHERE user_id=%s", (adm["user_id"],))
    adm2 = user("zz_admin2@nkust.edu.tw")
    cad.post(f"/admin/users/{adm2['user_id']}/ban")
    check("不能停權其他管理員", one("SELECT status FROM users WHERE user_id=%s", (adm2["user_id"],))["status"] == "active" and "不能停權管理員" in text(cad.get("/admin/users")))
    r = cad.post(f"/admin/users/{c_['user_id']}/ban", data={"next": "https://evil.example"})
    check("next 外部網址 → 回會員列表", r.headers["Location"] == "/admin/users")
    run("UPDATE users SET status='active' WHERE user_id=%s", (c_["user_id"],))
    h = text(cad.get("/admin/users?q=" + quote("c11315100%")))
    check("會員搜尋：LIKE 的 % 被跳脫（找不到）", "找不到符合的會員" in h)
    h = text(cad.get("/admin/users?q=c113151002"))
    check("會員搜尋：用信箱找得到", "c113151002@nkust.edu.tw" in h and "c113151003@" not in h)
    check("沒帶 CSRF → 400", raw_login(ADMIN).post(f"/admin/users/{c_['user_id']}/ban").status_code == 400)
finally:
    run("UPDATE users SET status='active' WHERE user_id IN (%s, %s)", (s10["user_id"], c_["user_id"]))
    run("DELETE FROM users WHERE email='zz_admin2@nkust.edu.tw'")
    run("DELETE FROM report WHERE report_id > %s", (max_report,))
    run("DELETE FROM orders WHERE order_id > %s", (max_order,))
    run("DELETE FROM notification WHERE noti_id > %s", (max_noti,))
    for i, st_ in orig_items.items():
        run("UPDATE item SET status=%s, removed_by_admin=FALSE WHERE item_id=%s", (st_, i))
    for t in ("report", "orders", "notification", "users"):
        run(f"ALTER TABLE {t} AUTO_INCREMENT = 1")
    now_pending = [r["report_id"] for r in q("SELECT report_id FROM report WHERE status='pending'")]
    print(f"\n已還原：待處理檢舉 {len(now_pending)} 筆（測試前 {len(pending_before)} 筆）")

print(f"\n{sum(ok for _, ok in results)}/{len(results)} 通過")
