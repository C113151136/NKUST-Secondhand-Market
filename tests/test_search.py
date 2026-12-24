import testenv  # noqa: F401  測試一律用獨立的測試資料庫（要排在載入 app、config 之前）
import os
import re
import sys
from urllib.parse import urlencode
sys.path.insert(0, sys.argv[1])
os.chdir(sys.argv[1])

from app import app
from db import query

app.config["TESTING"] = True
results = []
c = app.test_client()


def check(label, ok, detail=""):
    results.append((label, ok))
    print(("✅" if ok else "❌"), label, detail)


def text(r):
    return r.get_data(as_text=True)


def ids_on_page(h):
    return [int(x) for x in re.findall(r'href="/items/(\d+)"\s*class="stretched-link', h)]


def search_all(**params):
    """跑完所有分頁，回傳 (商品編號 list, 畫面上的總數)。"""
    ids, page = [], 1
    while True:
        r = c.get("/search?" + urlencode({**params, "page": page}))
        if r.status_code == 404:
            break
        h = text(r)
        if page == 1:
            total = int(re.search(r"共 (\d+) 件", h).group(1))
        ids += ids_on_page(h)
        if 'aria-label="下一頁"' not in h or re.search(r'page-item disabled">\s*<a class="page-link" href="#" aria-label="下一頁"', h):
            break
        page += 1
    return ids, total


with app.app_context():
    ALL = query("""SELECT item_id, title, description, price, category_id, campus_id, item_condition,
                          created_at FROM item WHERE status='available'""")
    NOT_AVAIL = {r["item_id"] for r in query("SELECT item_id FROM item WHERE status<>'available'")}


def newest(rows):
    return [r["item_id"] for r in sorted(rows, key=lambda r: (r["created_at"], r["item_id"]), reverse=True)]


def has_terms(r, terms):
    blob_t, blob_d = r["title"].lower(), r["description"].lower()
    return all(t.lower() in blob_t or t.lower() in blob_d for t in terms)


def expect(**f):
    rows = ALL
    if "q" in f:
        rows = [r for r in rows if has_terms(r, f["q"].split())]
    for k in ("category_id", "campus_id"):
        if k in f:
            rows = [r for r in rows if r[k] == f[k]]
    if "condition" in f:
        rows = [r for r in rows if r["item_condition"] == f["condition"]]
    if "min" in f:
        rows = [r for r in rows if r["price"] >= f["min"]]
    if "max" in f:
        rows = [r for r in rows if r["price"] <= f["max"]]
    return rows


# ---------- 基本 ----------
ids, total = search_all()
check("沒有條件 → 全部可購買商品，最新在前", ids == newest(ALL) and total == len(ALL), f"{total} 件")
check("不會出現非可購買（預約／售出／下架）的商品", not (set(ids) & NOT_AVAIL))
check("導覽列搜尋框送到 /search", 'action="/search"' in text(c.get("/")))

# ---------- 關鍵字（與 Python 逐筆比對的正確答案相同）----------
for kw in ["微積分", "電風扇", "iPad", "ipad", "Switch", "10000mAh", "fx-991", "LED 檯燈", "建工 面交", "延長線 小議可"]:
    ids, total = search_all(q=kw)
    exp = {r["item_id"] for r in expect(q=kw)}
    check(f"關鍵字「{kw}」", set(ids) == exp and total == len(exp), f"{total} 件")

for kw in ["燈", "書"]:
    ids, total = search_all(q=kw)
    exp = {r["item_id"] for r in expect(q=kw)}
    check(f"單一字「{kw}」改用 LIKE", set(ids) == exp, f"{total} 件")
ids, _ = search_all(q="燈 LED")
check("單字＋多字混合「燈 LED」", set(ids) == {r["item_id"] for r in expect(q="燈 LED")})

for kw, label in [("%", "百分比符號"), ("_", "底線"), ("' OR 1=1 --", "SQL 注入字串"), ('"', "只有雙引號"),
                  ("+微積分 -書", "全文檢索運算子"), ("\\", "反斜線")]:
    r = c.get("/search?" + urlencode({"q": kw}))
    h = text(r)
    n = int(re.search(r"共 (\d+) 件", h).group(1)) if r.status_code == 200 else -1
    exp = len(expect(q=kw.replace('"', ""))) if kw.replace('"', "").strip() else len(ALL)
    check(f"特殊輸入：{label} → 不出錯、結果正確", r.status_code == 200 and n == exp, f"{n} 件")

h = text(c.get("/search?q=" + "%3Cscript%3Ealert(1)%3C/script%3E"))
check("關鍵字中的 HTML 被跳脫", "<script>alert(1)</script>" not in h and "&lt;script&gt;" in h)
h = text(c.get("/search?" + urlencode({"q": "微" * 80})))
check("關鍵字超過 50 字會截斷", 'value="' + "微" * 50 + '"' in h and "微" * 51 not in h)
check("搜尋頁的導覽列保留關鍵字", 'name="q" placeholder="搜尋商品' in text(c.get("/search?q=iPad"))
      and re.search(r'aria-label="搜尋商品" maxlength="50"\s*value="iPad"', text(c.get("/search?q=iPad"))) is not None)

# ---------- 篩選 ----------
ids, _ = search_all(category=2)
check("分類：3C 電子", ids == newest(expect(category_id=2)), f"{len(ids)} 件")
ids, _ = search_all(campus=4)
check("校區：楠梓", ids == newest(expect(campus_id=4)), f"{len(ids)} 件")
ids, _ = search_all(condition="new")
check("狀況：全新", ids == newest(expect(condition="new")), f"{len(ids)} 件")
ids, _ = search_all(min_price=200, max_price=500)
check("價格 200–500", ids == newest(expect(min=200, max=500)), f"{len(ids)} 件")
ids2, _ = search_all(min_price=500, max_price=200)
check("最低價大於最高價會自動對調", ids2 == ids)
# 用一件真實商品的名稱、分類、校區、價格組條件，保證預期結果至少 1 件
pick = ALL[5]
kw = pick["title"].split()[0]
exp_rows = expect(q=kw, category_id=pick["category_id"], campus_id=pick["campus_id"], min=pick["price"])
ids, _ = search_all(q=kw, category=pick["category_id"], campus=pick["campus_id"], min_price=pick["price"])
check("關鍵字＋多個篩選同時使用（預期至少 1 件）",
      len(exp_rows) >= 1 and set(ids) == {r["item_id"] for r in exp_rows},
      f"「{kw}」+分類{pick['category_id']}+校區{pick['campus_id']}+${pick['price']} 以上 → {len(ids)} 件")
ids, _ = search_all(category="abc", campus="99", condition="broken", min_price="-5", max_price="1e3")
check("篩選值亂填 → 全部忽略", ids == newest(ALL))

h = text(c.get("/search?category=2&campus=4&condition=good&min_price=100&max_price=900&q=test"))
check("篩選表單保留目前條件", all(s in h for s in ['<option value="2" selected>', '<option value="4" selected>',
                                              '<option value="good" selected>', 'value="100"', 'value="900"']))

# ---------- 排序 ----------
ids, _ = search_all(sort="price_asc")
by_price = sorted(ALL, key=lambda r: (r["price"], -r["created_at"].timestamp(), -r["item_id"]))
check("價格低到高", ids == [r["item_id"] for r in by_price])
ids, _ = search_all(sort="price_desc")
check("價格高到低", [r["price"] for r in [next(x for x in ALL if x["item_id"] == i) for i in ids]]
      == sorted([r["price"] for r in ALL], reverse=True))
ids, _ = search_all(q="電風扇", sort="relevance")
check("有關鍵字時可依相關度排序（結果集合正確）", set(ids) == {r["item_id"] for r in expect(q="電風扇")})
h = text(c.get("/search"))
check("沒有關鍵字時不顯示「最相關」、預設最新", "最相關" not in h and '<option value="new" selected>' in h)
h = text(c.get("/search?sort=relevance"))
check("沒關鍵字卻指定最相關 → 改用最新", '<option value="new" selected>' in h)
h = text(c.get("/search?q=電風扇"))
check("有關鍵字時預設「最相關」", '<option value="relevance" selected>' in h)

# ---------- 分頁保留條件 ----------
assert len(expect(category_id=2)) > 20, "3C 電子要超過 20 件才有第 2 頁"
h = text(c.get("/search?category=2&sort=price_asc"))
link = re.search(r'href="(/search\?[^"]*page=2[^"]*)"', h)
check("分頁連結保留篩選與排序", link is not None and "category=2" in link.group(1) and "sort=price_asc" in link.group(1),
      link.group(1).replace("&amp;", "&") if link else "")
ids_p2 = ids_on_page(text(c.get(link.group(1).replace("&amp;", "&")))) if link else []
by_price_c2 = sorted(expect(category_id=2), key=lambda r: (r["price"], -r["created_at"].timestamp(), -r["item_id"]))
check("第 2 頁內容正確（3C 電子、價格低到高的第 21 件之後）", ids_p2 == [r["item_id"] for r in by_price_c2][20:40])

# 停用詞修正的驗證：iPad 拆成 ip/pa/ad 全含停用詞字母 a、i，修正前搜不到
# （測試資料中的 iPad 目前不是可購買，所以暫時新增一件）
from db import execute
with app.app_context():
    tmp_id = execute("""INSERT INTO item (seller_id, category_id, campus_id, title, description, price, item_condition)
                        VALUES (2, 2, 1, 'iPad Air 64G', '盒裝配件齊全', 9000, 'good')""")
try:
    for kw in ["iPad", "ipad", "Air", "iPad Air"]:
        ids, _ = search_all(q=kw)
        check(f"含停用詞字母的英文「{kw}」搜得到新商品", tmp_id in ids)
finally:
    with app.app_context():
        execute("DELETE FROM item WHERE item_id = %s", (tmp_id,))
        execute("ALTER TABLE item AUTO_INCREMENT = 1")
check("超過頁數 → 404", c.get("/search?q=微積分&page=5").status_code == 404)
check("沒有結果顯示提示", "找不到符合條件的商品" in text(c.get("/search?q=不存在的東西xyz")))

# ---------- 詳細頁麵包屑連到分類搜尋 ----------
any_item = ALL[0]
check("詳細頁的分類可點，連到該分類搜尋",
      f'href="/search?category={any_item["category_id"]}"' in text(c.get(f"/items/{any_item['item_id']}")))

print(f"\n{sum(ok for _, ok in results)}/{len(results)} 通過")
