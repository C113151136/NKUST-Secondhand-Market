import testenv  # noqa: F401  測試一律用獨立的測試資料庫（要排在載入 app、config 之前）
import sys
sys.path.insert(0, sys.argv[1])
import os
os.chdir(sys.argv[1])

from werkzeug.security import check_password_hash
from app import app
from db import query, execute

app.config["TESTING"] = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testlib import use_csrf_client
use_csrf_client(app)
c = app.test_client()
results = []
NEW = "zz_test_user@nkust.edu.tw"


def post(**data):
    base = {"email": NEW, "nickname": "測試", "password": "abcd1234", "password2": "abcd1234"}
    base.update(data)
    return c.post("/auth/register", data=base)


def check(label, ok, detail=""):
    results.append((label, ok))
    print(("✅" if ok else "❌"), label, detail)


def user_count():
    with app.app_context():
        return query("SELECT COUNT(*) AS n FROM users", one=True)["n"]


before = user_count()
try:
    r = c.get("/auth/register")
    html = r.get_data(as_text=True)
    check("註冊頁可開啟", r.status_code == 200 and "註冊會員" in html, f"HTTP {r.status_code}")
    check("首頁導覽列有註冊連結", 'href="/auth/register"' in c.get("/").get_data(as_text=True))

    cases = [
        ("非學校信箱被擋", dict(email="abc@gmail.com"), "只接受本校信箱"),
        ("假冒網域被擋（nkust.edu.tw.evil.com）", dict(email="a@nkust.edu.tw.evil.com"), "只接受本校信箱"),
        ("信箱空白被擋", dict(email=""), "請輸入學校信箱"),
        ("暱稱空白被擋", dict(nickname="   "), "請輸入暱稱"),
        ("暱稱超過 30 字被擋", dict(nickname="字" * 31), "最多 30 個字"),
        ("密碼太短被擋", dict(password="abc", password2="abc"), "至少 8 個字元"),
        ("兩次密碼不同被擋", dict(password2="abcd9999"), "兩次輸入的密碼不一致"),
        ("已註冊信箱被擋", dict(email="c113151001@nkust.edu.tw"), "已經註冊過了"),
        ("已註冊信箱（大寫）也被擋", dict(email="C113151001@NKUST.EDU.TW"), "已經註冊過了"),
    ]
    for label, data, expect in cases:
        r = post(**data)
        html = r.get_data(as_text=True)
        check(label, r.status_code == 200 and expect in html)
    check("錯誤時沒有新增任何帳號", user_count() == before)

    r = post(password="x" * 129, password2="x" * 129)
    check("密碼超過 128 字被擋", "最多 128 個字元" in r.get_data(as_text=True))
    r = post(nickname="")
    check("出錯時保留已填的信箱", f'value="{NEW}"' in r.get_data(as_text=True))

    r = post(email="  ZZ_Test_User@NKUST.edu.tw ", nickname="<b>小明</b>")
    check("正確資料註冊成功並導到登入頁", r.status_code == 302 and r.headers["Location"].startswith("/auth/login"))
    html = c.get("/").get_data(as_text=True)
    check("首頁顯示註冊成功訊息", "註冊成功" in html)
    with app.app_context():
        u = query("SELECT * FROM users WHERE email = %s", (NEW,), one=True)
    check("信箱存成小寫、去除空白", u is not None and u["email"] == NEW)
    check("密碼沒有存明文，且雜湊可驗證",
          u["password_hash"] != "abcd1234" and check_password_hash(u["password_hash"], "abcd1234"),
          u["password_hash"][:20] + "...")
    check("預設角色 member、狀態 active", u["role"] == "member" and u["status"] == "active")

    r = post(email="ZZ_TEST_USER@nkust.edu.tw")
    check("同一信箱不能註冊第二次", "已經註冊過了" in r.get_data(as_text=True))

    r = post(email="bad", nickname="保留的暱稱")
    html = r.get_data(as_text=True)
    check("出錯時保留已填的暱稱、不回填密碼",
          'value="保留的暱稱"' in html and "abcd1234" not in html)
    r = post(email="bad2@x.com", nickname='"><script>alert(1)</script>')
    check("暱稱中的 HTML 會被跳脫（防 XSS）", "<script>alert(1)</script>" not in r.get_data(as_text=True))
finally:
    with app.app_context():
        execute("DELETE FROM users WHERE email = %s", (NEW,))
        execute("ALTER TABLE users AUTO_INCREMENT = 1")
    print(f"\n已刪除測試帳號，使用者數：{user_count()}（測試前 {before}）")

print(f"\n{sum(ok for _, ok in results)}/{len(results)} 通過")
