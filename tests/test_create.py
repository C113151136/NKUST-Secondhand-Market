import testenv  # noqa: F401  測試一律用獨立的測試資料庫（要排在載入 app、config 之前）
import os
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


def check(label, ok, detail=""):
    results.append((label, ok))
    print(("✅" if ok else "❌"), label, detail)


def text(r):
    return r.get_data(as_text=True)


def one(sql, args=()):
    with app.app_context():
        return query(sql, args, one=True)


MEMBER = "c113151001@nkust.edu.tw"
member_id = one("SELECT user_id FROM users WHERE email=%s", (MEMBER,))["user_id"]
max_item_before = one("SELECT MAX(item_id) m FROM item")["m"]
disk_before = uploads_snapshot(app)
count_before = one("SELECT COUNT(*) n FROM item")["n"]

GOOD = {"title": "測試用 工程計算機", "description": "第一行\r\n第二行", "price": "350",
        "item_condition": "good", "category_id": "2", "campus_id": "1"}


def post(c, **over):
    # 刊登必須附圖：每次都附一張新的 PNG
    return c.post("/items/new", data={**GOOD, "images": upload(PNG, "a.png"), **over},
                  content_type="multipart/form-data")


try:
    guest = app.test_client()
    r = guest.get("/items/new")
    check("未登入開刊登頁會導向登入", r.status_code == 302 and "/auth/login?next=/items/new" in r.headers["Location"])
    check("未登入直接 POST 也被擋", post(guest).status_code == 302 and one("SELECT COUNT(*) n FROM item")["n"] == count_before)
    check("導覽列有「刊登商品」", 'href="/items/new"' in text(guest.get("/")))

    c = app.test_client()
    c.post("/auth/login", data={"email": MEMBER, "password": "password123"})
    r = c.get("/items/new")
    h = text(r)
    check("登入後可開刊登頁", r.status_code == 200 and "刊登商品" in h)
    check("分類、校區選項來自資料庫", all(x in h for x in ["書籍", "3C 電子", "宿舍用品", "服飾", "其他",
                                                         "建工", "燕巢", "第一", "楠梓", "旗津"]))
    check("狀況選項 5 種", all(x in h for x in ["全新", "近全新", "良好", "普通", "有明顯使用痕跡"]))

    cases = [
        ("名稱空白", dict(title="  "), "請輸入商品名稱"),
        ("名稱超過 100 字", dict(title="字" * 101), "最多 100 個字"),
        ("說明空白", dict(description=""), "請輸入商品說明"),
        ("說明超過 2000 字", dict(description="字" * 2001), "最多 2000 個字"),
        ("價格空白", dict(price=""), "請輸入整數價格"),
        ("價格負數", dict(price="-5"), "請輸入整數價格"),
        ("價格小數", dict(price="12.5"), "請輸入整數價格"),
        ("價格科學記號", dict(price="1e3"), "請輸入整數價格"),
        ("價格全形數字", dict(price="１００"), "請輸入整數價格"),
        ("價格超過上限", dict(price="1000001"), "不能超過 1,000,000 元"),
        ("狀況亂填", dict(item_condition="broken"), "請選擇商品狀況"),
        ("分類不存在", dict(category_id="99"), "請選擇分類"),
        ("分類不是數字", dict(category_id="1 OR 1=1"), "請選擇分類"),
        ("校區不存在", dict(campus_id="0"), "請選擇面交校區"),
    ]
    for label, over, expect in cases:
        h = text(post(c, **over))
        check(f"擋下：{label}", expect in h)
    check("錯誤時沒有新增任何商品", one("SELECT COUNT(*) n FROM item")["n"] == count_before)

    import re
    h = text(post(c, price="abc"))

    def selected(sel):
        block = re.search(rf'<select[^>]*id="{sel}".*?</select>', h, re.S).group(0)
        return re.findall(r'<option value="([^"]*)"\s*selected\s*>', block)

    textarea = re.search(r"<textarea.*?>(.*?)</textarea>", h, re.S).group(1)
    check("出錯時保留已填的內容（名稱、說明、下拉選單）",
          f'value="{GOOD["title"]}"' in h and textarea == "第一行\n第二行"
          and selected("item_condition") == ["good"] and selected("category_id") == ["2"]
          and selected("campus_id") == ["1"])

    r = post(c)
    loc = r.headers.get("Location", "")
    new = one("SELECT * FROM item WHERE item_id > %s ORDER BY item_id DESC LIMIT 1", (max_item_before,))
    check("刊登成功導向新商品詳細頁", r.status_code == 302 and new is not None and loc == f"/items/{new['item_id']}", loc)
    check("資料正確寫入（賣家、價格、狀態 available、換行統一為 \\n）",
          new["seller_id"] == member_id and new["price"] == 350 and new["status"] == "available"
          and new["description"] == "第一行\n第二行" and new["category_id"] == 2 and new["campus_id"] == 1)
    h = text(c.get(loc))
    check("詳細頁顯示刊登成功訊息、且是自己的商品", "商品已刊登" in h and "編輯商品" in h)
    first_link = re.search(r'href="/items/(\d+)"\s*class="stretched-link', text(c.get("/"))).group(1)
    check("新商品出現在首頁第一張", first_link == str(new["item_id"]), f"第一張 #{first_link}")

    r = post(c, title="免費送 <b>舊講義</b>", price="0")
    free = one("SELECT * FROM item WHERE item_id > %s ORDER BY item_id DESC LIMIT 1", (max_item_before,))
    h = text(c.get(f"/items/{free['item_id']}"))
    check("價格 0（免費）可以刊登", free["price"] == 0 and "$0" in h)
    check("名稱中的 HTML 被跳脫", "<b>舊講義</b>" not in h and "&lt;b&gt;舊講義" in h)

    r = post(c, seller_id="2", status="sold")
    hacked = one("SELECT * FROM item WHERE item_id > %s ORDER BY item_id DESC LIMIT 1", (max_item_before,))
    check("表單多塞 seller_id、status 無效（仍是自己、available）",
          hacked["seller_id"] == member_id and hacked["status"] == "available")
finally:
    with app.app_context():
        execute("DELETE FROM item WHERE item_id > %s", (max_item_before,))
        execute("ALTER TABLE item AUTO_INCREMENT = 1")
        execute("ALTER TABLE item_image AUTO_INCREMENT = 1")
    uploads_cleanup(app, disk_before)
    print(f"\n已還原：刪除測試商品，商品數 {one('SELECT COUNT(*) n FROM item')['n']}（測試前 {count_before}）")

print(f"\n{sum(ok for _, ok in results)}/{len(results)} 通過")
