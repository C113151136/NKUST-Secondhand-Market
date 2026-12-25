"""會員：註冊、登入、登出，以及其他模組共用的登入檢查。"""
import functools
import hashlib
import hmac
import re
import time

import pymysql
from flask import (Blueprint, current_app, flash, g, redirect, render_template, request,
                   session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from db import execute, query

bp = Blueprint("auth", __name__, url_prefix="/auth")

PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 128  # 避免有人送超長密碼讓雜湊計算拖垮伺服器
NICKNAME_MAX_LENGTH = 30  # 對應 users.nickname VARCHAR(30)
EMAIL_MAX_LENGTH = 100    # 對應 users.email VARCHAR(100)
_DUMMY_HASH = generate_password_hash("dummy-password-for-timing")

# 登入失敗限制：同一個來源（IP）對同一個帳號，5 分鐘內輸錯 5 次就要先等一下，避免有人一直猜密碼。
# 只看帳號的話，別人故意輸錯就能把你鎖在外面；只看 IP 的話，共用學校 Wi-Fi 的人會互相影響，所以兩個一起看。
LOGIN_FAIL_LIMIT, LOGIN_FAIL_WINDOW_SECONDS = 5, 300
_login_failures = {}      # (信箱, IP) → [最近幾次輸錯的時間]


# ---------------------------------------------------------
# 共用：目前登入的使用者、登入檢查
# ---------------------------------------------------------
def password_stamp(password_hash):
    """密碼指紋：登入時存進 session，密碼一改指紋就不同，用舊密碼登入的 session 全部失效。
    session 的內容使用者自己看得到，所以不直接放密碼雜湊，而是用 SECRET_KEY 再算一次。"""
    key = current_app.config["SECRET_KEY"].encode()
    return hmac.new(key, password_hash.encode(), hashlib.sha256).hexdigest()


@bp.before_app_request
def load_current_user():
    """每個請求開始時，依 session 載入目前使用者到 g.user（未登入為 None）。
    帳號被停權或刪除、或登入之後密碼改過，立刻登出。"""
    g.user = None
    if request.endpoint == "static":  # CSS、圖片等靜態檔不需要查資料庫
        return
    user_id = session.get("user_id")
    if user_id is None:
        return
    user = query(
        "SELECT user_id, email, nickname, role, status, rating_avg, rating_count, password_hash "
        "FROM users WHERE user_id = %s",
        (user_id,),
        one=True,
    )
    if user is None or user["status"] != "active":
        session.clear()
        if user is not None:
            flash("你的帳號已被停權，已自動登出。", "error")
        return
    # pop：比對完就拿掉，密碼雜湊不留在 g.user 裡
    stamp = password_stamp(user.pop("password_hash"))
    if not hmac.compare_digest(session.get("password_stamp", ""), stamp):
        session.clear()
        flash("登入已失效（密碼可能已變更），請重新登入。", "warning")
        return
    g.user = user


def login_required(view):
    """裝飾器：需要登入才能使用的頁面，未登入時導向登入頁，登入後再回來。"""
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash("請先登入。", "warning")
            return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))
        return view(*args, **kwargs)
    return wrapped


def is_safe_next(target):
    """只允許站內相對路徑，避免 ?next=https://壞網站 這種「開放重新導向」攻擊。"""
    if not target or not target.startswith("/") or target.startswith("//") or "\\" in target:
        return False
    # 瀏覽器會忽略網址中的 Tab、換行，"/\t/evil.com" 會變成 "//evil.com"，所以一律擋掉空白與控制字元
    return not any(ch.isspace() or ord(ch) < 32 for ch in target)


# ---------------------------------------------------------
# 註冊
# ---------------------------------------------------------
def validate_register(email, nickname, password, password2):
    """檢查註冊表單，回傳 {欄位名稱: 錯誤訊息}；沒有錯誤時回傳空 dict。"""
    errors = {}
    domain = current_app.config["SCHOOL_EMAIL_DOMAIN"]

    # 信箱：本校網域，@ 前面只能是英數字與 . _ -
    if not email:
        errors["email"] = "請輸入學校信箱。"
    elif len(email) > EMAIL_MAX_LENGTH:
        errors["email"] = "信箱太長。"
    elif not re.fullmatch(r"[a-z0-9._-]+@" + re.escape(domain), email):
        errors["email"] = f"只接受本校信箱（@{domain}）。"

    if not nickname:
        errors["nickname"] = "請輸入暱稱。"
    elif len(nickname) > NICKNAME_MAX_LENGTH:
        errors["nickname"] = f"暱稱最多 {NICKNAME_MAX_LENGTH} 個字。"

    if len(password) < PASSWORD_MIN_LENGTH:
        errors["password"] = f"密碼至少 {PASSWORD_MIN_LENGTH} 個字元。"
    elif len(password) > PASSWORD_MAX_LENGTH:
        errors["password"] = f"密碼最多 {PASSWORD_MAX_LENGTH} 個字元。"
    elif password != password2:
        errors["password2"] = "兩次輸入的密碼不一致。"

    return errors


@bp.route("/register", methods=["GET", "POST"])
def register():
    if g.user:
        return redirect(url_for("items.index"))

    form = {"email": "", "nickname": ""}
    errors = {}

    if request.method == "POST":
        # 信箱統一轉小寫，避免 ABC@ 與 abc@ 被當成兩個帳號
        form["email"] = request.form.get("email", "").strip().lower()
        form["nickname"] = request.form.get("nickname", "").strip()
        password = request.form.get("password", "")
        password2 = request.form.get("password2", "")

        errors = validate_register(form["email"], form["nickname"], password, password2)

        if not errors and query("SELECT user_id FROM users WHERE email = %s", (form["email"],), one=True):
            errors["email"] = "這個信箱已經註冊過了。"

        if not errors:
            try:
                execute(
                    "INSERT INTO users (email, password_hash, nickname) VALUES (%s, %s, %s)",
                    (form["email"], generate_password_hash(password), form["nickname"]),
                )
            except pymysql.err.IntegrityError:
                # 兩人同時用同一個信箱註冊：上面的檢查都通過，但 UNIQUE 約束只會讓一個成功
                errors["email"] = "這個信箱已經註冊過了。"
            else:
                flash("註冊成功！請登入。", "success")
                return redirect(url_for("auth.login", email=form["email"]))

    return render_template("auth/register.html", form=form, errors=errors)


# ---------------------------------------------------------
# 登入、登出
# ---------------------------------------------------------
def recent_login_failures(key):
    """這個來源最近對這個帳號輸錯的時間；過期的順便清掉。"""
    now = time.monotonic()
    for k, times in list(_login_failures.items()):
        if now - times[-1] >= LOGIN_FAIL_WINDOW_SECONDS:
            _login_failures.pop(k, None)
    return [t for t in _login_failures.get(key, []) if now - t < LOGIN_FAIL_WINDOW_SECONDS]


@bp.route("/login", methods=["GET", "POST"])
def login():
    next_url = request.values.get("next", "")
    if not is_safe_next(next_url):
        next_url = ""

    if g.user:
        return redirect(next_url or url_for("items.index"))

    email = request.args.get("email", "").strip().lower()  # 註冊完帶過來的信箱
    error = None

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        key = (email[:EMAIL_MAX_LENGTH], request.remote_addr)
        failures = recent_login_failures(key)
        if len(failures) >= LOGIN_FAIL_LIMIT:
            error = f"密碼輸入錯誤太多次，請 {LOGIN_FAIL_WINDOW_SECONDS // 60} 分鐘後再試。"
            return render_template("auth/login.html", email=email, error=error, next_url=next_url), 429

        user = None
        if email and password and len(password) <= PASSWORD_MAX_LENGTH:
            user = query(
                "SELECT user_id, nickname, password_hash, status FROM users WHERE email = %s",
                (email,),
                one=True,
            )

        # 不分「沒有這個帳號」或「密碼錯」，避免被人用來探測哪些信箱有註冊；
        # 帳號不存在時也做一次雜湊比對，讓兩種情況花的時間差不多
        if user is None:
            check_password_hash(_DUMMY_HASH, password)
            error = "信箱或密碼錯誤。"
            _login_failures.setdefault(key, []).append(time.monotonic())
        elif not check_password_hash(user["password_hash"], password):
            error = "信箱或密碼錯誤。"
            _login_failures.setdefault(key, []).append(time.monotonic())
        elif user["status"] != "active":
            error = "這個帳號已被停權，如有疑問請聯絡管理員。"
        else:
            _login_failures.pop(key, None)
            session.clear()  # 清掉登入前的 session，避免 session fixation
            session["user_id"] = user["user_id"]
            session["password_stamp"] = password_stamp(user["password_hash"])
            flash(f"歡迎回來，{user['nickname']}！", "success")
            return redirect(next_url or url_for("items.index"))

    return render_template("auth/login.html", email=email, error=error, next_url=next_url)


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("已登出。", "info")
    return redirect(url_for("items.index"))
