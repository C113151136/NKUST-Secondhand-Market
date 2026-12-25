"""瀏覽器實測：導覽列的訊息、通知數字每 5 秒自動更新，不用重新整理。

用法：.venv\\Scripts\\python tests\\pw_unread.py <專案根目錄>
"""
import testenv  # noqa: F401  測試一律用獨立的測試資料庫（要排在載入 app、config 之前）
import os
import sys

sys.path.insert(0, sys.argv[1]); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pwlib import BASE, browser, login, new_page, server, shot
from app import app
from db import execute, query

errors, results = [], []


def one(sql, a=()):
    with app.app_context():
        return query(sql, a, one=True)


def run(sql, a=()):
    with app.app_context():
        return execute(sql, a)


def check(label, ok, d=""):
    results.append(bool(ok))
    print("✅" if ok else "❌", label, d)


conv = one("""SELECT c.conv_id, c.buyer_id, s.user_id AS seller_id, s.email
                FROM conversation c JOIN item i USING (item_id)
                JOIN users s ON s.user_id = i.seller_id AND s.status = 'active'
                JOIN users b ON b.user_id = c.buyer_id  AND b.status = 'active'
               ORDER BY c.conv_id LIMIT 1""")
seller = conv["seller_id"]
max_msg = one("SELECT COALESCE(MAX(msg_id), 0) m FROM message")["m"]
max_noti = one("SELECT COALESCE(MAX(noti_id), 0) m FROM notification")["m"]
with app.app_context():
    old_msgs = [r["msg_id"] for r in query("SELECT msg_id FROM message WHERE is_read = FALSE")]
    old_notis = [r["noti_id"] for r in query("SELECT noti_id FROM notification WHERE is_read = FALSE")]


def send(content):
    run("INSERT INTO message (conv_id, sender_id, content) VALUES (%s, %s, %s)", (conv["conv_id"], conv["buyer_id"], content))


def wait_badge(pg, id_, value, timeout=9000):
    """等到徽章變成 value（None＝隱藏）；等不到回傳 False。"""
    try:
        pg.wait_for_function("""([id, v]) => { const b = document.getElementById(id), hidden = b.classList.contains('d-none');
                                return v === null ? hidden : !hidden && b.textContent === v; }""", arg=[id_, value], timeout=timeout)
        return True
    except Exception:
        return False


try:
    run("UPDATE message SET is_read = TRUE"); run("UPDATE notification SET is_read = TRUE")
    with server(), browser() as b:
        pg = new_page(b, errors)
        login(pg, conv["email"])
        pg.goto(BASE + "/"); pg.evaluate("window.notReloaded = true")
        check("一開始沒有未讀，兩個數字都不顯示",
              not pg.locator("#navMsgBadge").is_visible() and not pg.locator("#navNotiBadge").is_visible())
        run("INSERT INTO notification (user_id, type, content) VALUES (%s, 'order', '測試通知')", (seller,)); send("測試一"); send("測試二")
        check("有新通知與新訊息 → 停在原頁，數字自己出現", wait_badge(pg, "navNotiBadge", "1") and wait_badge(pg, "navMsgBadge", "2"))
        check("過程中頁面沒有重新載入", pg.evaluate("window.notReloaded === true"))
        print(shot(pg, "unread_badge", full=False))
        run("UPDATE notification SET is_read = TRUE")
        check("在別的地方看過之後，數字自己消失", wait_badge(pg, "navNotiBadge", None))

        # 聊天室打開著時，這個對話的新訊息會直接出現，訊息數字不該跳出來
        pg.goto(BASE + f"/messages/{conv['conv_id']}")
        pg.evaluate("""() => { window.flashed = false; const b = document.getElementById('navMsgBadge');
                       new MutationObserver(() => { if (!b.classList.contains('d-none')) window.flashed = true; }).observe(b, {attributes: true}); }""")
        for i in range(3):
            send(f"聊天中的新訊息 {i}"); pg.wait_for_timeout(2200)
        pg.get_by_text("聊天中的新訊息 2").wait_for(timeout=5000)
        check("聊天室打開著時，新訊息直接顯示，數字不會閃", pg.evaluate("window.flashed") is False)

        # 在另一個分頁登出 → 這一頁停止詢問
        pg.goto(BASE + "/")
        statuses = []
        pg.on("response", lambda r: statuses.append(r.status) if "/unread" in r.url else None)
        pg.context.clear_cookies()
        pg.wait_for_timeout(11500)
        check("登出後問到一次 401 就停止", statuses == [401], statuses)
        guest = new_page(b, errors); guest.goto(BASE + "/")
        check("訪客的頁面沒有詢問未讀數字的程式", "/unread" not in guest.content())
finally:
    run("DELETE FROM message WHERE msg_id > %s", (max_msg,)); run("DELETE FROM notification WHERE noti_id > %s", (max_noti,))
    for table, key, ids in (("message", "msg_id", old_msgs), ("notification", "noti_id", old_notis)):
        if ids:
            run(f"UPDATE {table} SET is_read = FALSE WHERE {key} IN ({','.join(['%s'] * len(ids))})", ids)
        run(f"ALTER TABLE {table} AUTO_INCREMENT = 1")

check("沒有 JS 錯誤或伺服器錯誤", not errors, str(errors[:3]))
print(f"\n{sum(results)}/{len(results)} 通過")
