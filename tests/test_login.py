import testenv  # noqa: F401  測試一律用獨立的測試資料庫（要排在載入 app、config 之前）
import os
import sys
sys.path.insert(0, sys.argv[1])
os.chdir(sys.argv[1])

from app import app
from db import query, execute
from routes.auth import login_required

app.config["TESTING"] = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testlib import use_csrf_client
use_csrf_client(app)


@app.route("/__test_protected")
@login_required
def protected():
    return "SECRET-PAGE"


results = []


def check(label, ok, detail=""):
    results.append((label, ok))
    print(("✅" if ok else "❌"), label, detail)


def text(r):
    return r.get_data(as_text=True)


def login(c, email, pw="password123", **extra):
    return c.post("/auth/login", data={"email": email, "password": pw, **extra})


MEMBER = "c113151001@nkust.edu.tw"
BANNED = "c113151030@nkust.edu.tw"
VICTIM = "c113151029@nkust.edu.tw"

with app.app_context():
    member_nick = query("SELECT nickname FROM users WHERE email=%s", (MEMBER,), one=True)["nickname"]
    victim_id = query("SELECT user_id FROM users WHERE email=%s", (VICTIM,), one=True)["user_id"]

try:
    c = app.test_client()
    r = c.get("/auth/login")
    check("登入頁可開啟", r.status_code == 200 and "登入" in text(r))
    nav = text(c.get("/"))
    check("未登入時導覽列顯示登入／註冊", 'href="/auth/login"' in nav and 'href="/auth/register"' in nav)

    check("密碼錯誤被擋", "信箱或密碼錯誤" in text(login(c, MEMBER, "wrongpass")))
    check("不存在的帳號被擋（訊息相同）", "信箱或密碼錯誤" in text(login(c, "nobody@nkust.edu.tw")))
    check("空白欄位被擋", "信箱或密碼錯誤" in text(login(c, "", "")))
    r = login(c, BANNED)
    check("停權帳號不能登入", "已被停權" in text(r))
    with c.session_transaction() as s:
        check("失敗後 session 沒有登入", "user_id" not in s)

    r = login(c, MEMBER.upper())
    check("登入成功（信箱大寫也可）並導回首頁", r.status_code == 302 and r.headers["Location"] == "/")
    nav = text(c.get("/"))
    check("導覽列顯示暱稱與登出", member_nick in nav and 'action="/auth/logout"' in nav, member_nick)
    check("已登入再開登入頁會導回首頁", c.get("/auth/login").status_code == 302)
    check("已登入再開註冊頁會導回首頁", c.get("/auth/register").status_code == 302)

    check("登出只接受 POST（GET 不行）", c.get("/auth/logout").status_code == 405)
    r = c.post("/auth/logout")
    with c.session_transaction() as s:
        check("登出後 session 清空", r.status_code == 302 and "user_id" not in s)
    check("登出後導覽列回到登入／註冊", 'href="/auth/login"' in text(c.get("/")))

    # 歡迎訊息：登入後跟著轉址一起看
    r = c.post("/auth/login", data={"email": MEMBER, "password": "password123"}, follow_redirects=True)
    check("登入後首頁出現歡迎訊息", f"歡迎回來，{member_nick}" in text(r))
    c.post("/auth/logout")

    # login_required 與 next
    r = c.get("/__test_protected?x=1")
    loc = r.headers.get("Location", "")
    check("未登入開受保護頁面會導向登入頁", r.status_code == 302 and loc.startswith("/auth/login?next="), loc)
    r = login(c, MEMBER, next="/__test_protected?x=1")
    check("登入後回到原本要去的頁面", r.headers.get("Location") == "/__test_protected?x=1")
    check("登入後可以看受保護頁面", "SECRET-PAGE" in text(c.get("/__test_protected")))
    c.post("/auth/logout")

    import time
    t0 = time.perf_counter(); login(c, "nobody@nkust.edu.tw"); t_none = time.perf_counter() - t0
    t0 = time.perf_counter(); login(c, MEMBER, "wrongpass"); t_wrong = time.perf_counter() - t0
    check("帳號不存在與密碼錯誤的回應時間相近", t_none > t_wrong * 0.5, f"{t_none*1000:.0f}ms vs {t_wrong*1000:.0f}ms")

    for bad in ["//evil.com", "https://evil.com", "/\\evil.com", "javascript:alert(1)", "/\t/evil.com", "/\n/evil.com"]:
        r = login(c, MEMBER, next=bad)
        check(f"擋下外部轉址 next={bad}", r.headers.get("Location") == "/")
        c.post("/auth/logout")

    # 登入失敗限制：同一個 IP 對同一個帳號輸錯 5 次就要等
    from routes import auth

    def login_from(addr, email, pw):
        return c.post("/auth/login", data={"email": email, "password": pw}, environ_overrides={"REMOTE_ADDR": addr})

    codes = [login_from("10.0.0.1", MEMBER, "wrongpass").status_code for _ in range(auth.LOGIN_FAIL_LIMIT)]
    check("前 5 次輸錯只顯示密碼錯誤", codes == [200] * auth.LOGIN_FAIL_LIMIT, codes)
    r = login_from("10.0.0.1", MEMBER, "password123")
    check("之後連正確密碼也要等", r.status_code == 429 and "錯誤太多次" in text(r))
    r = login_from("10.0.0.1", VICTIM, "password123")
    check("同一個 IP 登入別的帳號不受影響（共用 Wi-Fi）", r.status_code == 302)
    c.post("/auth/logout")
    r = login_from("10.0.0.2", MEMBER, "password123")
    check("別的 IP 登入同一個帳號不受影響", r.status_code == 302)
    c.post("/auth/logout")
    key = (MEMBER, "10.0.0.1")
    auth._login_failures[key] = [t - auth.LOGIN_FAIL_WINDOW_SECONDS for t in auth._login_failures[key]]
    r = login_from("10.0.0.1", MEMBER, "password123")
    check("過了 5 分鐘就能再登入，紀錄也清掉", r.status_code == 302 and key not in auth._login_failures)
    c.post("/auth/logout")

    # 註冊 → 導到登入頁並帶入信箱
    NEW = "zz_login_test@nkust.edu.tw"
    r = c.post("/auth/register", data={"email": NEW, "nickname": "測", "password": "abcd1234", "password2": "abcd1234"})
    check("註冊成功後導到登入頁", r.headers.get("Location", "").startswith("/auth/login?email="))
    r = c.get(r.headers["Location"])
    check("登入頁已帶入剛註冊的信箱", f'value="{NEW}"' in text(r) and "註冊成功" in text(r))
    check("新帳號可以登入", login(c, NEW, "abcd1234").status_code == 302)
    c.post("/auth/logout")

    # 登入中被停權 → 下一個請求自動登出
    c2 = app.test_client()
    login(c2, VICTIM)
    with app.app_context():
        execute("UPDATE users SET status='banned' WHERE user_id=%s", (victim_id,))
    r = c2.get("/")
    with c2.session_transaction() as s:
        check("登入中被停權，下一個請求就自動登出", "user_id" not in s and "已被停權" in text(r))

    # session cookie 設定
    c3 = app.test_client()
    r = login(c3, MEMBER)
    cookie = r.headers.get("Set-Cookie", "")
    check("session cookie 有 HttpOnly 與 SameSite=Lax", "HttpOnly" in cookie and "SameSite=Lax" in cookie)
finally:
    with app.app_context():
        execute("UPDATE users SET status='active' WHERE user_id=%s", (victim_id,))
        execute("DELETE FROM users WHERE email=%s", ("zz_login_test@nkust.edu.tw",))
        execute("ALTER TABLE users AUTO_INCREMENT = 1")
        n = query("SELECT COUNT(*) n, SUM(status='banned') b FROM users", one=True)
    print(f"\n已還原：使用者 {n['n']} 人，停權 {n['b']} 人")

print(f"\n{sum(ok for _, ok in results)}/{len(results)} 通過")
