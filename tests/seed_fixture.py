"""自動測試用的假資料：30 位假會員＋1 位管理員、150 件商品，以及訂單、評價、收藏、訊息、檢舉、通知。

只會寫進測試資料庫（見 testenv.py、setup_test_db.py），不會動到正式資料庫。
正式資料庫的示範資料（三個帳號）由 sql/seed.py 產生。

測試帳號（密碼都是 password123）：
    管理員   admin@nkust.edu.tw
    一般會員 c1131510{01..30}@nkust.edu.tw（最後一個是停權帳號）
"""
import testenv  # noqa: F401  一定要在載入 config 之前（改用測試資料庫）

import os
import random
import sys
from datetime import datetime, timedelta

import pymysql
from faker import Faker
from werkzeug.security import generate_password_hash

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "sql"))
from config import Config  # noqa: E402
from seed import (BAD_COMMENTS, CAMPUSES, CATALOG, CONDITION_TEXT, CONDITIONS, GOOD_COMMENTS,  # noqa: E402
                  MEET_PLACES, attach_seed_image, insert_seed_books)

fake = Faker("zh_TW")

PASSWORD = "password123"
MEMBER_COUNT = 30
ITEM_COUNT = 150


# 測試需要的固定條件：這些帳號至少要有幾件「上架中」的商品
TEST_NEEDS = {
    "c113151001@nkust.edu.tw": 8,    # 測試裡的賣家 A：下單、取消、評價、訊息等流程都用他的商品
    "c113151002@nkust.edu.tw": 3,
    "c113151003@nkust.edu.tw": 3,
    "c113151010@nkust.edu.tw": 3,    # 管理後台、停權相關測試用的賣家
}
EXTRA_ITEMS = [("3C 電子", "羅技無線滑鼠", 300), ("宿舍用品", "LED 檯燈", 250), ("其他", "瑜珈墊", 200),
               ("服飾", "帆布後背包", 400), ("宿舍用品", "延長線 6 孔", 150), ("3C 電子", "隨身碟 64G", 120),
               ("其他", "籃球", 300), ("宿舍用品", "收納箱三入", 200)]


def ensure_available(cur, email, minimum, category_ids, campus_ids):
    """某個帳號上架中的商品不到 minimum 件就補到夠，回傳補了幾件。"""
    cur.execute("SELECT user_id FROM users WHERE email = %s", (email,))
    user_id = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM item WHERE seller_id = %s AND status = 'available'", (user_id,))
    missing = max(minimum - cur.fetchone()[0], 0)
    for i in range(missing):
        category, name, price = EXTRA_ITEMS[i % len(EXTRA_ITEMS)]
        campus = CAMPUSES[i % len(CAMPUSES)]
        cur.execute(
            """INSERT INTO item (seller_id, category_id, campus_id, title, description, price, item_condition, created_at)
               VALUES (%s, %s, %s, %s, %s, %s, 'good', %s)""",
            (user_id, category_ids[category], campus_ids[campus], name,
             f"{name}，{CONDITION_TEXT['good']}。\n可在{campus}校區面交，時間可以再討論。\n小議可。", price,
             (datetime.now() - timedelta(days=61 + i)).replace(microsecond=0)),
        )
        attach_seed_image(cur, cur.lastrowid, name)
    return missing


def random_time(days_back_min, days_back_max):
    delta = timedelta(days=random.uniform(days_back_min, days_back_max))
    return (datetime.now() - delta).replace(microsecond=0)


def main():
    if Config.DB_NAME != testenv.TEST_DB_NAME:
        sys.exit("seed_fixture.py 只能用在測試資料庫")
    # 固定亂數種子：每次產生的假資料都一樣，測試才有固定的對象可以檢查
    random.seed(2026)
    Faker.seed(2026)

    conn = pymysql.connect(
        host=Config.DB_HOST, port=Config.DB_PORT, user=Config.DB_USER,
        password=Config.DB_PASSWORD, database=Config.DB_NAME, charset="utf8mb4",
    )
    cur = conn.cursor()
    password_hash = generate_password_hash(PASSWORD)  # 全部帳號共用同一個雜湊，加快速度

    # ---------- 參照資料 ----------
    cur.execute("SELECT name, campus_id FROM campus")
    campus_ids = dict(cur.fetchall())
    cur.execute("SELECT name, category_id FROM category")
    category_ids = dict(cur.fetchall())

    # ---------- 使用者 ----------
    cur.execute(
        "INSERT INTO users (email, password_hash, nickname, role, created_at) VALUES (%s, %s, %s, 'admin', %s)",
        ("admin@nkust.edu.tw", password_hash, "管理員", random_time(90, 100)),
    )
    member_ids = []
    for n in range(1, MEMBER_COUNT + 1):
        email = f"c1131510{n:02d}@nkust.edu.tw"
        nickname = fake.last_name() + fake.first_name()[-1] + random.choice(["", "同學", "學長", "學姊", ""])
        cur.execute(
            "INSERT INTO users (email, password_hash, nickname, created_at) VALUES (%s, %s, %s, %s)",
            (email, password_hash, nickname, random_time(60, 90)),
        )
        member_ids.append(cur.lastrowid)
    # 一個被停權的帳號，給管理後台展示
    cur.execute("UPDATE users SET status = 'banned' WHERE user_id = %s", (member_ids[-1],))
    active_members = member_ids[:-1]

    # ---------- 書籍資料（爬蟲抓回來的，見 seed_books.json）----------
    book_ids = insert_seed_books(cur)   # 書名 → book_id

    # ---------- 商品 ----------
    items = []  # (item_id, seller_id, price, campus_name, created_at)
    for _ in range(ITEM_COUNT):
        category = random.choice(list(CATALOG))
        name, low, high = random.choice(CATALOG[category])
        condition = random.choice(CONDITIONS)
        campus = random.choice(CAMPUSES)
        price = round(random.randint(low, high), -1)
        seller = random.choice(active_members)
        created = random_time(1, 60)
        description = (
            f"{name}，{CONDITION_TEXT[condition]}。\n"
            f"可在{campus}校區面交，時間可以再討論。\n"
            f"{random.choice(['不議價，謝謝', '小議可', '誠可議', '急售，便宜賣'])}。"
        )
        cur.execute(
            """INSERT INTO item (seller_id, category_id, campus_id, book_id, title, description,
                                 price, item_condition, created_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            # book_ids.get：書籍類的商品連到那本書，其他分類是 None
            (seller, category_ids[category], campus_ids[campus], book_ids.get(name), name, description,
             price, condition, created),
        )
        items.append((cur.lastrowid, seller, price, campus, created))
        attach_seed_image(cur, cur.lastrowid, name)

    random.shuffle(items)
    pools = {
        "completed": items[0:25],
        "accepted": items[25:31],
        "pending": items[31:37],
        "rejected": items[37:42],
        "cancelled": items[42:47],
        "removed": items[47:52],
    }

    # ---------- 訂單 ----------
    # 直接寫入最終狀態；商品狀態手動對齊（觸發程序只在 UPDATE 訂單時作用）
    item_status = {"completed": "sold", "accepted": "reserved", "pending": "reserved",
                   "rejected": "available", "cancelled": "available"}
    order_rows = []  # (order_id, status, item_id, buyer, seller, campus, order_time)
    for status, pool in pools.items():
        if status == "removed":
            continue
        for item_id, seller, price, campus, created in pool:
            buyer = random.choice([m for m in active_members if m != seller])
            order_time = created + timedelta(hours=random.uniform(2, 72))
            order_time = min(order_time, datetime.now() - timedelta(hours=1)).replace(microsecond=0)
            meet_time = meet_place = None
            if status in ("accepted", "completed"):
                meet_time = (order_time + timedelta(days=random.randint(1, 3))).replace(
                    hour=random.choice([10, 12, 13, 17, 18]), minute=0, second=0)
                meet_place = random.choice(MEET_PLACES[campus])
            done = status == "completed"
            if done:  # 已完成的面交時間一定在過去
                meet_time = min(meet_time, datetime.now().replace(minute=0, second=0, microsecond=0)
                                - timedelta(hours=2))
            final_price = price - random.choice([0, 0, 0, 10, 20, 50]) if done else price
            cur.execute(
                """INSERT INTO orders (item_id, buyer_id, final_price, status, meet_time, meet_place,
                                       buyer_confirmed, seller_confirmed, created_at)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (item_id, buyer, max(final_price, 0), status, meet_time, meet_place,
                 done, done, order_time),
            )
            order_rows.append((cur.lastrowid, status, item_id, buyer, seller, campus, order_time))
            cur.execute("UPDATE item SET status = %s WHERE item_id = %s", (item_status[status], item_id))

    for item_id, *_ in pools["removed"]:
        cur.execute("UPDATE item SET status = 'removed' WHERE item_id = %s", (item_id,))

    # ---------- 評價（INSERT 會觸發 trg_review_after_insert 更新信用分數）----------
    review_count = 0
    for order_id, status, item_id, buyer, seller, campus, _ in order_rows:
        if status != "completed":
            continue
        for reviewer, reviewee in ((buyer, seller), (seller, buyer)):
            if random.random() < 0.85:  # 少數人沒評價
                score = random.choices([5, 4, 3, 2, 1], weights=[50, 30, 12, 5, 3])[0]
                comment = random.choice(GOOD_COMMENTS if score >= 4 else BAD_COMMENTS)
                cur.execute(
                    "INSERT INTO review (order_id, reviewer_id, reviewee_id, score, comment) VALUES (%s, %s, %s, %s, %s)",
                    (order_id, reviewer, reviewee, score, comment),
                )
                review_count += 1

    # ---------- 收藏 ----------
    fav_count = 0
    for _ in range(200):
        item_id, seller, *_ = random.choice(items)
        user = random.choice(active_members)
        if user != seller:
            cur.execute(
                "INSERT IGNORE INTO favorite (user_id, item_id, created_at) VALUES (%s, %s, %s)",
                (user, item_id, random_time(0, 20)),
            )
            fav_count += cur.rowcount

    # ---------- 對話與訊息（進行中與已完成的訂單）----------
    msg_count = 0
    for order_id, status, item_id, buyer, seller, campus, order_time in order_rows:
        if status not in ("accepted", "completed", "pending"):
            continue
        cur.execute("INSERT INTO conversation (item_id, buyer_id) VALUES (%s, %s)", (item_id, buyer))
        conv_id = cur.lastrowid
        place = random.choice(MEET_PLACES[campus])
        script = [
            (buyer, "你好，請問商品還在嗎？"),
            (seller, "還在喔！"),
            (buyer, f"可以約在{place}面交嗎？"),
            (seller, "可以，明天中午 12 點方便嗎？"),
            (buyer, "沒問題，明天見！"),
        ]
        if status == "pending":
            script = script[:1]
        t = order_time
        for sender, content in script:
            t += timedelta(minutes=random.randint(1, 90))
            is_read = status != "pending"
            cur.execute(
                "INSERT INTO message (conv_id, sender_id, content, is_read, sent_at) VALUES (%s, %s, %s, %s, %s)",
                (conv_id, sender, content, is_read, min(t, datetime.now())),
            )
            msg_count += 1

    # ---------- 檢舉 ----------
    reasons = ["疑似販賣盜版書", "價格明顯不合理，疑似詐騙", "照片與商品不符", "重複刊登", "違禁品"]
    for i, reason in enumerate(reasons):
        item_id, seller, *_ = random.choice(items)
        reporter = random.choice([m for m in active_members if m != seller])
        cur.execute(
            "INSERT INTO report (reporter_id, item_id, reason, status) VALUES (%s, %s, %s, %s)",
            (reporter, item_id, reason, "resolved" if i == 0 else "pending"),
        )

    # ---------- 通知 ----------
    for order_id, status, item_id, buyer, seller, campus, order_time in order_rows:
        if status == "pending":
            cur.execute(
                "INSERT INTO notification (user_id, type, content, created_at) VALUES (%s, 'order', %s, %s)",
                (seller, f"有人想買你的商品（訂單 #{order_id}），請到「我賣的」確認。", order_time),
            )
        elif status == "rejected":
            cur.execute(
                "INSERT INTO notification (user_id, type, content, is_read, created_at) VALUES (%s, 'order', %s, TRUE, %s)",
                (buyer, f"賣家婉拒了你的訂單 #{order_id}。", order_time + timedelta(hours=3)),
            )

    # ---------- 測試需要的固定條件 ----------
    # 有些測試會直接拿「某個帳號上架中的商品」來下單、檢舉，件數不夠就補到夠（不牽涉任何訂單）
    extra_count = sum(ensure_available(cur, email, minimum, category_ids, campus_ids)
                      for email, minimum in TEST_NEEDS.items())

    conn.commit()
    conn.close()

    print(
        f"✓ 測試資料：會員 {MEMBER_COUNT} + 管理員 1、商品 {ITEM_COUNT}＋補 {extra_count}、訂單 {len(order_rows)}、"
        f"評價 {review_count}、收藏 {fav_count}、訊息 {msg_count}"
    )
    print(f"  測試帳號：admin@nkust.edu.tw / c113151001@nkust.edu.tw，密碼皆為 {PASSWORD}")


if __name__ == "__main__":
    main()
