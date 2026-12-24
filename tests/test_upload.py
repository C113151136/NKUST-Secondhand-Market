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
from testlib import use_csrf_client
from testimages import PNG, JPG, GIF, WEBP, upload
use_csrf_client(app)

results = []
UPLOAD_DIR = app.config["UPLOAD_FOLDER"]
SUBDIR = os.path.basename(UPLOAD_DIR)      # 資料庫存的路徑是「資料夾名稱/檔名」；正式是 uploads，測試是 uploads_test
FIELDS = {"title": "上傳測試", "description": "說明", "price": "100",
          "item_condition": "good", "category_id": "1", "campus_id": "1"}


def check(label, ok, detail=""):
    results.append((label, ok))
    print(("✅" if ok else "❌"), label, detail)


def text(r):
    return r.get_data(as_text=True)


def one(sql, args=()):
    with app.app_context():
        return query(sql, args, one=True)


def files_on_disk():
    return {f for f in os.listdir(UPLOAD_DIR) if f != ".gitkeep"}


def post(c, images, **over):
    return c.post("/items/new", data={**FIELDS, **over, "images": images},
                  content_type="multipart/form-data")


max_item = one("SELECT MAX(item_id) m FROM item")["m"]
disk_before = files_on_disk()
count_before = one("SELECT COUNT(*) n FROM item")["n"]

c = app.test_client()
c.post("/auth/login", data={"email": "c113151001@nkust.edu.tw", "password": "password123"})

try:
    h = text(c.get("/items/new"))
    check("表單可上傳檔案（multipart、多選）", 'enctype="multipart/form-data"' in h and 'type="file"' in h and "multiple" in h)

    # ---------- 會被擋下的情況 ----------
    bad_cases = [
        ("沒有選圖片", [], "請至少上傳 1 張"),
        ("超過 5 張", [upload(PNG, f"{i}.png") for i in range(6)], "最多只能上傳 5 張"),
        ("副檔名 .exe", [upload(PNG, "virus.exe")], "不是支援的格式"),
        ("沒有副檔名", [upload(PNG, "photo")], "不是支援的格式"),
        ("改名成 .jpg 的文字檔", [upload(b"<html><script>alert(1)</script></html>", "fake.jpg")], "內容不是圖片"),
        ("改名成 .png 的 Python 程式", [upload(b"import os\nos.remove('x')\n", "evil.png")], "內容不是圖片"),
        ("空檔案", [upload(b"", "empty.png")], "內容不是圖片"),
        ("單張超過 5 MB", [upload(PNG + b"\x00" * (5 * 1024 * 1024), "big.png")], "超過 5 MB"),
    ]
    for label, imgs, expect in bad_cases:
        h = text(post(c, imgs))
        check(f"擋下：{label}", expect in h)
    check("被擋下時沒有新增商品，也沒有留下任何檔案",
          one("SELECT COUNT(*) n FROM item")["n"] == count_before and files_on_disk() == disk_before)

    h = text(post(c, [upload(PNG, "ok.png")], price="abc"))
    check("其他欄位有錯時，圖片不會先存檔", "請輸入整數價格" in h and files_on_disk() == disk_before)
    check("提醒使用者重新選擇圖片", "請重新選擇" in h)

    r = post(c, [upload(PNG + b"\x00" * (5 * 1024 * 1024 - 1000), f"{i}.png") for i in range(6)])
    check("整個請求超過上限 → 413 中文頁面", r.status_code == 413 and "上傳的檔案太大" in text(r))

    # ---------- 成功刊登 ----------
    imgs = [upload(JPG, "封面.png"), upload(PNG, "../../app.png"), upload(WEBP, "c.webp"), upload(GIF, "d.GIF")]
    r = post(c, imgs)
    new = one("SELECT item_id FROM item WHERE item_id > %s ORDER BY item_id DESC LIMIT 1", (max_item,))
    check("4 張圖刊登成功", r.status_code == 302 and new is not None)
    with app.app_context():
        rows = query("SELECT file_path, sort_order FROM item_image WHERE item_id=%s ORDER BY sort_order",
                     (new["item_id"],))
    check("資料庫存了 4 筆，sort_order 依選檔順序 0,1,2,3", [r_["sort_order"] for r_ in rows] == [0, 1, 2, 3])
    names = [r_["file_path"] for r_ in rows]
    check("路徑格式 <圖片資料夾>/<32 位隨機>.<副檔名>",
          all(re.fullmatch(re.escape(SUBDIR) + r"/[0-9a-f]{32}\.(jpg|png|webp|gif)", p) for p in names), names[0])
    check("副檔名依「內容」決定（封面.png 其實是 JPEG → 存成 .jpg）",
          [p.rsplit(".", 1)[1] for p in names] == ["jpg", "png", "webp", "gif"])
    check("不使用原始檔名（中文、../ 都不會出現在路徑）",
          not any("封面" in p or ".." in p or "app" in p for p in names))
    saved_ok = all(open(os.path.join(UPLOAD_DIR, os.path.basename(p)), "rb").read() == content
                   for p, content in zip(names, [JPG, PNG, WEBP, GIF]))
    check("檔案真的存進 static/uploads/，內容與上傳的一模一樣", saved_ok)
    check("沒有任何檔案跑到 uploads 以外（路徑穿越）", not os.path.exists(os.path.join(os.path.dirname(UPLOAD_DIR), "app.png"))
          and not os.path.exists(os.path.join(sys.argv[1], "app.png")))

    h = text(c.get(f"/items/{new['item_id']}"))
    check("詳細頁顯示 4 張輪播", h.count("carousel-item") == 4 and h.find(names[0]) < h.find(names[1]))
    r = c.get("/" + "static/" + names[0])
    check("圖片網址可以開啟", r.status_code == 200 and r.data == JPG)
    r.close()  # 關閉檔案（Windows 上沒關會無法刪除）
    first_cover = re.search(r'<img src="(/static/' + re.escape(SUBDIR) + r'/[^"]+)" class="card-img-top', text(c.get("/")))
    check("首頁第一張卡片顯示封面（第 1 張圖）", first_cover is not None and first_cover.group(1) == "/static/" + names[0])

    # ---------- 自己選封面 ----------
    def saved_types(cover):
        post(c, [upload(JPG, "a.jpg"), upload(PNG, "b.png"), upload(GIF, "c.gif")], cover_image=cover)
        with app.app_context():
            return [r_["file_path"].rsplit(".", 1)[1] for r_ in query(
                "SELECT file_path FROM item_image WHERE item_id = (SELECT MAX(item_id) FROM item) ORDER BY sort_order")]
    check("選第 3 張當封面 → 排第一，其餘順序不變", saved_types("new2") == ["gif", "jpg", "png"])
    check("封面的值亂填 → 第 1 張當封面",
          all(saved_types(v) == ["jpg", "png", "gif"] for v in ("new0", "new3", "new99", "new-1", "5", "x", "")))

    # ---------- 模擬資料庫寫入失敗：交易要整個 ROLLBACK、圖檔要刪掉 ----------
    # 約束「item_id 不能超過目前最大值」：既有資料都符合，只有新商品的圖片紀錄會違反
    current_max = one("SELECT MAX(item_id) m FROM item")["m"]
    with app.app_context():
        execute(f"ALTER TABLE item_image ADD CONSTRAINT chk_test_fail CHECK (item_id <= {int(current_max)})")
    disk_mid = files_on_disk()
    count_mid = one("SELECT COUNT(*) n FROM item")["n"]
    try:
        post(c, [upload(PNG, "x.png"), upload(JPG, "y.jpg")])
        crashed = False
    except Exception as e:  # TESTING 模式下例外會直接丟到測試程式
        crashed = "chk_test_fail" in str(e)
    check("資料庫寫圖片紀錄失敗時有丟出錯誤", crashed)
    check("交易 ROLLBACK：商品沒有被留下（不會出現沒有圖的半筆資料）",
          one("SELECT COUNT(*) n FROM item")["n"] == count_mid)
    check("已存的 2 個圖檔被刪掉，沒有留下垃圾", files_on_disk() == disk_mid)
finally:
    with app.app_context():
        try:
            execute("ALTER TABLE item_image DROP CHECK chk_test_fail")
        except Exception:
            pass
        execute("DELETE FROM item WHERE item_id > %s", (max_item,))  # item_image 會 CASCADE 刪除
        execute("ALTER TABLE item AUTO_INCREMENT = 1")
        execute("ALTER TABLE item_image AUTO_INCREMENT = 1")
    for f in files_on_disk() - disk_before:
        os.remove(os.path.join(UPLOAD_DIR, f))
    print(f"\n已還原：商品 {one('SELECT COUNT(*) n FROM item')['n']} 件、圖片紀錄 "
          f"{one('SELECT COUNT(*) n FROM item_image')['n']} 筆、uploads 檔案 {len(files_on_disk())} 個")

print(f"\n{sum(ok for _, ok in results)}/{len(results)} 通過")
