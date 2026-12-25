"""瀏覽器實測：Demo 完整流程（訪客瀏覽 → 收藏 → 私訊即時收發 → 下單 → 接受 → 記錄約定 →
雙方完成 → 互評 → 個人頁 → 檢舉 → 管理員下架 → 停權／解除 → 手機版畫面）。"""
import testenv  # noqa: F401  測試一律用獨立的測試資料庫（要排在載入 app、config 之前）
import os
import re
import sys
from datetime import datetime, timedelta

sys.path.insert(0, sys.argv[1]); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pwlib import BASE, browser, flash_text, login, new_page, server, shot
from app import app
from db import execute, query

A, B, C10, ADMIN = ("c113151001@nkust.edu.tw", "c113151002@nkust.edu.tw",
                    "c113151010@nkust.edu.tw", "admin@nkust.edu.tw")


def one(sql, a=()):
    with app.app_context():
        return query(sql, a, one=True)


def many(sql, a=()):
    with app.app_context():
        return query(sql, a)


def run(sql, a=()):
    with app.app_context():
        return execute(sql, a)


base = one("""SELECT (SELECT MAX(order_id) FROM orders) o, (SELECT MAX(noti_id) FROM notification) n,
                     (SELECT MAX(review_id) FROM review) r, (SELECT COALESCE(MAX(conv_id),0) FROM conversation) c,
                     (SELECT COALESCE(MAX(msg_id),0) FROM message) m, (SELECT COALESCE(MAX(report_id),0) FROM report) rp""")
unread_noti = [r["noti_id"] for r in many("SELECT noti_id FROM notification WHERE is_read = FALSE")]
unread_msg = [r["msg_id"] for r in many("SELECT msg_id FROM message WHERE is_read = FALSE")]
uid = {e: one("SELECT user_id, nickname FROM users WHERE email=%s", (e,)) for e in (A, B, C10, ADMIN)}
a_items = many("SELECT item_id, title, status FROM item WHERE seller_id=%s AND status='available' ORDER BY item_id LIMIT 2",
               (uid[A]["user_id"],))
c10_item = one("SELECT item_id, title, status FROM item WHERE seller_id=%s AND status='available' ORDER BY item_id LIMIT 1",
               (uid[C10]["user_id"],))
item, item2 = a_items[0], a_items[1]
favs_before = {r["item_id"] for r in many("SELECT item_id FROM favorite WHERE user_id=%s", (uid[B]["user_id"],))}

errors, results = [], []


def check(label, ok, d=""):
    results.append(bool(ok))
    print("✅" if ok else "❌", label, d)


try:
    with server(), browser() as b:
        # ---------- 訪客 ----------
        pg = new_page(b, errors)
        pg.goto(BASE + "/")
        check("訪客首頁", "最新上架" in pg.content())
        shot(pg, "full_01_home", full=False)
        pg.fill("nav input[name=q]", "微積分")
        pg.press("nav input[name=q]", "Enter"); pg.wait_for_load_state()
        check("訪客搜尋「微積分」有結果", pg.locator(".item-card").count() > 0, f"{pg.locator('.item-card').count()} 件")
        shot(pg, "full_02_search", full=False)

        pa, pb, pad = new_page(b, errors), new_page(b, errors), new_page(b, errors)
        login(pa, A); login(pb, B); login(pad, ADMIN)

        # ---------- 收藏 ----------
        pb.goto(f"{BASE}/items/{item['item_id']}")
        if "已收藏" in pb.inner_text("#itemActions"):
            pb.click("#itemActions button:has-text('已收藏')"); pb.wait_for_load_state()
        pb.click("#itemActions button:has-text('收藏')"); pb.wait_for_load_state()
        check("收藏：按鈕變「已收藏」", "已收藏" in pb.inner_text("#itemActions"))
        shot(pb, "full_03_detail_favorited", full=False)

        # ---------- 私訊：即時收發 ----------
        pb.click("#itemActions button:has-text('私訊賣家')"); pb.wait_for_load_state()
        check("進入對話頁", "/messages/" in pb.url)
        pb.fill("#sendForm textarea", "你好！請問還在嗎？")
        pb.press("#sendForm textarea", "Enter")
        pb.wait_for_selector(".msg-mine:has-text('請問還在嗎')", timeout=5000)
        check("Enter 送出、訊息出現在右邊（不用重新整理）", pb.locator(".msg-mine").count() >= 1)
        pa.goto(BASE + "/")
        check("賣家導覽列有未讀訊息數字", pa.locator("#navMsgBadge").is_visible())
        pa.click("a[aria-label='訊息']"); pa.wait_for_load_state()
        pa.click(f"text={item['title']}"); pa.wait_for_load_state()
        pa.fill("#sendForm textarea", "還在喔～\n週三下午可以面交")
        pa.click("#sendForm button[type=submit]")
        # 買家不重新整理，等輪詢（每 3 秒）收到
        pb.wait_for_selector(".msg-theirs:has-text('週三下午可以面交')", timeout=8000)
        check("買家不用重新整理就收到賣家的訊息（輪詢）", True)
        check("換行有保留", "還在喔～\n週三下午可以面交" in pb.locator(".msg-theirs .msg-content").last.inner_text())
        shot(pb, "full_04_chat_buyer")

        # ---------- 下單、接受、記錄約定 ----------
        pb.goto(f"{BASE}/items/{item['item_id']}")
        pb.click("#orderButton"); pb.wait_for_load_state()
        check("下單成功", "預約成功" in flash_text(pb))
        oid = one("SELECT MAX(order_id) m FROM orders")["m"]
        pa.goto(f"{BASE}/orders/my?tab=selling")
        pa.click(f"form[action='/orders/{oid}/accept'] button"); pa.wait_for_load_state()
        pb.goto(f"{BASE}/orders/my")
        pb.click(f"form[action='/messages/order/{oid}'] button"); pb.wait_for_load_state()
        pb.click("button:has-text('記錄面交約定')")
        pb.wait_for_selector("#meetForm.show")
        when = (datetime.now() + timedelta(days=3)).replace(hour=14, minute=30, second=0, microsecond=0)
        pb.fill("#meet_time", when.strftime("%Y-%m-%dT%H:%M"))
        pb.fill("#meet_place", "建工校區 圖書館門口")
        shot(pb, "full_05_meet_form", full=False)
        pb.click("#meetForm button[type=submit]"); pb.wait_for_load_state()
        o = one("SELECT meet_time, meet_place FROM orders WHERE order_id=%s", (oid,))
        check("記錄約定寫入訂單", o["meet_time"] == when and o["meet_place"] == "建工校區 圖書館門口", str(o))
        check("對話中出現 📌 紀錄", pb.locator(".msg-mine:has-text('已記錄面交約定')").count() == 1)

        # ---------- 雙方完成、互評 ----------
        pb.goto(f"{BASE}/orders/my")
        check("我的訂單顯示面交時間地點", "建工校區 圖書館門口" in pb.content())
        pb.click(f"form[action='/orders/{oid}/confirm'] button"); pb.wait_for_load_state()
        pa.goto(f"{BASE}/orders/my?tab=selling")
        pa.click(f"form[action='/orders/{oid}/confirm'] button"); pa.wait_for_load_state()
        check("交易完成", one("SELECT status FROM orders WHERE order_id=%s", (oid,))["status"] == "completed")
        for p_, tab, n in ((pb, "buying", 5), (pa, "selling", 4)):
            p_.goto(f"{BASE}/orders/my?tab={tab}")
            f = p_.locator(f"form[action='/orders/{oid}/review']")
            f.locator(f"label[for='star-{oid}-{n}']").click()
            f.locator("input[name=comment]").fill("很順利的交易")
            f.locator("button[type=submit]").click(); p_.wait_for_load_state()
        check("雙方評價寫入", one("SELECT COUNT(*) n FROM review WHERE order_id=%s", (oid,))["n"] == 2)

        # ---------- 個人頁、通知 ----------
        pb.goto(f"{BASE}/items/{item['item_id']}")
        pb.click(f"a[href='/users/{uid[A]['user_id']}']"); pb.wait_for_load_state()
        check("從商品頁點賣家名稱 → 個人頁", "收到的評價" in pb.content() and "很順利的交易" in pb.content())
        shot(pb, "full_06_profile")
        pb.click("a[aria-label='通知']"); pb.wait_for_load_state()
        check("通知頁有賣家接受、交易完成、評價等通知", "接受" in pb.content() and "評價" in pb.content())
        shot(pb, "full_07_notifications", full=False)

        # ---------- 檢舉 → 管理員下架 ----------
        pb.goto(f"{BASE}/items/{item2['item_id']}")
        pb.click("button:has-text('檢舉')")
        pb.wait_for_selector("#reportModal.show")
        pb.check("#reportModal input[value='商品資訊不實']")
        pb.fill("#reportDetail", "照片跟實品不一樣")
        shot(pb, "full_08_report_modal", full=False)
        pb.click("#reportModal button[type=submit]"); pb.wait_for_load_state()
        check("檢舉送出", "已送出檢舉" in flash_text(pb))
        pad.goto(BASE + "/admin/")
        check("管理員儀表板", "各分類成交筆數" in pad.content() and pad.locator(".hbar-row").count() >= 10)
        shot(pad, "full_09_admin_dashboard")
        pad.goto(BASE + "/admin/reports")
        rid = one("SELECT MAX(report_id) m FROM report")["m"]
        shot(pad, "full_10_admin_reports", full=False)
        pad.click(f"#report-{rid} button:has-text('下架商品')"); pad.wait_for_load_state()
        check("管理員下架被檢舉商品", one("SELECT status FROM item WHERE item_id=%s", (item2["item_id"],))["status"] == "removed")

        # ---------- 停權／解除 ----------
        p10 = new_page(b, errors); login(p10, C10)
        check("賣家 10 已登入", p10.locator("form[action='/auth/logout']").count() == 1)
        pad.goto(BASE + "/admin/users?q=c113151010")
        pad.click("button:has-text('停權')"); pad.wait_for_load_state()
        check("管理員停權成功", one("SELECT status FROM users WHERE user_id=%s", (uid[C10]["user_id"],))["status"] == "banned")
        p10.goto(BASE + "/")
        check("被停權者重新整理就被登出", "已被停權" in flash_text(p10) and p10.locator("form[action='/auth/logout']").count() == 0, flash_text(p10))
        r = pb.goto(f"{BASE}/items/{c10_item['item_id']}")
        check("停權者商品對一般會員 404", r.status == 404)
        pad.goto(BASE + "/admin/users?q=c113151010")
        pad.click("button:has-text('解除停權')"); pad.wait_for_load_state()
        r = pb.goto(f"{BASE}/items/{c10_item['item_id']}")
        check("解除後商品恢復顯示", r.status == 200)

        # ---------- 手機版 ----------
        pm = new_page(b, errors, 390, 844); login(pm, B)
        pm.goto(BASE + "/"); shot(pm, "full_11_mobile_home", full=False)
        pm.click(".navbar-toggler"); pm.wait_for_timeout(400)
        shot(pm, "full_12_mobile_menu", full=False)
        conv = one("SELECT conv_id FROM conversation WHERE item_id=%s AND buyer_id=%s", (item["item_id"], uid[B]["user_id"]))
        pm.goto(f"{BASE}/messages/{conv['conv_id']}"); shot(pm, "full_13_mobile_chat", full=False)
        pm.goto(f"{BASE}/items/{item['item_id']}"); shot(pm, "full_14_mobile_detail")
        check("沒有 JS 錯誤或伺服器錯誤", not errors, "; ".join(errors[:5]))
finally:
    run("DELETE FROM review WHERE review_id > %s", (base["r"],))
    run("DELETE FROM message WHERE msg_id > %s", (base["m"],))
    run("DELETE FROM conversation WHERE conv_id > %s", (base["c"],))
    run("DELETE FROM report WHERE report_id > %s", (base["rp"],))
    run("DELETE FROM orders WHERE order_id > %s", (base["o"],))
    run("DELETE FROM notification WHERE noti_id > %s", (base["n"],))
    for it_ in (item, item2, c10_item):
        run("UPDATE item SET status=%s WHERE item_id=%s", (it_["status"], it_["item_id"]))
    run("UPDATE users SET status='active' WHERE user_id=%s", (uid[C10]["user_id"],))
    favs_now = {r["item_id"] for r in many("SELECT item_id FROM favorite WHERE user_id=%s", (uid[B]["user_id"],))}
    for i in favs_now - favs_before:
        run("DELETE FROM favorite WHERE user_id=%s AND item_id=%s", (uid[B]["user_id"], i))
    for u in (A, B):
        u_ = uid[u]["user_id"]
        run("""UPDATE users SET rating_avg = COALESCE((SELECT ROUND(AVG(score),2) FROM review WHERE reviewee_id=%s),0),
                                rating_count = (SELECT COUNT(*) FROM review WHERE reviewee_id=%s) WHERE user_id=%s""", (u_, u_, u_))
    run("UPDATE notification SET is_read = TRUE")
    if unread_noti:
        run(f"UPDATE notification SET is_read = FALSE WHERE noti_id IN ({','.join(['%s'] * len(unread_noti))})", unread_noti)
    run("UPDATE message SET is_read = TRUE")
    if unread_msg:
        run(f"UPDATE message SET is_read = FALSE WHERE msg_id IN ({','.join(['%s'] * len(unread_msg))})", unread_msg)
    for t in ("review", "message", "conversation", "report", "orders", "notification"):
        run(f"ALTER TABLE {t} AUTO_INCREMENT = 1")
    print("\n已還原所有測試資料")
print(f"\n{sum(results)}/{len(results)} 通過")
