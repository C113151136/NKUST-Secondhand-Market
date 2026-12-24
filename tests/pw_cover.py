"""瀏覽器實測：刊登與編輯商品時，自己選哪一張圖當封面。

用法：.venv\\Scripts\\python tests\\pw_cover.py <專案根目錄>
"""
import testenv  # noqa: F401  測試一律用獨立的測試資料庫（要排在載入 app、config 之前）
import os
import re
import sys

sys.path.insert(0, sys.argv[1]); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pwlib import BASE, browser, login, new_page, server, shot
from app import app
from db import execute, query
from testlib import uploads_cleanup, uploads_snapshot

STATIC = os.path.dirname(app.config["UPLOAD_FOLDER"])
errors, results = [], []
ITEM_PAGE = re.compile(r"/items/\d+$")      # 商品頁的網址（送出成功後會到這裡）


def photo(name):
    return os.path.join(sys.argv[1], "sql", "seed_images", name + ".jpg")


def content(path):
    with open(path, "rb") as f:
        return f.read()


def one(sql, a=()):
    with app.app_context():
        return query(sql, a, one=True)


def saved(item_id):
    """這件商品存下來的圖依序是哪幾張範例照片（比對檔案內容）。"""
    names = {content(photo(n)): n for n in ("fan", "guitar", "helmet", "mouse")}
    with app.app_context():
        rows = query("SELECT file_path FROM item_image WHERE item_id = %s ORDER BY sort_order", (item_id,))
    return [names[content(os.path.join(STATIC, r["file_path"]))] for r in rows]


def check(label, ok, d=""):
    results.append(bool(ok))
    print("✅" if ok else "❌", label, d)


max_item = one("SELECT MAX(item_id) m FROM item")["m"]
disk_before = uploads_snapshot(app)
CHECKED = "[...document.querySelectorAll('input[name=cover_image]:checked')].map(r => r.value)"

try:
    with server(), browser() as b:
        pg = new_page(b, errors)
        login(pg, "c113151001@nkust.edu.tw")

        # ---------- 刊登 ----------
        pg.goto(BASE + "/items/new")
        pg.fill("#title", "封面測試"); pg.fill("#price", "100"); pg.fill("#description", "測試")
        pg.select_option("#item_condition", "good"); pg.select_option("#category_id", index=2); pg.select_option("#campus_id", index=1)
        pg.set_input_files("#images", [photo("fan"), photo("guitar"), photo("helmet")])
        check("選完圖片：預設第 1 張是封面", pg.evaluate(CHECKED) == ["new0"], pg.evaluate(CHECKED))
        pg.click("#imagePreview img >> nth=2")
        check("點第 3 張圖片 → 換成封面（只有一張）", pg.evaluate(CHECKED) == ["new2"], pg.evaluate(CHECKED))
        pg.locator("#imagePreview").scroll_into_view_if_needed(); pg.wait_for_timeout(300)
        print(shot(pg, "cover_new"))
        pg.set_input_files("#images", [photo("fan"), photo("guitar")])
        check("重新選圖片 → 回到預設第 1 張", pg.evaluate(CHECKED) == ["new0"], pg.evaluate(CHECKED))
        pg.click("#imagePreview img >> nth=1")
        pg.click("form[enctype] button[type=submit]"); pg.wait_for_url(ITEM_PAGE, timeout=10000)
        item_id = one("SELECT MAX(item_id) m FROM item")["m"]
        check("刊登後封面是選的那張", item_id > max_item and saved(item_id) == ["guitar", "fan"], saved(item_id))

        # ---------- 編輯 ----------
        pg.goto(BASE + f"/items/{item_id}/edit")
        original = pg.evaluate(CHECKED)
        pg.set_input_files("#images", [photo("helmet"), photo("mouse")])
        check("編輯頁新增圖片：封面不會自己跑掉", len(original) == 1 and pg.evaluate(CHECKED) == original, original)
        pg.click("#imagePreview img >> nth=1")
        check("改選新上傳的圖當封面，原本的封面會取消", pg.evaluate(CHECKED) == ["new1"], pg.evaluate(CHECKED))
        pg.locator("#imagePreview").scroll_into_view_if_needed(); pg.wait_for_timeout(300)
        print(shot(pg, "cover_edit"))
        pg.click("form[enctype] button[type=submit]"); pg.wait_for_url(ITEM_PAGE, timeout=10000)
        check("儲存後新圖是封面，其他圖都還在", saved(item_id) == ["mouse", "guitar", "fan", "helmet"], saved(item_id))
        pg.goto(BASE + f"/items/{item_id}/edit")
        pg.click(".cover-option img >> nth=2"); pg.click("form[enctype] button[type=submit]")
        pg.wait_for_url(ITEM_PAGE, timeout=10000)
        check("編輯頁點目前的圖片也能換封面", saved(item_id) == ["fan", "mouse", "guitar", "helmet"], saved(item_id))

        m = new_page(b, errors, 390, 844)
        login(m, "c113151001@nkust.edu.tw"); m.goto(BASE + "/items/new")
        m.set_input_files("#images", [photo(n) for n in ("fan", "guitar", "helmet", "mouse")])
        m.locator("#imagePreview").scroll_into_view_if_needed(); m.wait_for_timeout(300)
        check("手機版不會橫向捲動", m.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
        print(shot(m, "cover_mobile", full=False))
finally:
    with app.app_context():
        execute("DELETE FROM item WHERE item_id > %s", (max_item,))
        execute("ALTER TABLE item AUTO_INCREMENT = 1")
    uploads_cleanup(app, disk_before)

check("沒有 JS 錯誤或伺服器錯誤", not errors, str(errors[:3]))
print(f"\n{sum(results)}/{len(results)} 通過")
