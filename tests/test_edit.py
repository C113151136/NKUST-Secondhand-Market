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
from testimages import PNG, JPG, GIF, WEBP, upload
use_csrf_client(app)

results = []
UPLOAD_DIR = app.config["UPLOAD_FOLDER"]
STATIC_DIR = os.path.dirname(UPLOAD_DIR)
A = "c113151001@nkust.edu.tw"   # 賣家
B = "c113151002@nkust.edu.tw"   # 其他會員（收藏者）
C = "c113151003@nkust.edu.tw"   # 其他會員（收藏者）
FIELDS = {"title": "編輯測試商品", "description": "原本的說明", "price": "500",
          "item_condition": "good", "category_id": "1", "campus_id": "1"}


def check(label, ok, detail=""):
    results.append((label, ok))
    print(("✅" if ok else "❌"), label, detail)


def text(r):
    return r.get_data(as_text=True)


def q(sql, args=()):
    with app.app_context():
        return query(sql, args)


def one(sql, args=()):
    with app.app_context():
        return query(sql, args, one=True)


def run(sql, args=()):
    with app.app_context():
        return execute(sql, args)


def client(email):
    c = app.test_client()
    c.post("/auth/login", data={"email": email, "password": "password123"})
    return c


def uid(email):
    return one("SELECT user_id FROM users WHERE email=%s", (email,))["user_id"]


def images_of(item_id):
    return q("SELECT image_id, file_path, sort_order FROM item_image WHERE item_id=%s ORDER BY sort_order",
             (item_id,))


def on_disk(path):
    return os.path.exists(os.path.join(STATIC_DIR, path))


def edit(c, item_id, images=None, **over):
    data = {**FIELDS, **over}
    if images is not None:
        data["images"] = images
    return c.post(f"/items/{item_id}/edit", data=data, content_type="multipart/form-data")


max_item = one("SELECT MAX(item_id) m FROM item")["m"]
max_noti = one("SELECT COALESCE(MAX(noti_id),0) m FROM notification")["m"]
disk_before = uploads_snapshot(app)

ca, cb = client(A), client(B)
try:
    # ---------- 準備：A 刊登一件 3 張圖的商品，B 刊登一件 1 張圖的商品 ----------
    ca.post("/items/new", data={**FIELDS, "images": [upload(PNG, "1.png"), upload(JPG, "2.jpg"), upload(GIF, "3.gif")]},
            content_type="multipart/form-data")
    iid = one("SELECT MAX(item_id) m FROM item")["m"]
    cb.post("/items/new", data={**FIELDS, "title": "B 的商品", "images": [upload(PNG, "b.png")]},
            content_type="multipart/form-data")
    other_iid = one("SELECT MAX(item_id) m FROM item")["m"]
    other_img = images_of(other_iid)[0]
    img1, img2, img3 = images_of(iid)
    url = f"/items/{iid}/edit"
    print(f"準備：商品 #{iid}（3 張圖），B 的商品 #{other_iid}\n")

    # ---------- 權限 ----------
    r = app.test_client().get(url)
    check("訪客開編輯頁 → 導向登入", r.status_code == 302 and "/auth/login" in r.headers["Location"])
    r = cb.get(url)
    check("別人開編輯頁 → 403 中文頁面", r.status_code == 403 and "沒有權限" in text(r))
    r = edit(cb, iid, title="被別人改掉")
    check("別人送出編輯 → 403，資料沒變", r.status_code == 403 and one("SELECT title FROM item WHERE item_id=%s", (iid,))["title"] == "編輯測試商品")
    r = ca.get("/items/999999/edit")
    check("不存在的商品 → 404 中文頁面", r.status_code == 404 and "找不到頁面" in text(r))

    # ---------- 表單預先填好 ----------
    h = text(ca.get(url))
    check("編輯頁標題與按鈕", "編輯商品" in h and "儲存" in h and "刊登</button>" not in h)
    check("文字欄位預先填好", 'value="編輯測試商品"' in h and "原本的說明</textarea>" in h and 'value="500"' in h)
    check("列出 3 張目前的圖片，第 1 張預設是封面",
          h.count('name="delete_images"') == 3 and re.search(rf'value="{img1["image_id"]}"\s*checked', h) is not None)
    check("詳細頁：賣家看到「編輯商品」，別人看不到",
          f'href="{url}"' in text(ca.get(f"/items/{iid}")) and f'href="{url}"' not in text(cb.get(f"/items/{iid}")))

    # ---------- 修改文字、漲價（不通知）----------
    run("INSERT INTO favorite (user_id, item_id) VALUES (%s,%s),(%s,%s)", (uid(B), iid, uid(C), iid))
    r = edit(ca, iid, title="改過的名稱", description="新說明\r\n第二行", price="600", item_condition="like_new",
             category_id="2", campus_id="3")
    row = one("SELECT * FROM item WHERE item_id=%s", (iid,))
    check("文字欄位修改成功", r.status_code == 302 and row["title"] == "改過的名稱" and row["description"] == "新說明\n第二行"
          and row["price"] == 600 and row["item_condition"] == "like_new" and row["category_id"] == 2 and row["campus_id"] == 3)
    check("顯示「商品已更新」", "商品已更新" in text(ca.get(f"/items/{iid}")))
    check("漲價不會通知收藏者", one("SELECT COUNT(*) n FROM notification WHERE noti_id > %s", (max_noti,))["n"] == 0)
    check("沒動圖片時圖片維持原樣", [i["image_id"] for i in images_of(iid)] == [img1["image_id"], img2["image_id"], img3["image_id"]])

    # ---------- 降價 → 觸發程序通知收藏者 ----------
    edit(ca, iid, title="改過的名稱", price="450")
    notis = q("SELECT user_id, type, content FROM notification WHERE noti_id > %s ORDER BY user_id", (max_noti,))
    check("降價 → 2 位收藏者各收到 1 則通知（trg_item_price_drop）",
          sorted(n["user_id"] for n in notis) == sorted([uid(B), uid(C)]) and all(n["type"] == "price_drop" for n in notis),
          notis[0]["content"] if notis else "")
    check("通知內容有商品名稱與新舊價格", bool(notis) and "改過的名稱" in notis[0]["content"]
          and "$600" in notis[0]["content"] and "$450" in notis[0]["content"])
    check("賣家自己沒有收到通知", uid(A) not in [n["user_id"] for n in notis])

    # ---------- 圖片：刪除、換封面、新增 ----------
    r = edit(ca, iid, delete_images=str(img2["image_id"]), cover_image=str(img3["image_id"]))
    imgs = images_of(iid)
    check("刪除第 2 張：資料庫少一筆", [i["image_id"] for i in imgs] == [img3["image_id"], img1["image_id"]])
    check("刪除的圖檔從硬碟移除，其他保留", not on_disk(img2["file_path"]) and on_disk(img1["file_path"]) and on_disk(img3["file_path"]))
    check("封面換成第 3 張（sort_order 0），其餘依序 1", [i["sort_order"] for i in imgs] == [0, 1])
    # 找出「這件商品」的卡片（首頁第一張是後刊登的 B 商品，不能直接拿第一張）
    card = re.search(rf'<img src="/static/([^"]+)" class="card-img-top(?:(?!item-card).)*?href="/items/{iid}"',
                     text(ca.get("/")), re.S)
    check("首頁卡片封面跟著換", card is not None and card.group(1) == img3["file_path"])

    r = edit(ca, iid, cover_image=str(img3["image_id"]), images=[upload(WEBP, "new.webp")])
    imgs = images_of(iid)
    check("新增 1 張：共 3 張，新圖排最後", len(imgs) == 3 and imgs[-1]["file_path"].endswith(".webp")
          and [i["sort_order"] for i in imgs] == [0, 1, 2] and on_disk(imgs[-1]["file_path"]))

    files_mid = uploads_snapshot(app)
    h = text(edit(ca, iid, images=[upload(PNG, f"{i}.png") for i in range(3)]))
    check("保留 3＋新增 3 = 6 張 → 擋下，沒有存任何檔", "圖片最多 5 張" in h and uploads_snapshot(app) == files_mid
          and len(images_of(iid)) == 3)
    all_ids = [str(i["image_id"]) for i in images_of(iid)]
    h = text(edit(ca, iid, delete_images=all_ids))
    check("全部刪除又沒新增 → 擋下", "至少要保留或上傳 1 張" in h and len(images_of(iid)) == 3)
    h = text(edit(ca, iid, price="abc", images=[upload(PNG, "x.png")]))
    check("其他欄位有錯 → 不存檔、不改資料", "請輸入整數價格" in h and uploads_snapshot(app) == files_mid)

    old_paths = [i["file_path"] for i in images_of(iid)]
    edit(ca, iid, delete_images=all_ids, images=[upload(JPG, "only.jpg")])
    imgs = images_of(iid)
    check("全部刪除＋新增 1 張 → 新圖成為唯一封面", len(imgs) == 1 and imgs[0]["sort_order"] == 0
          and imgs[0]["file_path"].endswith(".jpg") and not any(on_disk(p) for p in old_paths))

    # ---------- 新上傳的圖當封面 ----------
    kept = images_of(iid)[0]
    edit(ca, iid, cover_image="new1", images=[upload(PNG, "n1.png"), upload(GIF, "n2.gif")])
    imgs = images_of(iid)
    check("編輯時選新上傳的第 2 張當封面 → 新封面、保留的圖、其他新圖",
          [i["sort_order"] for i in imgs] == [0, 1, 2] and imgs[0]["file_path"].endswith(".gif")
          and imgs[1]["image_id"] == kept["image_id"] and imgs[2]["file_path"].endswith(".png"))
    h = text(edit(ca, iid, cover_image="new0", price="abc", images=[upload(PNG, "n3.png")]))
    check("選了新圖當封面但表單有錯 → 重新顯示時仍選著原本的封面",
          re.search(rf'value="{imgs[0]["image_id"]}"\s*checked', h) is not None and len(images_of(iid)) == 3)
    edit(ca, iid, cover_image=str(kept["image_id"]), delete_images=[str(imgs[0]["image_id"]), str(imgs[2]["image_id"])])
    check("換回原本的圖當封面", [i["image_id"] for i in images_of(iid)] == [kept["image_id"]])

    # ---------- 偽造別人的圖片編號 ----------
    edit(ca, iid, delete_images=str(other_img["image_id"]), cover_image=str(other_img["image_id"]),
         images=[upload(PNG, "y.png")])
    check("偽造刪除別人商品的圖片 → 無效，別人的圖還在",
          [i["image_id"] for i in images_of(other_iid)] == [other_img["image_id"]] and on_disk(other_img["file_path"]))
    check("偽造用別人的圖當封面 → 無效", all(i["image_id"] != other_img["image_id"] for i in images_of(iid)))

    # ---------- 狀態不是 available ----------
    run("UPDATE item SET status='reserved' WHERE item_id=%s", (iid,))
    r = ca.get(url)
    check("已被預約 → 不能開編輯頁（導回詳細頁並提示）", r.status_code == 302 and r.headers["Location"] == f"/items/{iid}")
    check("已被預約 → 詳細頁不顯示編輯按鈕", f'href="{url}"' not in text(ca.get(f"/items/{iid}")))
    run("UPDATE item SET status='available' WHERE item_id=%s", (iid,))

    # ---------- 競爭：開著編輯頁時，商品剛好被人下單 ----------
    # 模擬：通過一開始的檢查後、進入交易前，商品被改成 reserved
    import routes.items as items_mod
    original_save = items_mod.uploads.save_images

    def save_then_someone_orders(files, types):
        paths = original_save(files, types)
        run("UPDATE item SET status='reserved' WHERE item_id=%s", (iid,))
        return paths

    files_mid = uploads_snapshot(app)
    title_before = one("SELECT title FROM item WHERE item_id=%s", (iid,))["title"]
    items_mod.uploads.save_images = save_then_someone_orders
    try:
        r = edit(ca, iid, title="不該被存下的名稱", images=[upload(PNG, "z.png")])
    finally:
        items_mod.uploads.save_images = original_save
    check("交易中 FOR UPDATE 重新檢查，發現已被預約 → 不儲存",
          one("SELECT title FROM item WHERE item_id=%s", (iid,))["title"] == title_before)
    check("提示「狀態剛剛改變」，剛存的新圖檔被刪掉", "狀態剛剛改變" in text(ca.get(f"/items/{iid}"))
          and uploads_snapshot(app) == files_mid)
    run("UPDATE item SET status='available' WHERE item_id=%s", (iid,))

    # ---------- 資料庫寫到一半失敗 → 整筆 ROLLBACK ----------
    before_imgs = images_of(iid)
    with app.app_context():
        execute(f"""CREATE TRIGGER trg_test_fail BEFORE INSERT ON item_image FOR EACH ROW
                    BEGIN IF NEW.item_id = {int(iid)} THEN
                        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'test fail'; END IF; END""")
    files_mid = uploads_snapshot(app)
    try:
        edit(ca, iid, title="失敗時不該存下", delete_images=str(before_imgs[0]["image_id"]),
             images=[upload(GIF, "fail.gif")])
        crashed = False
    except Exception as e:
        crashed = "test fail" in str(e)
    check("新增圖片紀錄時資料庫出錯", crashed)
    check("ROLLBACK：名稱沒改、要刪的圖片紀錄還在",
          one("SELECT title FROM item WHERE item_id=%s", (iid,))["title"] == title_before
          and images_of(iid) == before_imgs)
    check("要刪的舊圖檔還在硬碟（COMMIT 前不刪），新圖檔已清掉",
          all(on_disk(i["file_path"]) for i in before_imgs) and uploads_snapshot(app) == files_mid)
finally:
    with app.app_context():
        execute("DROP TRIGGER IF EXISTS trg_test_fail")
        execute("DELETE FROM notification WHERE noti_id > %s", (max_noti,))
        execute("DELETE FROM item WHERE item_id > %s", (max_item,))
        for t in ("item", "item_image", "notification"):
            execute(f"ALTER TABLE {t} AUTO_INCREMENT = 1")
    uploads_cleanup(app, disk_before)
    print(f"\n已還原：商品 {one('SELECT COUNT(*) n FROM item')['n']} 件、圖片紀錄 "
          f"{one('SELECT COUNT(*) n FROM item_image')['n']} 筆、通知 {one('SELECT COUNT(*) n FROM notification')['n']} 則、"
          f"uploads 檔案 {len(uploads_snapshot(app) - {'.gitkeep'})} 個")

print(f"\n{sum(ok for _, ok in results)}/{len(results)} 通過")
