import testenv  # noqa: F401  測試一律用獨立的測試資料庫（要排在載入 app、config 之前）
import sys
import threading
import time

sys.path.insert(0, sys.argv[1])
import pymysql
from config import Config as C


def connect():
    return pymysql.connect(host=C.DB_HOST, port=C.DB_PORT, user=C.DB_USER, password=C.DB_PASSWORD,
                           database=C.DB_NAME, charset="utf8mb4", autocommit=True)


def call(proc, *args):
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(f"CALL {proc}({', '.join(['%s'] * len(args))})", args)
            return cur.fetchone()
    finally:
        conn.close()


db = connect()
cur = db.cursor()


def one(sql, args=()):
    cur.execute(sql, args)
    return cur.fetchone()


# 準備：兩件可購買的商品、兩個不同的買家、一個停權帳號
cur.execute("""SELECT item_id, seller_id, title FROM item WHERE status='available'
               ORDER BY item_id LIMIT 2""")
(item1, seller1, title1), (item2, seller2, _) = cur.fetchall()
cur.execute("""SELECT user_id FROM users WHERE status='active' AND role='member'
               AND user_id NOT IN (%s, %s) ORDER BY user_id LIMIT 3""", (seller1, seller2))
buyer_a, buyer_b, outsider = [r[0] for r in cur.fetchall()]
banned = one("SELECT user_id FROM users WHERE status='banned' LIMIT 1")[0]
max_order_before = one("SELECT MAX(order_id) FROM orders")[0]
print(f"測試商品 #{item1}「{title1}」（賣家 {seller1}），買家 A={buyer_a}、B={buyer_b}\n")

results = []
try:
    # ---------- 測試 1：兩人同時下單 ----------
    print("【測試 1】兩人同時下單同一件商品（鎖住後停 3 秒）")
    out = {}

    def place(name, buyer):
        t0 = time.time()
        r = call("sp_place_order", item1, buyer, 3)
        out[name] = (r, time.time() - t0)

    threads = [threading.Thread(target=place, args=("A", buyer_a)),
               threading.Thread(target=place, args=("B", buyer_b))]
    for t in threads:
        t.start()
        time.sleep(0.2)  # B 晚 0.2 秒按下
    for t in threads:
        t.join()
    for name in ("A", "B"):
        (order_id, result), sec = out[name]
        print(f"  買家 {name}：結果 {result}，訂單編號 {order_id}，花了 {sec:.1f} 秒")
    oks = [n for n in out if out[n][0][1] == "OK"]
    pending = one("SELECT COUNT(*) FROM orders WHERE item_id=%s AND status='pending'", (item1,))[0]
    status1 = one("SELECT status FROM item WHERE item_id=%s", (item1,))[0]
    print(f"  成功人數 {len(oks)}；這件商品的待確認訂單 {pending} 筆；商品狀態 {status1}")
    results.append(("同時下單只有一人成功", len(oks) == 1 and pending == 1 and status1 == "reserved"))
    order1 = out[oks[0]][0][0]
    winner = buyer_a if oks[0] == "A" else buyer_b

    # ---------- 測試 2：下單的錯誤情況 ----------
    print("\n【測試 2】下單錯誤情況")
    cases = [("買自己的商品", (item2, seller2, 0), "OWN_ITEM"),
             ("商品不存在", (999999, buyer_a, 0), "NOT_FOUND"),
             ("停權帳號下單", (item2, banned, 0), "USER_BANNED")]
    for label, args, expect in cases:
        r = call("sp_place_order", *args)[1]
        print(f"  {label}：{r}（預期 {expect}）")
        results.append((label, r == expect))

    # ---------- 測試 3：確認完成 ----------
    print("\n【測試 3】面交確認流程")
    r = call("sp_confirm_order", order1, winner)[0]
    print(f"  訂單還是 pending 就按完成：{r}（預期 BAD_STATUS）")
    results.append(("pending 不能確認", r == "BAD_STATUS"))

    cur.execute("UPDATE orders SET status='accepted' WHERE order_id=%s", (order1,))  # 模擬賣家接受
    steps = [("路人按完成", outsider, "NOT_PARTY"),
             ("買家按完成", winner, "CONFIRMED"),
             ("買家又按一次", winner, "ALREADY"),
             ("賣家按完成", seller1, "COMPLETED")]
    for label, user, expect in steps:
        r = call("sp_confirm_order", order1, user)[0]
        print(f"  {label}：{r}（預期 {expect}）")
        results.append((label, r == expect))
    o_status, b_ok, s_ok = one("SELECT status, buyer_confirmed, seller_confirmed FROM orders WHERE order_id=%s", (order1,))
    i_status = one("SELECT status FROM item WHERE item_id=%s", (item1,))[0]
    print(f"  → 訂單 {o_status}（買家確認={b_ok}、賣家確認={s_ok}），商品 {i_status}（觸發程序）")
    results.append(("完成後商品自動變 sold", o_status == "completed" and i_status == "sold"))

    # ---------- 測試 4：取消後商品回到 available ----------
    print("\n【測試 4】取消訂單")
    order2, r = call("sp_place_order", item2, buyer_a, 0)
    before = one("SELECT status FROM item WHERE item_id=%s", (item2,))[0]
    cur.execute("UPDATE orders SET status='cancelled' WHERE order_id=%s", (order2,))
    after = one("SELECT status FROM item WHERE item_id=%s", (item2,))[0]
    print(f"  下單後商品 {before} → 取消後商品 {after}（觸發程序）")
    results.append(("取消後商品回到 available", before == "reserved" and after == "available"))

finally:
    # ---------- 還原 ----------
    cur.execute("DELETE FROM orders WHERE order_id > %s", (max_order_before,))
    cur.execute("UPDATE item SET status='available' WHERE item_id IN (%s, %s)", (item1, item2))
    cur.execute("ALTER TABLE orders AUTO_INCREMENT = 1")
    left = one("SELECT COUNT(*) FROM orders")[0]
    print(f"\n已還原：刪除測試訂單（目前訂單 {left} 筆），兩件商品改回 available")
    db.close()

print("\n===== 總結 =====")
for label, ok in results:
    print(("✅" if ok else "❌"), label)
print(f"{sum(ok for _, ok in results)}/{len(results)} 通過")
