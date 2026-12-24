"""CSRF 專屬測試：用「不會自動帶 token」的普通客戶端模擬攻擊。"""
import testenv  # noqa: F401  測試一律用獨立的測試資料庫（要排在載入 app、config 之前）
import os
import re
import sys
sys.path.insert(0, sys.argv[1])
os.chdir(sys.argv[1])

from app import app
from db import query, execute
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testlib import uploads_snapshot, uploads_cleanup
from testimages import PNG, upload

app.config["TESTING"] = True
results = []
MEMBER = "c113151001@nkust.edu.tw"
ITEM = {"title": "CSRF 測試商品", "description": "x", "price": "100",
        "item_condition": "good", "category_id": "1", "campus_id": "1"}


def item():
    """刊登表單內容（每次附一張新的圖）。"""
    return {**ITEM, "images": upload(PNG, "a.png")}


def check(label, ok, detail=""):
    results.append((label, ok))
    print(("✅" if ok else "❌"), label, detail)


def text(r):
    return r.get_data(as_text=True)


def token_in(html):
    m = re.search(r'name="csrf_token" value="([^"]+)"', html)
    return m.group(1) if m else None


def item_count():
    with app.app_context():
        return query("SELECT COUNT(*) n FROM item", one=True)["n"]


def logged_in(c):
    with c.session_transaction() as s:
        return "user_id" in s


before = item_count()
disk_before = uploads_snapshot(app)
max_item = None
with app.app_context():
    max_item = query("SELECT MAX(item_id) m FROM item", one=True)["m"]

try:
    c = app.test_client()

    # --- 每個表單都有 token ---
    for url, label in [("/auth/login", "登入"), ("/auth/register", "註冊")]:
        check(f"{label}頁表單含 token", token_in(text(c.get(url))) is not None)

    # --- 登入：沒 token / 錯 token 被擋，正確 token 可登入 ---
    r = c.post("/auth/login", data={"email": MEMBER, "password": "password123"})
    check("登入沒帶 token → 400，未登入", r.status_code == 400 and not logged_in(c) and "頁面已過期" in text(r))
    r = c.post("/auth/login", data={"email": MEMBER, "password": "password123", "csrf_token": "forged"})
    check("登入帶錯誤 token → 400", r.status_code == 400 and not logged_in(c))
    tok = token_in(text(c.get("/auth/login")))
    r = c.post("/auth/login", data={"email": MEMBER, "password": "password123", "csrf_token": tok})
    check("登入帶正確 token → 成功", r.status_code == 302 and logged_in(c))

    # --- 登入後 token 會換新（session.clear），舊 token 不能再用 ---
    with c.session_transaction() as s:
        new_tok = s.get("_csrf_token")
    h = text(c.get("/items/new"))
    page_tok = token_in(h)
    check("登入後換了新 token（舊的失效）", page_tok is not None and page_tok != tok, f"{tok[:6]}… → {page_tok[:6]}…")
    check("刊登頁、導覽列登出表單都有 token", h.count('name="csrf_token"') == 2)

    # --- 模擬攻擊：已登入的使用者被惡意網站送出刊登表單 ---
    r = c.post("/items/new", data=item())
    check("跨站偽造刊登（無 token）→ 400，沒有新增商品", r.status_code == 400 and item_count() == before)
    r = c.post("/items/new", data={**item(), "csrf_token": tok})
    check("用登入前的舊 token → 400", r.status_code == 400 and item_count() == before)
    other = app.test_client()
    other_tok = token_in(text(other.get("/auth/login")))
    r = c.post("/items/new", data={**item(), "csrf_token": other_tok})
    check("用別人 session 的 token → 400", r.status_code == 400 and item_count() == before)
    r = c.post("/items/new", data={**item(), "csrf_token": ""})
    check("token 空字串 → 400", r.status_code == 400)

    # --- 正常從本站表單送出 ---
    r = c.post("/items/new", data={**item(), "csrf_token": page_tok})
    check("帶正確 token 刊登 → 成功", r.status_code == 302 and item_count() == before + 1)
    r = c.post("/items/new", data={**item(), "csrf_token": page_tok})
    check("同一個 token 可重複使用（多分頁、上一頁都能用）", r.status_code == 302 and item_count() == before + 2)
    r = c.post("/items/new", data=item(), headers={"X-CSRFToken": page_tok})
    check("用 X-CSRFToken 標頭也可以（給之後的 JavaScript 用）", r.status_code == 302)

    # --- 登出也受保護 ---
    r = c.post("/auth/logout")
    check("跨站偽造登出（無 token）→ 400，仍登入", r.status_code == 400 and logged_in(c))
    r = c.post("/auth/logout", data={"csrf_token": page_tok})
    check("帶 token 登出 → 成功", r.status_code == 302 and not logged_in(c))

    # --- GET 不受影響 ---
    check("GET 請求不需要 token", c.get("/").status_code == 200 and c.get("/items/1").status_code == 200)
    check("token 只出現在隱藏欄位，網址上沒有", "csrf_token=" not in text(c.get("/")))
finally:
    with app.app_context():
        execute("DELETE FROM item WHERE item_id > %s", (max_item,))
        execute("ALTER TABLE item AUTO_INCREMENT = 1")
        execute("ALTER TABLE item_image AUTO_INCREMENT = 1")
    uploads_cleanup(app, disk_before)
    print(f"\n已還原：商品數 {item_count()}（測試前 {before}），uploads 新增檔案已刪除")

print(f"\n{sum(ok for _, ok in results)}/{len(results)} 通過")
