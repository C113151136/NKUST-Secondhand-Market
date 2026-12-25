"""產生示範資料：三個帳號，以及他們之間的商品、訂單、評價、收藏、訊息、檢舉、通知。

用法：.venv\\Scripts\\python sql\\init_db.py --seed   （重建資料庫並灌資料）
      .venv\\Scripts\\python sql\\seed.py             （只灌資料，資料庫需是剛建好的空庫）
      .venv\\Scripts\\python sql\\seed.py --images-only（不動其他資料，只幫「還沒有圖片」的範例商品補上封面）
      .venv\\Scripts\\python sql\\seed.py --link-books （不動其他資料，只把舊版的範例書換成真實的書並連到 book 表）

帳號從哪裡來：
    sql/demo_accounts.json          自己的帳號（裡面有真實的信箱，所以不上傳；格式和範本相同）
    sql/demo_accounts.example.json  範本：三個示範帳號 demo1～demo3@nkust.edu.tw，密碼 password
    有前者就用前者，沒有就用範本。

範例商品的封面照片放在 sql/seed_images/（來源與授權見該資料夾的 CREDITS.md），
灌資料時每件商品各複製一份到 static/uploads/，檔名用隨機字串，跟使用者上傳的圖片一樣。
每件各自一份檔案，是因為編輯商品刪圖時會刪掉實體檔案，共用同一個檔案會互相影響。

自動測試用的是另一批假資料（tests/seed_fixture.py，30 位假會員），存在獨立的測試資料庫，和這裡無關。
"""
import json
import os
import random
import secrets
import shutil
import sys
from datetime import datetime, timedelta

import pymysql
from werkzeug.security import generate_password_hash

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import Config  # noqa: E402

CONDITIONS = ["new", "like_new", "good", "fair", "poor"]
CAMPUSES = ["建工", "燕巢", "第一", "楠梓", "旗津"]

SQL_DIR = os.path.dirname(os.path.abspath(__file__))
ACCOUNTS_FILE = os.path.join(SQL_DIR, "demo_accounts.json")
ACCOUNTS_EXAMPLE_FILE = os.path.join(SQL_DIR, "demo_accounts.example.json")

# 書籍類的範例商品用真實存在的書：資料是爬蟲從網路書店抓回來、存在 seed_books.json 的
# （產生方式見 fetch_seed_books.py；灌資料時只讀這個檔，不連網路）。
with open(os.path.join(SQL_DIR, "seed_books.json"), encoding="utf-8") as _f:
    SEED_BOOKS = json.load(_f)

# 每本書的 (二手價下限, 上限, 封面照片)，順序對應 seed_books.json；上限都低於該書的定價
BOOK_SETTINGS = [
    (200, 600, "book-stack"), (150, 450, "book-shelf-white"), (250, 650, "book-spines"),
    (200, 500, "book-shelf-color"), (100, 300, "book-workbooks"), (200, 500, "book-stack"),
    (200, 480, "book-shelf-white"), (180, 520, "book-shelf-color"), (100, 280, "book-workbooks"),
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

# 商品名稱 → sql/seed_images/ 裡的封面照片（書籍類共用 5 張書本照片，對照寫在 BOOK_SETTINGS）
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

CONDITION_TEXT = {
    "new": "全新未拆封",
    "like_new": "只用過幾次，幾乎全新",
    "good": "正常使用痕跡，功能完全正常",
    "fair": "有些使用痕跡，不影響使用",
    "poor": "外觀有明顯磨損，介意者勿下",
}

# 面交地點只用每個校區幾乎一定有的通用地點，不寫特定大樓或店家名稱（無法確認是否真的存在）
MEET_PLACES = {c: [f"{c}校區圖書館前", f"{c}校區學生餐廳", f"{c}校區校門口"] for c in CAMPUSES}

# 測試用的假資料（tests/seed_fixture.py）用的評語
GOOD_COMMENTS = ["很準時，東西跟描述一樣！", "人很好溝通順利", "交易愉快，推推", "物況很好，謝謝賣家",
                 "很快就回訊息", "爽快的買家，推薦", None]
BAD_COMMENTS = ["遲到了半小時", "東西跟照片有點落差", "回訊息很慢"]

# ---------- 示範資料的規模 ----------
# 書籍：每本書有幾個人在賣（順序對應 seed_books.json）。
# 前三本三個人都有、接著三本有兩個人、其餘各一人，這樣比價頁才有得比。
BOOK_SELLERS = [3, 3, 3, 2, 2, 2, 1, 1, 1, 1, 1, 1]
OTHER_COUNTS = {"3C 電子": 11, "宿舍用品": 11, "服飾": 7, "其他": 10}     # 書以外每個分類幾件
COMPLETED_OTHERS = 8                                                      # 書以外已成交的件數
GROUP_SIZES = {"accepted": 3, "pending": 2, "rejected": 2, "cancelled": 2, "removed": 4}
FAVORITES_PER_MEMBER = 6

# 示範資料的評語：買家評賣家、賣家評買家各一組，才不會出現賣家說「謝謝賣家」
BUYER_COMMENTS = ["很準時，東西跟描述一樣！", "物況很好，謝謝賣家", "人很好溝通順利", "很快就回訊息", "交易愉快，推推", None]
SELLER_COMMENTS = ["爽快的買家，推薦", "很準時，交易愉快", "人很好溝通順利", "很快就回訊息", None]
SOSO_COMMENTS = ["回訊息有點慢，不過交易順利", "面交時間改了一次，其他都很好"]
REPORT_REASONS = ["照片與商品不符", "重複刊登", "商品分類放錯了"]


def connect():
    return pymysql.connect(
        host=Config.DB_HOST, port=Config.DB_PORT, user=Config.DB_USER,
        password=Config.DB_PASSWORD, database=Config.DB_NAME, charset="utf8mb4",
    )


def attach_seed_image(cur, item_id, title):
    """把範例照片複製一份到圖片資料夾（隨機檔名），並寫入 item_image 當封面。
    回傳是否有加圖（商品名稱不在對照表就略過）。"""
    image = SEED_IMAGES.get(title)
    if image is None:
        return False
    filename = f"{secrets.token_hex(16)}.jpg"
    os.makedirs(Config.UPLOAD_FOLDER, exist_ok=True)
    shutil.copyfile(os.path.join(SEED_IMAGE_DIR, image + ".jpg"),
                    os.path.join(Config.UPLOAD_FOLDER, filename))
    # 資料庫存的是相對於 static/ 的路徑，例如 uploads/3f2a...c9.jpg
    cur.execute("INSERT INTO item_image (item_id, file_path, sort_order) VALUES (%s, %s, 0)",
                (item_id, f"{os.path.basename(Config.UPLOAD_FOLDER)}/{filename}"))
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


# ---------------------------------------------------------
# 示範帳號
# ---------------------------------------------------------
def load_accounts():
    """讀示範帳號，回傳 (密碼, [{email, nickname, role}], 讀的是哪個檔)。
    有 demo_accounts.json（自己的帳號，不上傳）就用它，沒有就用範本檔的三個示範帳號。"""
    path = ACCOUNTS_FILE if os.path.exists(ACCOUNTS_FILE) else ACCOUNTS_EXAMPLE_FILE
    name = os.path.basename(path)
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    password, members = data.get("password"), data.get("members", [])

    domain = "@" + Config.SCHOOL_EMAIL_DOMAIN
    if not password or len(password) < 8:
        sys.exit(f"{name}：password 至少要 8 個字")
    if len(members) < 3:
        sys.exit(f"{name}：members 至少要 3 個帳號（買家、賣家、管理員各要有人）")
    for m in members:
        m.setdefault("role", "member")
        if not str(m.get("email", "")).endswith(domain) or not m.get("nickname") or m["role"] not in ("member", "admin"):
            sys.exit(f"{name}：每個帳號要有 {domain} 結尾的 email、nickname，role 只能是 member 或 admin")
    if len({m["email"] for m in members}) != len(members):
        sys.exit(f"{name}：email 不能重複")
    if not any(m["role"] == "admin" for m in members):
        sys.exit(f"{name}：至少要有一個帳號的 role 是 admin，不然進不了管理後台")
    return password, members, name


# ---------------------------------------------------------
# 示範資料：先排好「誰賣什麼、哪些已經賣掉」，再寫進資料庫
# ---------------------------------------------------------
def plan_items(n):
    """排出每一件商品由誰賣。回傳 [{seller（第幾個帳號）, category, name, low, high, group}]。
    每個人件數差不多，而且同一個人不會重複賣同一種東西。"""
    plan, counts, taken = [], [0] * n, set()

    def add(category, name, low, high):
        turn = len(plan)
        candidates = [s for s in range(n) if (s, name) not in taken] or list(range(n))
        seller = min(candidates, key=lambda s: (counts[s], (s - turn) % n))    # 件數最少的人優先
        counts[seller] += 1
        taken.add((seller, name))
        plan.append({"seller": seller, "category": category, "name": name, "low": low, "high": high,
                     "group": "available"})

    for (name, low, high), sellers in zip(CATALOG["書籍"], BOOK_SELLERS):
        for _ in range(min(sellers, n)):
            add("書籍", name, low, high)
    for category, count in OTHER_COUNTS.items():
        names = CATALOG[category]
        for i in range(count):
            add(category, *names[i % len(names)])
    return plan


def assign_groups(plan, n, rng):
    """決定哪些商品已成交、被預約、被拒絕或取消過、已下架（其餘都是上架中），每種情況輪流分給每個人。
    回傳已成交的商品（依成交先後）。"""
    completed, used_sellers = [], set()
    # 每個人都在賣的那幾本書各賣掉一本，比價頁才有「過去成交」可以看；賣掉的人各不相同
    for (name, _, _), sellers in zip(CATALOG["書籍"], BOOK_SELLERS):
        if sellers < 3:
            continue
        copies = [e for e in plan if e["name"] == name]
        entry = next((e for e in copies if e["seller"] not in used_sellers), copies[0])
        used_sellers.add(entry["seller"])
        entry["group"] = "completed"
        completed.append(entry)

    pool = [e for e in plan if e["category"] != "書籍"]
    rng.shuffle(pool)

    def left(category):
        return sum(1 for e in pool if e["group"] == "available" and e["category"] == category)

    def take(group, count, start):
        taken = []
        for i in range(count):
            want = (start + i) % n
            free = [e for e in pool if e["group"] == "available"]
            candidates = [e for e in free if e["seller"] == want] or free
            entry = max(candidates, key=lambda e: left(e["category"]))   # 從剩最多的分類拿，才不會把某個分類拿光
            entry["group"] = group
            taken.append(entry)
        return taken

    completed += take("completed", COMPLETED_OTHERS, start=len(completed))
    for start, (group, count) in enumerate(GROUP_SIZES.items()):
        take(group, count, start)
    return completed


def main():
    password, accounts, source = load_accounts()
    n = len(accounts)
    rng = random.Random(2026)     # 固定亂數種子：每次重建出來的示範資料都一樣
    now = datetime.now().replace(microsecond=0)

    def ago(days_min, days_max):
        """幾天前的某個時間點（在 days_min～days_max 天之間隨機）。"""
        return now - timedelta(seconds=int(rng.uniform(days_min, days_max) * 86400))

    conn = connect()
    cur = conn.cursor()
    password_hash = generate_password_hash(password)   # 三個帳號用同一組密碼

    # ---------- 參照資料 ----------
    cur.execute("SELECT name, campus_id FROM campus")
    campus_ids = dict(cur.fetchall())
    cur.execute("SELECT name, category_id FROM category")
    category_ids = dict(cur.fetchall())

    # ---------- 使用者 ----------
    member_ids = []
    for account in accounts:
        cur.execute(
            "INSERT INTO users (email, password_hash, nickname, role, created_at) VALUES (%s, %s, %s, %s, %s)",
            (account["email"], password_hash, account["nickname"], account["role"], ago(88, 98)),
        )
        member_ids.append(cur.lastrowid)

    # ---------- 書籍資料（爬蟲抓回來的，見 seed_books.json）----------
    book_ids = insert_seed_books(cur)   # 書名 → book_id

    # ---------- 商品 ----------
    plan = plan_items(n)
    completed = assign_groups(plan, n, rng)

    # 上架時間：已成交的由舊到新平均分布在近三個月（統計圖才有好幾個月的資料），最後一筆最近
    for j, entry in enumerate(completed):
        newest = 83 - j * 75 / max(len(completed) - 1, 1)
        entry["created"] = ago(newest, newest + 3)
    created_range = {"removed": (10, 60), "rejected": (8, 30), "cancelled": (8, 30),
                     "accepted": (3, 12), "pending": (2, 8), "available": (0.2, 45)}
    for entry in plan:
        if entry["group"] != "completed":
            entry["created"] = ago(*created_range[entry["group"]])

    for entry in sorted(plan, key=lambda e: e["created"]):     # 依上架時間寫入，編號越大越新
        condition = rng.choices(CONDITIONS, weights=[1, 3, 4, 2, 1])[0]
        campus = rng.choice(CAMPUSES)
        price = round(rng.randint(entry["low"], entry["high"]), -1)
        name = entry["name"]
        description = (
            f"{name}，{CONDITION_TEXT[condition]}。\n"
            f"可在{campus}校區面交，時間可以再討論。\n"
            f"{rng.choice(['不議價，謝謝', '小議可', '誠可議', '急售，便宜賣'])}。"
        )
        cur.execute(
            """INSERT INTO item (seller_id, category_id, campus_id, book_id, title, description,
                                 price, item_condition, created_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            # book_ids.get：書籍類的商品連到那本書，其他分類是 None
            (member_ids[entry["seller"]], category_ids[entry["category"]], campus_ids[campus],
             book_ids.get(name), name, description, price, condition, entry["created"]),
        )
        entry.update(item_id=cur.lastrowid, price=price, campus=campus)
        attach_seed_image(cur, entry["item_id"], name)

    # ---------- 訂單 ----------
    # 直接寫入最終狀態；商品狀態手動對齊（觸發程序只在 UPDATE 訂單時作用）
    item_status = {"completed": "sold", "accepted": "reserved", "pending": "reserved",
                   "rejected": "available", "cancelled": "available"}
    orders = []   # {order_id, status, entry, buyer（第幾個帳號）, seller, time}
    for status in item_status:
        entries = completed if status == "completed" else [e for e in plan if e["group"] == status]
        for j, entry in enumerate(entries):
            seller = entry["seller"]
            buyer = (seller + 1 + (j // n) % (n - 1)) % n      # 輪流由其他人來買
            order_time = min(entry["created"] + timedelta(hours=rng.uniform(2, 72)), now - timedelta(hours=1))
            order_time = order_time.replace(microsecond=0)
            meet_time = meet_place = None
            if status in ("accepted", "completed"):
                meet_time = (order_time + timedelta(days=rng.randint(1, 3))).replace(
                    hour=rng.choice([10, 12, 13, 17, 18]), minute=0, second=0)
                meet_place = rng.choice(MEET_PLACES[entry["campus"]])
            done = status == "completed"
            if done:  # 已完成的面交時間一定在過去
                meet_time = min(meet_time, now.replace(minute=0, second=0) - timedelta(hours=2))
            final_price = entry["price"] - rng.choice([0, 0, 0, 10, 20, 50]) if done else entry["price"]
            cur.execute(
                """INSERT INTO orders (item_id, buyer_id, final_price, status, meet_time, meet_place,
                                       buyer_confirmed, seller_confirmed, created_at)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (entry["item_id"], member_ids[buyer], max(final_price, 0), status, meet_time, meet_place,
                 done, done, order_time),
            )
            orders.append({"order_id": cur.lastrowid, "status": status, "entry": entry,
                           "buyer": buyer, "seller": seller, "time": order_time})
            cur.execute("UPDATE item SET status = %s WHERE item_id = %s", (item_status[status], entry["item_id"]))

    removed = [e for e in plan if e["group"] == "removed"]
    for i, entry in enumerate(removed):
        # 第一件對應下面「已處理」的檢舉，算管理員下架；其他是賣家自己下架，可以示範「重新上架」
        cur.execute("UPDATE item SET status = 'removed', removed_by_admin = %s WHERE item_id = %s",
                    (i == 0, entry["item_id"]))

    # ---------- 評價（INSERT 會觸發 trg_review_after_insert 更新信用分數）----------
    # 最近成交的那一筆還沒有人評價、前一筆只有買家評了，登入後可以直接示範「評價」
    review_count = 0
    done_orders = [o for o in orders if o["status"] == "completed"]
    for j, order in enumerate(done_orders):
        sides = [("buyer", "seller", BUYER_COMMENTS), ("seller", "buyer", SELLER_COMMENTS)]
        if j == len(done_orders) - 1:
            sides = []
        elif j == len(done_orders) - 2:
            sides = sides[:1]
        for reviewer, reviewee, comments in sides:
            score = rng.choices([5, 4, 3], weights=[55, 35, 10])[0]
            comment = rng.choice(comments if score >= 4 else SOSO_COMMENTS)
            cur.execute(
                "INSERT INTO review (order_id, reviewer_id, reviewee_id, score, comment) VALUES (%s, %s, %s, %s, %s)",
                (order["order_id"], member_ids[order[reviewer]], member_ids[order[reviewee]], score, comment),
            )
            review_count += 1

    # ---------- 收藏（每個人收藏幾件別人上架中的商品）----------
    plain = [e for e in plan if e["group"] == "available"]     # 上架中、沒有任何訂單紀錄的商品
    favorites = []   # (第幾個帳號, 商品)
    for user in range(n):
        for entry in rng.sample([e for e in plain if e["seller"] != user], FAVORITES_PER_MEMBER):
            liked_at = min(max(entry["created"] + timedelta(hours=1), ago(0, 20)), now)
            cur.execute("INSERT INTO favorite (user_id, item_id, created_at) VALUES (%s, %s, %s)",
                        (member_ids[user], entry["item_id"], liked_at))
            favorites.append((user, entry))

    # ---------- 降價（UPDATE 會觸發 trg_item_price_drop，自動通知收藏的人）----------
    # 讓前兩個帳號各有一件收藏的商品降價，登入後通知裡就看得到「降價通知」
    price_drops = 0
    for user in range(min(2, n)):
        entry = next(e for u, e in favorites if u == user and "dropped" not in e)
        entry["dropped"] = True
        drop = max(int(round(entry["price"] * 0.1, -1)), 10)     # 降一成，四捨五入到十位
        cur.execute("UPDATE item SET price = price - %s WHERE item_id = %s", (drop, entry["item_id"]))
        entry["price"] -= drop
        price_drops += 1

    # ---------- 對話與訊息（進行中與已完成的訂單）----------
    msg_count = 0

    def add_messages(entry, buyer, script, start, last_unread):
        nonlocal msg_count
        cur.execute("INSERT INTO conversation (item_id, buyer_id) VALUES (%s, %s)",
                    (entry["item_id"], member_ids[buyer]))
        conv_id = cur.lastrowid
        t = start
        for i, (sender, content) in enumerate(script):
            t += timedelta(minutes=rng.randint(1, 90))
            is_read = not (last_unread and i == len(script) - 1)
            cur.execute(
                "INSERT INTO message (conv_id, sender_id, content, is_read, sent_at) VALUES (%s, %s, %s, %s, %s)",
                (conv_id, member_ids[sender], content, is_read, min(t, now)),
            )
            msg_count += 1

    for order in orders:
        if order["status"] not in ("accepted", "completed", "pending"):
            continue
        buyer, seller = order["buyer"], order["seller"]
        place = rng.choice(MEET_PLACES[order["entry"]["campus"]])
        script = [
            (buyer, "你好，請問商品還在嗎？"),
            (seller, "還在喔！"),
            (buyer, f"可以約在{place}面交嗎？"),
            (seller, "可以，明天中午 12 點方便嗎？"),
            (buyer, "沒問題，明天見！"),
        ]
        pending = order["status"] == "pending"
        add_messages(order["entry"], buyer, script[:1] if pending else script, order["time"], last_unread=pending)

    # 兩個還沒下單、只是先問問看的對話（各留一則未讀訊息，導覽列會有未讀數）
    asked = []
    for seller, buyer in ((0, 1), (2 % n, 0)):
        entry = next(e for e in plain if e["seller"] == seller and e not in asked and "dropped" not in e)
        asked.append(entry)
        script = [(buyer, f"你好，請問「{entry['name']}」還在嗎？可以小議嗎？")]
        if seller != 0:
            script.append((seller, f"還在喔，{entry['campus']}校區面交的話可以算你便宜一點"))
        add_messages(entry, buyer, script, ago(0.3, 2), last_unread=True)

    # ---------- 檢舉（一筆已處理：對應一件已下架的商品；兩筆待處理，登入管理員可以示範處理）----------
    is_admin = [a["role"] == "admin" for a in accounts]
    admins = [member_ids[i] for i in range(n) if is_admin[i]]
    report_targets = [(removed[0], "resolved")]
    for seller in range(n):
        if not is_admin[seller] and len(report_targets) < len(REPORT_REASONS):
            entry = next(e for e in plain if e["seller"] == seller and e["category"] != "書籍"
                         and e not in asked and "dropped" not in e)
            report_targets.append((entry, "pending"))
    for (entry, status), reason in zip(report_targets, REPORT_REASONS):
        # 檢舉的人：賣家以外的一般會員優先（管理員是處理檢舉的人）
        others = [i for i in range(n) if i != entry["seller"]]
        reporter = next((i for i in others if not is_admin[i]), others[0])
        cur.execute("INSERT INTO report (reporter_id, item_id, reason, status) VALUES (%s, %s, %s, %s)",
                    (member_ids[reporter], entry["item_id"], reason, status))
        if status == "pending":      # 和網站上送出檢舉時一樣，通知管理員
            for admin_id in admins:
                cur.execute("INSERT INTO notification (user_id, type, content, created_at) VALUES (%s, 'report', %s, %s)",
                            (admin_id, f"新檢舉：「{entry['name']}」{reason}", ago(0.1, 1)))

    # ---------- 訂單的通知（文字和網站實際發出的一樣）----------
    for order in orders:
        title, order_id = order["entry"]["name"], order["order_id"]
        buyer_id, seller_id = member_ids[order["buyer"]], member_ids[order["seller"]]
        buyer_name = accounts[order["buyer"]]["nickname"]
        if order["status"] == "pending":
            cur.execute(
                "INSERT INTO notification (user_id, type, content, created_at) VALUES (%s, 'order', %s, %s)",
                (seller_id, f"{buyer_name} 想買你的「{title}」（訂單 #{order_id}），請盡快確認。", order["time"]),
            )
        elif order["status"] == "accepted":
            cur.execute(
                "INSERT INTO notification (user_id, type, content, created_at) VALUES (%s, 'order', %s, %s)",
                (buyer_id, f"賣家接受了你的訂單 #{order_id}「{title}」，請透過站內訊息約面交時間與地點。",
                 order["time"] + timedelta(hours=2)),
            )
        elif order["status"] == "rejected":
            cur.execute(
                "INSERT INTO notification (user_id, type, content, is_read, created_at) VALUES (%s, 'order', %s, TRUE, %s)",
                (buyer_id, f"賣家婉拒了你的訂單 #{order_id}「{title}」。", order["time"] + timedelta(hours=3)),
            )

    conn.commit()
    conn.close()

    admin_names = "、".join(a["nickname"] for a in accounts if a["role"] == "admin")
    print(
        f"✓ 示範資料：帳號 {n}（管理員：{admin_names}）、商品 {len(plan)}、訂單 {len(orders)}、評價 {review_count}、"
        f"收藏 {len(favorites)}、訊息 {msg_count}、降價通知 {price_drops}"
    )
    print(f"  帳號來自 sql/{source}：" + "、".join(a["email"] for a in accounts))


def add_images_only():
    """不重建資料庫，只幫「完全沒有圖片」且名稱在對照表內的商品補封面。
    使用者自己刊登的商品一定有圖（刊登時必填），所以不會被動到；重複執行也不會重複加。"""
    conn = connect()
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
    conn = connect()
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
