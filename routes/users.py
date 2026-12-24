"""會員個人頁、帳號設定（修改暱稱、修改密碼）。"""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from db import execute, query
from routes.auth import NICKNAME_MAX_LENGTH, PASSWORD_MAX_LENGTH, PASSWORD_MIN_LENGTH, login_required

bp = Blueprint("users", __name__)

PROFILE_ITEMS_LIMIT = 24
PROFILE_REVIEWS_LIMIT = 30


@bp.route("/users/<int:user_id>")
def profile(user_id):
    user = query(
        """SELECT user_id, nickname, rating_avg, rating_count, role, status, created_at
             FROM users WHERE user_id = %s""",
        (user_id,),
        one=True,
    )
    if user is None:
        abort(404)
    is_admin = g.user is not None and g.user["role"] == "admin"
    if user["status"] != "active" and not is_admin:   # 停權者的個人頁只有管理員看得到
        abort(404)

    # 成交統計：當賣家（透過 item.seller_id）與當買家各完成幾筆
    stats = query(
        """SELECT
             (SELECT COUNT(*) FROM orders o JOIN item i ON i.item_id = o.item_id
               WHERE i.seller_id = %s AND o.status = 'completed') AS sold,
             (SELECT COUNT(*) FROM orders WHERE buyer_id = %s AND status = 'completed') AS bought,
             (SELECT COUNT(*) FROM item WHERE seller_id = %s AND status = 'available') AS on_sale""",
        (user_id, user_id, user_id),
        one=True,
    )
    # 各星等的評價數（GROUP BY），畫成長條
    dist_rows = query(
        "SELECT score, COUNT(*) AS n FROM review WHERE reviewee_id = %s GROUP BY score",
        (user_id,),
    )
    dist = {s: 0 for s in range(5, 0, -1)}
    for r in dist_rows:
        dist[r["score"]] = r["n"]

    items = query(
        """SELECT item_id, title, price, item_condition, campus_name, created_at,
                  seller_nickname, seller_rating, seller_rating_count, cover_path, favorite_count,
                  book_isbn, book_list_price
             FROM v_item_card
            WHERE seller_id = %s AND status = 'available'
            ORDER BY created_at DESC, item_id DESC
            LIMIT %s""",
        (user_id, PROFILE_ITEMS_LIMIT),
    )
    # 收到的評價：評價者是這筆訂單的買家 → 「買家評價」（被評者是賣家），反之亦然
    reviews = query(
        """SELECT r.score, r.comment, r.reviewer_id, u.nickname AS reviewer_nickname,
                  u.status AS reviewer_status, i.title, o.created_at,
                  (r.reviewer_id = o.buyer_id) AS from_buyer
             FROM review r
             JOIN users  u ON u.user_id  = r.reviewer_id
             JOIN orders o ON o.order_id = r.order_id
             JOIN item   i ON i.item_id  = o.item_id
            WHERE r.reviewee_id = %s
            ORDER BY r.review_id DESC
            LIMIT %s""",
        (user_id, PROFILE_REVIEWS_LIMIT),
    )
    return render_template("users/profile.html", user=user, stats=stats, dist=dist, items=items,
                           reviews=reviews, is_me=g.user is not None and g.user["user_id"] == user_id)


@bp.route("/settings", methods=["GET", "POST"])
@login_required
def settings():
    """兩個表單共用一個網址，用隱藏欄位 form 分辨。"""
    errors = {}
    me = g.user["user_id"]
    if request.method == "POST":
        which = request.form.get("form")
        if which == "nickname":
            nickname = request.form.get("nickname", "").strip()
            if not nickname:
                errors["nickname"] = "請輸入暱稱。"
            elif len(nickname) > NICKNAME_MAX_LENGTH:
                errors["nickname"] = f"暱稱最多 {NICKNAME_MAX_LENGTH} 個字。"
            else:
                execute("UPDATE users SET nickname = %s WHERE user_id = %s", (nickname, me))
                flash("暱稱已更新。", "success")
                return redirect(url_for("users.settings"))
        elif which == "password":
            current = request.form.get("current_password", "")
            new = request.form.get("new_password", "")
            new2 = request.form.get("new_password2", "")
            row = query("SELECT password_hash FROM users WHERE user_id = %s", (me,), one=True)
            if not check_password_hash(row["password_hash"], current[:PASSWORD_MAX_LENGTH]):
                errors["current_password"] = "目前的密碼不正確。"
            elif not PASSWORD_MIN_LENGTH <= len(new) <= PASSWORD_MAX_LENGTH:
                errors["new_password"] = f"新密碼需要 {PASSWORD_MIN_LENGTH}–{PASSWORD_MAX_LENGTH} 個字元。"
            elif new != new2:
                errors["new_password2"] = "兩次輸入的新密碼不一樣。"
            else:
                execute("UPDATE users SET password_hash = %s WHERE user_id = %s",
                        (generate_password_hash(new), me))
                # 登出這個瀏覽器；其他裝置的登入會因為密碼指紋不符而失效（見 auth.load_current_user）
                session.clear()
                flash("密碼已更新，請用新密碼重新登入。", "success")
                return redirect(url_for("auth.login", email=g.user["email"]))
        else:
            abort(400)
    return render_template("users/settings.html", errors=errors, form=request.form,
                           nickname_max=NICKNAME_MAX_LENGTH, password_min=PASSWORD_MIN_LENGTH,
                           password_max=PASSWORD_MAX_LENGTH)
