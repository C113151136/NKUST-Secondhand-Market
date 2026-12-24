"""產生測試資料（Faker）。

用法：.venv\\Scripts\\python sql\\init_db.py --seed   （重建資料庫並灌資料）
      .venv\\Scripts\\python sql\\seed.py             （只灌資料，資料庫需是剛建好的空庫）
      .venv\\Scripts\\python sql\\seed.py --images-only（不動其他資料，只幫「還沒有圖片」的範例商品補上封面）
      .venv\\Scripts\\python sql\\seed.py --link-books （不動其他資料，只把舊版的範例書換成真實的書並連到 book 表）

測試帳號（密碼都是 password123）：
    管理員   admin@nkust.edu.tw
    一般會員 c1131510{01..30}@nkust.edu.tw

範例商品的封面照片放在 sql/seed_images/（來源與授權見該資料夾的 CREDITS.md），
灌資料時每件商品各複製一份到 static/uploads/，檔名用隨機字串，跟使用者上傳的圖片一樣。
每件各自一份檔案，是因為編輯商品刪圖時會刪掉實體檔案，共用同一個檔案會互相影響。
"""
import json
import os
import random
import secrets
import shutil
import sys
from datetime import datetime, timedelta

import pymysql
from faker import Faker
from werkzeug.security import generate_password_hash

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import Config  # noqa: E402

random.seed(2026)
fake = Faker("zh_TW")
Faker.seed(2026)

PASSWORD = "password123"
MEMBER_COUNT = 30
ITEM_COUNT = 150

CONDITIONS = ["new", "like_new", "good", "fair", "poor"]
CAMPUSES = ["建工", "燕巢", "第一", "楠梓", "旗津"]

SQL_DIR = os.path.dirname(os.path.abspath(__file__))

# 書籍類的範例商品用真實存在的書：資料是爬蟲從網路書店抓回來、存在 seed_books.json 的
# （產生方式見 fetch_seed_books.py；灌資料時只讀這個檔，不連網路）。
with open(os.path.join(SQL_DIR, "seed_books.json"), encoding="utf-8") as _f:
    SEED_BOOKS = json.load(_f)

# 每本書的 (二手價下限, 上限, 封面照片)，順序對應 seed_books.json；上限都低於該書的定價
BOOK_SETTINGS = [
    (200, 600, "book-stack"), (150, 450, "book-shelf-white"), (250, 650, "book-spines"),
    (200, 500, "book-shelf-color"), (100, 300, "book-workbooks"), (200, 500, "book-old-textbook"),
    (200, 480, "book-shelf-white"), (180, 520, "book-old-textbook"), (100, 280, "book-workbooks"),
    (200, 500, "book-stack"), (150, 450, "book-shelf-color"), (250, 600, "book-spines"),
]
assert len(SEED_BOOKS) == len(BOOK_SETTINGS), "seed_books.json 的書數要和 BOOK_SETTINGS 一樣多"

# 12/24 以前的版本，書籍類用的是這些自己取的名稱（順序對應上面的書）；
# --link-books 會把舊資料庫裡這些名稱的範例商品換成真實的書。
OLD_BOOK_TITLES = [
    "微積分 第十版", "計算機概論", "資料庫系統原理", "經濟學原理", "多益 990 分攻略", "會計學（上）",
    "Python 程式設計入門", "統計學", "日文檢定 N3 題庫", "離散數學", "行銷管理", "電子學（含習題解答）",
]

# 分類 → [(商品名稱, 價格下限, 價格上限)]
CATALOG = {
    "書籍": [(book["title"], low, high) for book, (low, high, _) in zip(SEED_BOOKS, BOOK_SETTINGS)],
    "3C 電子": [
        ("iPad 第九代 64G", 5000, 9000), ("羅技無線滑鼠", 150, 500), ("藍牙耳機", 300, 1500),
        ("行動電源 10000mAh", 200, 500), ("機械鍵盤 青軸", 600, 1800), ("24 吋螢幕", 1500, 3500),
        ("工程計算機 fx-991", 200, 450), ("隨身碟 64G", 80, 200), ("Switch 主機", 5000, 7500),
        ("筆電散熱墊", 150, 400),
    ],
    "宿舍用品": [
        ("小冰箱 90L", 1500, 3000), ("電風扇 14 吋", 300, 800), ("LED 檯燈", 150, 500),
        ("單人床墊", 500, 1500), ("曬衣架", 100, 300), ("延長線 6 孔", 80, 250),
        ("收納箱三入", 100, 350), ("電熱水壺", 200, 500), ("小型除濕機", 1500, 3500),
    ],
    "服飾": [
        ("系服 M 號", 100, 300), ("牛仔外套", 300, 900),
        ("球鞋 26cm", 500, 2000), ("羽絨外套", 600, 1800), ("畢業典禮西裝", 800, 2500),
        ("帆布後背包", 200, 700),
    ],
    "其他": [
        ("民謠吉他", 1500, 4000), ("二手腳踏車", 800, 2500), ("桌遊 卡坦島", 500, 1200),
        ("瑜珈墊", 150, 400), ("籃球", 200, 500), ("機車安全帽", 300, 900),
        ("咖啡手沖組", 300, 900),
    ],
}

# 商品名稱 → sql/seed_images/ 裡的封面照片（書籍類共用 6 張書本照片，對照寫在 BOOK_SETTINGS）
SEED_IMAGE_DIR = os.path.join(SQL_DIR, "seed_images")
SEED_IMAGES = {
    **{book["title"]: photo for book, (_, _, photo) in zip(SEED_BOOKS, BOOK_SETTINGS)},
    "iPad 第九代 64G": "ipad", "羅技無線滑鼠": "mouse", "藍牙耳機": "earbuds",
    "行動電源 10000mAh": "power-bank", "機械鍵盤 青軸": "keyboard", "24 吋螢幕": "monitor",
    "工程計算機 fx-991": "calculator", "隨身碟 64G": "usb-drive", "Switch 主機": "switch",
    "筆電散熱墊": "cooling-pad",
    "小冰箱 90L": "mini-fridge", "電風扇 14 吋": "fan", "LED 檯燈": "desk-lamp",
    "單人床墊": "mattress", "曬衣架": "drying-rack", "延長線 6 孔": "power-strip",
    "收納箱三入": "storage-box", "電熱水壺": "kettle", "小型除濕機": "dehumidifier",
    "系服 M 號": "t-shirt", "牛仔外套": "denim-jacket",
    "球鞋 26cm": "sneakers", "羽絨外套": "down-jacket", "畢業典禮西裝": "suit",
    "帆布後背包": "backpack",
    "民謠吉他": "guitar", "二手腳踏車": "bicycle", "桌遊 卡坦島": "catan",
    "瑜珈墊": "yoga-mat", "籃球": "basketball", "機車安全帽": "helmet", "咖啡手沖組": "pour-over",
}


def attach_seed_image(cur, item_id, title):
    """把範例照片複製一份到 static/uploads/（隨機檔名），並寫入 item_image 當封面。
    回傳是否有加圖（商品名稱不在對照表就略過）。"""
    image = SEED_IMAGES.get(title)
    if image is None:
        return False
    filename = f"{secrets.token_hex(16)}.jpg"
    os.makedirs(Config.UPLOAD_FOLDER, exist_ok=True)
    shutil.copyfile(os.path.join(SEED_IMAGE_DIR, image + ".jpg"),
                    os.path.join(Config.UPLOAD_FOLDER, filename))
    cur.execute("INSERT INTO item_image (item_id, file_path, sort_order) VALUES (%s, %s, 0)",
                (item_id, f"uploads/{filename}"))
    return True


def insert_seed_books(cur):
    """把 seed_books.json 的書寫進 book 表（已經有的 ISBN 不重複新增），回傳 {書名: book_id}。"""
    book_ids = {}
    for book in SEED_BOOKS:
        cur.execute("SELECT book_id FROM book WHERE isbn = %s", (book["isbn"],))
        row = cur.fetchone()
        if row is None:
            cur.execute(
                """INSERT INTO book (isbn, title, author, publisher, publish_date,
                                     list_price, cover_url, source_url)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                (book["isbn"], book["title"], book["author"], book["publisher"], book["publish_date"],
                 book["list_price"], book["cover_url"], book["source_url"]),
            )
        book_ids[book["title"]] = row[0] if row else cur.lastrowid
    return book_ids


CONDITION_TEXT = {
    "new": "全新未拆封",
    "like_new": "只用過幾次，幾乎全新",
    "good": "正常使用痕跡，功能完全正常",
    "fair": "有些使用痕跡，不影響使用",
    "poor": "外觀有明顯磨損，介意者勿下",
}

# 面交地點只用每個校區幾乎一定有的通用地點，不寫特定大樓或店家名稱（無法確認是否真的存在）
MEET_PLACES = {c: [f"{c}校區圖書館前", f"{c}校區學生餐廳", f"{c}校區校門口"] for c in CAMPUSES}

GOOD_COMMENTS = ["很準時，東西跟描述一樣！", "人很好溝通順利", "交易愉快，推推", "物況很好，謝謝賣家",
                 "很快就回訊息", "爽快的買家，推薦", None]
BAD_COMMENTS = ["遲到了半小時", "東西跟照片有點落差", "回訊息很慢"]


def random_time(days_back_min, days_back_max):
    delta = timedelta(days=random.uniform(days_back_min, days_back_max))
    return (datetime.now() - delta).replace(microsecond=0)


def main():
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

    conn.commit()
    conn.close()

    print(
        f"✓ 測試資料：會員 {MEMBER_COUNT} + 管理員 1、商品 {ITEM_COUNT}、訂單 {len(order_rows)}、"
        f"評價 {review_count}、收藏 {fav_count}、訊息 {msg_count}"
    )
    print(f"  測試帳號：admin@nkust.edu.tw / c113151001@nkust.edu.tw，密碼皆為 {PASSWORD}")


def add_images_only():
    """不重建資料庫，只幫「完全沒有圖片」且名稱在對照表內的商品補封面。
    使用者自己刊登的商品一定有圖（刊登時必填），所以不會被動到；重複執行也不會重複加。"""
    conn = pymysql.connect(
        host=Config.DB_HOST, port=Config.DB_PORT, user=Config.DB_USER,
        password=Config.DB_PASSWORD, database=Config.DB_NAME, charset="utf8mb4",
    )
    cur = conn.cursor()
    cur.execute(
        """SELECT i.item_id, i.title FROM item i
           WHERE NOT EXISTS (SELECT 1 FROM item_image im WHERE im.item_id = i.item_id)"""
    )
    added = 0
    try:
        for item_id, title in cur.fetchall():
            added += attach_seed_image(cur, item_id, title)
        conn.commit()
    finally:
        conn.close()
    print(f"✓ 已幫 {added} 件範例商品加上封面照片")


def link_books_only():
    """不重建資料庫：把舊版的範例書（「微積分 第十版」這類自己取的名稱）換成真實的書，並連到 book 表。

    只處理「書籍分類、名稱和舊範例完全相同、而且還沒連到書」的商品；
    只改名稱、說明裡的書名和 book_id，價格、狀態、訂單、圖片都不動。重複執行不會重複改。
    """
    conn = pymysql.connect(
        host=Config.DB_HOST, port=Config.DB_PORT, user=Config.DB_USER,
        password=Config.DB_PASSWORD, database=Config.DB_NAME, charset="utf8mb4",
    )
    cur = conn.cursor()
    changed = 0
    try:
        cur.execute("SELECT category_id FROM category WHERE name = '書籍'")
        book_category = cur.fetchone()[0]
        book_ids = insert_seed_books(cur)
        for old_title, book in zip(OLD_BOOK_TITLES, SEED_BOOKS):
            cur.execute(
                """UPDATE item
                      SET title = %s, description = REPLACE(description, %s, %s), book_id = %s
                    WHERE category_id = %s AND title = %s AND book_id IS NULL""",
                (book["title"], old_title, book["title"], book_ids[book["title"]],
                 book_category, old_title),
            )
            changed += cur.rowcount
        conn.commit()
    finally:
        conn.close()
    print(f"✓ book 表已有 {len(SEED_BOOKS)} 本範例書；{changed} 件範例商品已換成真實的書並連上")


if __name__ == "__main__":
    if "--images-only" in sys.argv:
        add_images_only()
    elif "--link-books" in sys.argv:
        link_books_only()
    else:
        main()
