"""瀏覽器實測：下單 → 接受 → 雙方面交完成 → 雙方點星星評價。"""
import testenv  # noqa: F401  測試一律用獨立的測試資料庫（要排在載入 app、config 之前）
import os, sys
sys.path.insert(0, sys.argv[1]); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pwlib import BASE, browser, flash_text, login, new_page, server, shot
from app import app
from db import execute, query

A, B = "c113151001@nkust.edu.tw", "c113151002@nkust.edu.tw"
def one(sql, a=()):
    with app.app_context(): return query(sql, a, one=True)
def run(sql, a=()):
    with app.app_context(): return execute(sql, a)

base = one("SELECT MAX(order_id) o, (SELECT MAX(noti_id) FROM notification) n, (SELECT MAX(review_id) FROM review) r FROM orders")
uid = {e: one("SELECT user_id FROM users WHERE email=%s", (e,))["user_id"] for e in (A, B)}
item = one("SELECT item_id, title FROM item WHERE seller_id=%s AND status='available' ORDER BY item_id LIMIT 1", (uid[A],))
errors, results = [], []
def check(label, ok, d=""):
    results.append(ok); print("✅" if ok else "❌", label, d)

try:
    with server(), browser() as b:
        pa, pb = new_page(b, errors), new_page(b, errors)
        login(pa, A); login(pb, B)
        pb.goto(f"{BASE}/items/{item['item_id']}")
        pb.click("#orderForm button[type=submit]"); pb.wait_for_load_state()
        check("B 按我要買 → 預約成功", "預約成功" in flash_text(pb), flash_text(pb))
        oid = one("SELECT MAX(order_id) m FROM orders")["m"]

        pa.goto(f"{BASE}/orders/my?tab=selling")
        pa.click(f"form[action='/orders/{oid}/accept'] button"); pa.wait_for_load_state()
        check("A 接受", "已接受訂單" in flash_text(pa))
        pb.goto(f"{BASE}/orders/my")
        pb.click(f"form[action='/orders/{oid}/confirm'] button"); pb.wait_for_load_state()
        check("B 面交完成 → 等待對方", "等待對方" in flash_text(pb))
        shot(pb, "review_1_buyer_waiting")
        pa.goto(f"{BASE}/orders/my?tab=selling")
        pa.click(f"form[action='/orders/{oid}/confirm'] button"); pa.wait_for_load_state()
        check("A 面交完成 → 交易完成", "交易完成" in flash_text(pa))

        # B 不選星星直接送出 → 瀏覽器必填擋下，頁面不跳轉
        pb.goto(f"{BASE}/orders/my")
        form = pb.locator(f"form[action='/orders/{oid}/review']")
        form.locator("button[type=submit]").click()
        pb.wait_for_timeout(500)
        check("沒選星星 → 瀏覽器擋下（沒送出）", one("SELECT COUNT(*) n FROM review WHERE order_id=%s", (oid,))["n"] == 0)
        # 滑過第 3 顆星的顏色
        form.locator(f"label[for='star-{oid}-3']").hover()
        col3 = form.locator(f"label[for='star-{oid}-3']").evaluate("e => getComputedStyle(e).color")
        col4 = form.locator(f"label[for='star-{oid}-4']").evaluate("e => getComputedStyle(e).color")
        check("滑過第 3 顆星：第 3 顆亮、第 4 顆不亮", col3 == "rgb(255, 193, 7)" and col4 != col3, f"{col3} / {col4}")
        # 畫面上由左到右是 1→5
        xs = [form.locator(f"label[for='star-{oid}-{n}']").bounding_box()["x"] for n in range(1, 6)]
        check("星星由左到右是 1 → 5", xs == sorted(xs), str([round(x) for x in xs]))
        form.locator(f"label[for='star-{oid}-4']").click()
        form.locator("input[name=comment]").fill("東西很新，準時面交")
        shot(pb, "review_2_form_filled")
        form.locator("button[type=submit]").click(); pb.wait_for_load_state()
        check("B 送出 4 星 → 感謝訊息", "感謝你的評價" in flash_text(pb))
        r = one("SELECT score, comment FROM review WHERE order_id=%s AND reviewer_id=%s", (oid, uid[B]))
        check("資料庫：4 星與留言", r and r["score"] == 4 and r["comment"] == "東西很新，準時面交")
        shot(pb, "review_3_buyer_done")

        pa.goto(f"{BASE}/orders/my?tab=selling")
        f2 = pa.locator(f"form[action='/orders/{oid}/review']")
        f2.locator(f"label[for='star-{oid}-5']").click()
        f2.locator("button[type=submit]").click(); pa.wait_for_load_state()
        check("A 送出 5 星", one("SELECT score FROM review WHERE order_id=%s AND reviewer_id=%s", (oid, uid[A]))["score"] == 5)
        shot(pa, "review_4_seller_done")
        pa.goto(f"{BASE}/items/{item['item_id']}")
        shot(pa, "review_5_item_sold", full=False)
        # 我的商品 → 已售出 → 查看訂單：跳到「我賣的」那一筆並標出來
        pa.goto(f"{BASE}/my/items"); shot(pa, "review_7_my_items", full=False)
        pa.click("main .nav-link:has-text('已售出')"); pa.wait_for_load_state()
        shot(pa, "review_8_my_items_sold", full=False)
        pa.click(f"a[href$='#order-{oid}']"); pa.wait_for_load_state(); pa.wait_for_timeout(300)
        row = pa.locator(f"#order-{oid}")
        nav_bottom = pa.locator("nav.navbar").bounding_box()["height"]
        check("查看訂單 → 到「我賣的」那一筆，沒有被導覽列蓋住，而且有標出來",
              pa.locator("main .nav-link.active").inner_text().startswith("我賣的")
              and nav_bottom <= row.bounding_box()["y"] < 900
              and row.evaluate("e => e.matches(':target') && getComputedStyle(e).backgroundColor") == "rgb(232, 242, 249)", pa.url)
        shot(pa, "review_9_order_target", full=False)
        # 手機寬度
        ma = new_page(b, errors, 390, 844); login(ma, A)
        ma.goto(f"{BASE}/my/items?status=all"); shot(ma, "review_10_my_items_mobile", full=False)
        tab = ma.locator("main .nav-link.active").bounding_box()
        check("手機版目前的標籤（全部）看得到", tab["x"] >= 0 and tab["x"] + tab["width"] <= 390, tab)
        check("手機版「我的商品」不會橫向捲動", ma.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
        pm = new_page(b, errors, 390, 844); login(pm, B)
        pm.goto(f"{BASE}/orders/my")
        shot(pm, "review_6_mobile")
        check("沒有 JS 錯誤或伺服器錯誤", not errors, "; ".join(errors))
finally:
    run("DELETE FROM review WHERE review_id > %s", (base["r"],))
    run("DELETE FROM orders WHERE order_id > %s", (base["o"],))
    run("DELETE FROM notification WHERE noti_id > %s", (base["n"],))
    run("UPDATE item SET status='available' WHERE item_id=%s", (item["item_id"],))
    for u in uid.values():
        run("""UPDATE users SET rating_avg = COALESCE((SELECT ROUND(AVG(score),2) FROM review WHERE reviewee_id=%s),0),
                                rating_count = (SELECT COUNT(*) FROM review WHERE reviewee_id=%s) WHERE user_id=%s""", (u, u, u))
    for t in ("review", "orders", "notification"):
        run(f"ALTER TABLE {t} AUTO_INCREMENT = 1")
print(f"\n{sum(results)}/{len(results)} 通過")
