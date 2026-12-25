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
from testlib import use_csrf_client, uploads_snapshot, uploads_cleanup
from testimages import PNG, upload
use_csrf_client(app)

results = []
A = "c113151001@nkust.edu.tw"
B = "c113151002@nkust.edu.tw"
FIELDS = {"title": "下架測試商品", "description": "x", "price": "100",
          "item_condition": "good", "category_id": "1", "campus_id": "1"}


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


def client(email):
    c = app.test_client()
    c.post("/auth/login", data={"email": email, "password": "password123"})
    return c


def status_of(iid):
    return one("SELECT status FROM item WHERE item_id=%s", (iid,))["status"]


def item_links(h):
    return re.findall(r'href="/items/(\d+)"\s*class="fw-bold', h)


a_id = one("SELECT user_id FROM users WHERE email=%s", (A,))["user_id"]
max_item = one("SELECT MAX(item_id) m FROM item")["m"]
disk_before = uploads_snapshot(app)
ca, cb = client(A), client(B)

try:
    # ---------- 我的商品頁 ----------
    r = app.test_client().get("/my/items")
    check("訪客開「我的商品」→ 導向登入", r.status_code == 302 and "/auth/login" in r.headers["Location"])
    check("導覽列選單有「我的商品」", 'href="/my/items"' in text(ca.get("/")))

    h = text(ca.get("/my/items?status=all"))
    db_rows = q("SELECT item_id, status FROM item WHERE seller_id=%s ORDER BY created_at DESC, item_id DESC", (a_id,))
    check("列出自己全部商品（數量、順序與資料庫相同）", item_links(h) == [str(r_["item_id"]) for r_ in db_rows],
          f"{len(db_rows)} 件")
    others = {str(r_["item_id"]) for r_ in q("SELECT item_id FROM item WHERE seller_id<>%s", (a_id,))}
    check("不會出現別人的商品", not (set(item_links(h)) & others))
    counts = {r_["status"]: r_["n"] for r_ in q("SELECT status, COUNT(*) n FROM item WHERE seller_id=%s GROUP BY status", (a_id,))}
    for code, label in [("available", "可購買"), ("sold", "已售出")]:
        hh = text(ca.get(f"/my/items?status={code}"))
        expect = [str(r_["item_id"]) for r_ in db_rows if r_["status"] == code]
        check(f"「{label}」分頁只列該狀態（{len(expect)} 件）", item_links(hh) == expect
              and re.search(rf"{label} <span class=\"badge[^>]*>{counts.get(code, 0)}</span>", hh) is not None)
    default = item_links(text(ca.get("/my/items")))
    check("一打開先顯示「可購買」；status 亂填也是",
          default == [str(r_["item_id"]) for r_ in db_rows if r_["status"] == "available"]
          and item_links(text(ca.get("/my/items?status=hack"))) == default)

    # 「查看訂單」：找一位有預約中、已售出、也有被拒絕或取消紀錄的賣家
    s = one("""SELECT u.user_id, u.email FROM users u JOIN item i ON i.seller_id = u.user_id JOIN orders o ON o.item_id = i.item_id
                WHERE u.status = 'active' GROUP BY u.user_id
               HAVING SUM(i.status = 'reserved') > 0 AND SUM(i.status = 'sold') > 0
                  AND SUM(i.status = 'available' AND o.status IN ('rejected', 'cancelled')) > 0 LIMIT 1""")
    cs = client(s["email"])
    links = re.findall(r'href="/orders/my\?tab=selling#order-(\d+)"', text(cs.get("/my/items?status=all")))
    expect = [str(r_["order_id"]) for r_ in q("""SELECT o.order_id FROM orders o JOIN item i USING (item_id)
               WHERE i.seller_id = %s AND i.status IN ('reserved', 'sold') AND o.status IN ('pending', 'accepted', 'completed')""", (s["user_id"],))]
    selling = text(cs.get("/orders/my?tab=selling"))
    check("已被預約、已售出的商品有「查看訂單」，連到對的那一筆", expect and sorted(links) == sorted(expect), links)
    check("我賣的頁面真的有那幾筆可以跳過去", all(f'id="order-{n}"' in selling for n in links))
    check("可購買的商品沒有「查看訂單」（就算以前被拒絕或取消過）", "查看訂單" not in text(cs.get("/my/items")))

    # 新會員（沒有任何商品）
    run("INSERT INTO users (email, password_hash, nickname) SELECT 'zz_empty@nkust.edu.tw', password_hash, '空' FROM users WHERE email=%s", (A,))
    ce = client("zz_empty@nkust.edu.tw")
    check("沒有商品時顯示空狀態", "你還沒有刊登任何商品" in text(ce.get("/my/items")))

    # ---------- 下架 ----------
    ca.post("/items/new", data={**FIELDS, "images": [upload(PNG, "a.png")]}, content_type="multipart/form-data")
    iid = one("SELECT MAX(item_id) m FROM item")["m"]
    check("可購買的商品在「我的商品」有編輯與下架按鈕",
          f'action="/items/{iid}/remove"' in text(ca.get("/my/items")) and f'href="/items/{iid}/edit"' in text(ca.get("/my/items")))
    check("詳細頁（賣家）也有下架按鈕與確認視窗", f'action="/items/{iid}/remove"' in text(ca.get(f"/items/{iid}"))
          and "確定要下架" in text(ca.get(f"/items/{iid}")))
    check("詳細頁（別人）沒有下架按鈕", f'action="/items/{iid}/remove"' not in text(cb.get(f"/items/{iid}")))

    check("下架只接受 POST", ca.get(f"/items/{iid}/remove").status_code == 405)
    r = cb.post(f"/items/{iid}/remove")
    check("別人下架 → 403，狀態不變", r.status_code == 403 and status_of(iid) == "available")
    # 明確用 Flask 原本的客戶端（app.test_client() 已被換成會自動帶 token 的版本）
    from flask.testing import FlaskClient
    plain = FlaskClient(app, app.response_class, use_cookies=True)
    plain.post("/auth/login", data={"email": A, "password": "password123",
                                    "csrf_token": re.search(r'name="csrf_token" value="([^"]+)"', text(plain.get("/auth/login"))).group(1)})
    r = plain.post(f"/items/{iid}/remove")
    check("沒帶 CSRF token 下架 → 400，狀態不變", r.status_code == 400 and status_of(iid) == "available")
    check("不存在的商品 → 404", ca.post("/items/999999/remove").status_code == 404)

    r = ca.post(f"/items/{iid}/remove")
    check("賣家下架 → 狀態變 removed，導回我的商品", status_of(iid) == "removed" and r.headers["Location"] == "/my/items")
    h = text(ca.get("/my/items"))
    h_removed = text(ca.get("/my/items?status=removed"))
    check("顯示「商品已下架」訊息", "商品已下架" in h)
    check("「已下架」分頁看得到，且沒有編輯／下架按鈕",
          str(iid) in item_links(h_removed)
          and f'action="/items/{iid}/remove"' not in h_removed and f'href="/items/{iid}/edit"' not in h_removed)
    check("首頁看不到下架的商品", f'href="/items/{iid}"' not in text(app.test_client().get("/")))
    check("別人開詳細頁 → 404", cb.get(f"/items/{iid}").status_code == 404)
    check("賣家自己還看得到（有已下架提示）", "已下架" in text(ca.get(f"/items/{iid}")))
    check("已下架不能再編輯", ca.get(f"/items/{iid}/edit").status_code == 302)

    ca.post(f"/items/{iid}/remove")
    check("重複下架 → 提示已經下架", "已經下架了" in text(ca.get("/my/items")) and status_of(iid) == "removed")

    for st, label in [("reserved", "已被預約"), ("sold", "已售出")]:
        run("UPDATE item SET status=%s WHERE item_id=%s", (st, iid))
        ca.post(f"/items/{iid}/remove")
        check(f"{label}的商品不能下架", status_of(iid) == st and "只有「可購買」的商品可以下架" in text(ca.get("/my/items")))

    # ---------- 重新上架 ----------
    relist = f'action="/items/{iid}/relist"'
    run("UPDATE item SET status='available', created_at='2026-01-02 03:04:05' WHERE item_id=%s", (iid,))
    cb.post(f"/items/{iid}/favorite")
    check("可購買的商品沒有「重新上架」按鈕", relist not in text(ca.get("/my/items")) and relist not in text(ca.get(f"/items/{iid}")))
    ca.post(f"/items/{iid}/remove")
    check("下架後提示可以重新上架", "之後可以在「已下架」分頁重新上架" in text(ca.get("/my/items")))
    check("自己下架的：我的商品、詳細頁都有「重新上架」按鈕",
          relist in text(ca.get("/my/items?status=removed")) and relist in text(ca.get(f"/items/{iid}")))
    check("重新上架只接受 POST", ca.get(f"/items/{iid}/relist").status_code == 405)
    r = app.test_client().post(f"/items/{iid}/relist")
    check("訪客重新上架 → 導向登入，狀態不變", "/auth/login" in r.headers.get("Location", "") and status_of(iid) == "removed")
    check("別人重新上架 → 403，狀態不變", cb.post(f"/items/{iid}/relist").status_code == 403 and status_of(iid) == "removed")
    check("沒帶 CSRF token 重新上架 → 400，狀態不變",
          plain.post(f"/items/{iid}/relist").status_code == 400 and status_of(iid) == "removed")
    check("不存在的商品重新上架 → 404", ca.post("/items/999999/relist").status_code == 404)

    r = ca.post(f"/items/{iid}/relist")
    check("賣家重新上架 → available，導回我的商品", status_of(iid) == "available" and r.headers["Location"] == "/my/items")
    h = text(ca.get("/my/items"))
    check("回到「可購買」分頁，又能編輯、下架", "商品已重新上架" in h and str(iid) in item_links(h)
          and f'action="/items/{iid}/remove"' in h and f'href="/items/{iid}/edit"' in h)
    check("別人又看得到、可以買", cb.get(f"/items/{iid}").status_code == 200 and "我要買" in text(cb.get(f"/items/{iid}")))
    check("刊登時間不變（不會被頂到最前面）",
          str(one("SELECT created_at t FROM item WHERE item_id=%s", (iid,))["t"]) == "2026-01-02 03:04:05")
    check("收藏還在，回到別人的收藏清單", f'href="/items/{iid}"' in text(cb.get("/my/favorites")))
    for st in ("available", "reserved", "sold"):
        run("UPDATE item SET status=%s WHERE item_id=%s", (st, iid))
        ca.post(f"/items/{iid}/relist")
        check(f"沒有下架的商品（{st}）不能重新上架", status_of(iid) == st
              and "不需要重新上架" in text(ca.get("/my/items")))

    run("UPDATE item SET status='removed', removed_by_admin=TRUE WHERE item_id=%s", (iid,))
    h_removed, h_detail = text(ca.get("/my/items?status=removed")), text(ca.get(f"/items/{iid}"))
    check("管理員下架的：沒有「重新上架」按鈕，並標明原因", relist not in h_removed and relist not in h_detail
          and "管理員下架" in h_removed and "已被管理員下架" in h_detail)
    ca.post(f"/items/{iid}/relist")
    check("管理員下架的：直接送出也擋下", status_of(iid) == "removed"
          and "不能重新上架" in text(ca.get("/my/items")))
    run("UPDATE item SET removed_by_admin=FALSE WHERE item_id=%s", (iid,))

    # ---------- 詳細頁狀態標籤（搬到共用後仍正常）----------
    for st, label in [("available", "可購買"), ("reserved", "已被預約"), ("sold", "已售出"), ("removed", "已下架")]:
        run("UPDATE item SET status=%s WHERE item_id=%s", (st, iid))
        check(f"詳細頁狀態標籤：{label}", re.search(rf'<span class="badge text-bg-\w+ mb-2">{label}</span>',
                                                   text(ca.get(f"/items/{iid}"))) is not None)
finally:
    with app.app_context():
        execute("DELETE FROM item WHERE item_id > %s", (max_item,))
        execute("DELETE FROM users WHERE email='zz_empty@nkust.edu.tw'")
        for t in ("item", "item_image", "users"):
            execute(f"ALTER TABLE {t} AUTO_INCREMENT = 1")
    uploads_cleanup(app, disk_before)
    print(f"\n已還原：商品 {one('SELECT COUNT(*) n FROM item')['n']} 件、使用者 {one('SELECT COUNT(*) n FROM users')['n']} 人")

print(f"\n{sum(ok for _, ok in results)}/{len(results)} 通過")
