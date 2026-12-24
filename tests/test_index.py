import testenv  # noqa: F401  測試一律用獨立的測試資料庫（要排在載入 app、config 之前）
import html as htmllib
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
use_csrf_client(app)
c = app.test_client()
results = []


def check(label, ok, detail=""):
    results.append((label, ok))
    print(("✅" if ok else "❌"), label, detail)


def get(url):
    r = c.get(url)
    return r, r.get_data(as_text=True)


def cards(page_html):
    """從 HTML 取出每張卡片的 (標題, 價格)。"""
    # 卡片標題現在包在 stretched-link 連結裡
    titles = [htmllib.unescape(t) for t in
              re.findall(r'class="stretched-link text-reset text-decoration-none">(.*?)</a>', page_html, re.S)]
    prices = [int(p.replace(",", "")) for p in re.findall(r'text-danger mb-1">\$([\d,]+)</div>', page_html)]
    return list(zip(titles, prices))


with app.app_context():
    expected = [(r["title"], r["price"]) for r in query(
        "SELECT i.title, i.price FROM item i JOIN users u ON u.user_id = i.seller_id "
        "WHERE i.status='available' AND u.status='active' ORDER BY i.created_at DESC, i.item_id DESC")]
    newest = query("SELECT i.item_id, i.title FROM item i JOIN users u ON u.user_id = i.seller_id "
                   "WHERE i.status='available' AND u.status='active' "
                   "ORDER BY i.created_at DESC, i.item_id DESC LIMIT 1", one=True)
    # 範例商品現在都有封面：先把最新商品原本的圖暫時移開，測完原樣放回
    orig_imgs = query("SELECT image_id, file_path, sort_order FROM item_image WHERE item_id=%s",
                      (newest["item_id"],))
total = len(expected)
print(f"資料庫中可購買商品 {total} 件\n")

try:
    with app.app_context():
        execute("DELETE FROM item_image WHERE item_id=%s", (newest["item_id"],))
        page1_ids = [r["item_id"] for r in query(
            "SELECT i.item_id FROM item i JOIN users u ON u.user_id = i.seller_id "
            "WHERE i.status='available' AND u.status='active' ORDER BY i.created_at DESC, i.item_id DESC LIMIT 20")]
        no_img = query("SELECT COUNT(*) n FROM item i WHERE i.item_id IN (" + ",".join(map(str, page1_ids)) + ") "
                       "AND NOT EXISTS (SELECT 1 FROM item_image im WHERE im.item_id = i.item_id)", one=True)["n"]
    r, h = get("/")
    check("首頁可開啟", r.status_code == 200)
    check("第 1 頁 20 張卡片", len(cards(h)) == 20, str(len(cards(h))))
    check("顯示總數", f"共 {total} 件商品" in h)

    all_cards = []
    for p in range(1, 7):
        all_cards += cards(get(f"/?page={p}")[1])
    check("6 頁合起來剛好是全部可購買商品、順序是最新在前", all_cards == expected,
          f"{len(all_cards)} 張")
    check("第 6 頁 8 張", len(cards(get("/?page=6")[1])) == total - 100)
    check("超過頁數回 404", get("/?page=7")[0].status_code == 404)
    for bad in ["abc", "0", "-3"]:
        r, h = get(f"/?page={bad}")
        check(f"page={bad} 當作第 1 頁", r.status_code == 200 and cards(h) == expected[:20])

    _, h = get("/")
    check("第 1 頁顯示主視覺、第 2 頁不顯示", "校園二手，好物流轉" in h and "校園二手，好物流轉" not in get("/?page=2")[1])
    check("分頁列有第 2 頁與下一頁連結", 'href="/?page=2"' in h and 'aria-label="下一頁"' in h)
    check("第 1 頁的「上一頁」是停用的", re.search(r'page-item disabled">\s*<a class="page-link" href="#" aria-label="上一頁"', h) is not None)
    _, h = get("/?page=3&foo=bar")
    check("分頁連結保留其他網址參數", "foo=bar" in h and "page=4" in h)

    big = [t for t in expected if t[1] >= 1000]
    _, h = get("/")
    check("價格有千分位", any(f"${p:,}" in "".join(get(f'/?page={i}')[1] for i in range(1, 7)) for _, p in big[:1]),
          f"例如 ${big[0][1]:,}")
    check("沒有圖片時顯示佔位圖（張數與資料庫相符）", h.count("item-cover-empty") == no_img and no_img >= 1, f"{no_img} 張")
    check("有評價的賣家顯示星等", "bi-star-fill" in h)

    # 暫時加一張封面圖、把最新商品標題改成 HTML，測完還原
    with app.app_context():
        img_id = execute("INSERT INTO item_image (item_id, file_path, sort_order) VALUES (%s, %s, 0)",
                         (newest["item_id"], "uploads/test_cover.jpg"))
        execute("UPDATE item SET title=%s WHERE item_id=%s", ("<script>alert(1)</script>", newest["item_id"]))
    _, h = get("/")
    check("有圖片時顯示 <img>（封面）", 'src="/static/uploads/test_cover.jpg"' in h)
    check("標題中的 HTML 被跳脫", "<script>alert(1)</script>" not in h and "&lt;script&gt;" in h)
finally:
    with app.app_context():
        execute("DELETE FROM item_image WHERE item_id=%s", (newest["item_id"],))
        for im in orig_imgs:   # 原本的封面原樣放回（同一個 image_id）
            execute("INSERT INTO item_image (image_id, item_id, file_path, sort_order) VALUES (%s, %s, %s, %s)",
                    (im["image_id"], newest["item_id"], im["file_path"], im["sort_order"]))
        execute("ALTER TABLE item_image AUTO_INCREMENT = 1")
        execute("UPDATE item SET title=%s WHERE item_id=%s", (newest["title"], newest["item_id"]))
        restored = query("SELECT title FROM item WHERE item_id=%s", (newest["item_id"],), one=True)["title"]
        imgs = query("SELECT COUNT(*) n FROM item_image", one=True)["n"]
    print(f"\n已還原：商品 #{newest['item_id']} 標題「{restored}」，item_image {imgs} 筆")

print(f"\n{sum(ok for _, ok in results)}/{len(results)} 通過")
