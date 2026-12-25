"""管理後台：統計儀表板、檢舉處理、會員停權／解除、下架商品。"""
import functools

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from db import get_db, query
from routes.auth import is_safe_next, login_required
from routes.items import escape_like
from routes.orders import notify

bp = Blueprint("admin", __name__, url_prefix="/admin")

USERS_PER_PAGE = 50
ADMIN_REASON_MAX_LENGTH = 100


def admin_required(view):
    """需要登入，且 users.role = 'admin'；一般會員 403。"""
    @functools.wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if g.user["role"] != "admin":
            abort(403)
        return view(*args, **kwargs)
    return wrapped


@bp.app_context_processor
def inject_pending_reports():
    """導覽列「管理後台」旁顯示待處理檢舉數（只有管理員會查）。"""
    if not getattr(g, "user", None) or g.user["role"] != "admin":
        return {}
    n = query("SELECT COUNT(*) AS n FROM report WHERE status = 'pending'", one=True)["n"]
    return {"pending_reports": n}


# ---------------------------------------------------------
# 共用：停權、下架（都在同一個交易裡完成，並取消相關的進行中訂單）
# ---------------------------------------------------------
def cancel_active_orders(cur, where_sql, params, reason):
    """把符合條件的進行中訂單改成 cancelled（觸發程序會把商品改回 available），並通知買賣雙方。

    where_sql 只能是程式裡寫死的條件字串，值一律走 params。回傳要發的通知 [(user_id, 內容)]。
    """
    cur.execute(
        f"""SELECT o.order_id, o.buyer_id, i.seller_id, i.title
              FROM orders o JOIN item i ON i.item_id = o.item_id
             WHERE o.status IN ('pending', 'accepted') AND ({where_sql})
               FOR UPDATE OF o""",
        params,
    )
    orders = cur.fetchall()
    notes = []
    for o in orders:
        cur.execute("UPDATE orders SET status = 'cancelled' WHERE order_id = %s", (o["order_id"],))
        text = f"訂單 #{o['order_id']}「{o['title']}」已被系統取消：{reason}"
        notes += [(o["buyer_id"], text), (o["seller_id"], text)]
    return notes


def remove_item(cur, item_id, reason):
    """管理員下架商品：取消進行中訂單 → 商品改 removed → 這件商品的待處理檢舉全部結案。

    removed_by_admin 記成 TRUE，賣家就不能自己重新上架。賣家搶先自己下架的商品也要記，
    否則被檢舉後先下架、等檢舉結案再重新上架，就能躲過處理。"""
    cur.execute(
        """SELECT i.item_id, i.title, i.status, i.removed_by_admin, i.seller_id
             FROM item i WHERE i.item_id = %s FOR UPDATE""",
        (item_id,),
    )
    item = cur.fetchone()
    if item is None:
        abort(404)
    notes = cancel_active_orders(cur, "o.item_id = %s", (item_id,), "商品已被管理員下架")
    already = item["status"] == "removed" and item["removed_by_admin"]
    if not already:
        cur.execute("UPDATE item SET status = 'removed', removed_by_admin = TRUE WHERE item_id = %s", (item_id,))
        notes.append((item["seller_id"], f"你的商品「{item['title']}」已被管理員下架。原因：{reason}"))
    cur.execute("UPDATE report SET status = 'resolved' WHERE item_id = %s AND status = 'pending'", (item_id,))
    return item, already, notes


def ban_user(cur, user_id):
    """停權：鎖住會員列 → 改 banned → 取消此會員當買家或賣家的進行中訂單。
    被停權者下一次發出請求時，load_current_user 會自動登出；其商品在首頁、搜尋、詳細頁都看不到。"""
    cur.execute("SELECT user_id, nickname, role, status FROM users WHERE user_id = %s FOR UPDATE", (user_id,))
    user = cur.fetchone()
    if user is None:
        abort(404)
    if user["role"] == "admin":
        return user, "不能停權管理員帳號。", []
    if user["status"] == "banned":
        return user, "這個帳號已經是停權狀態。", []
    cur.execute("UPDATE users SET status = 'banned' WHERE user_id = %s", (user_id,))
    notes = cancel_active_orders(cur, "o.buyer_id = %s OR i.seller_id = %s", (user_id, user_id),
                                 "對方帳號已被停權")
    # 不通知被停權者本人（已經無法登入）
    notes = [(uid, text) for uid, text in notes if uid != user_id]
    return user, None, notes


def send_notes(notes, type_="admin"):
    for uid, text in notes:
        notify(uid, text, type_)


# ---------------------------------------------------------
# 統計儀表板
# ---------------------------------------------------------
@bp.route("/")
@admin_required
def dashboard():
    totals = query(
        """SELECT
             (SELECT COUNT(*) FROM users WHERE status = 'active')                AS users_active,
             (SELECT COUNT(*) FROM users WHERE status = 'banned')                AS users_banned,
             (SELECT COUNT(*) FROM item  WHERE status = 'available')             AS items_available,
             (SELECT COUNT(*) FROM item)                                         AS items_total,
             (SELECT COUNT(*) FROM orders WHERE status = 'completed')            AS orders_completed,
             (SELECT COUNT(*) FROM orders WHERE status IN ('pending', 'accepted')) AS orders_active,
             (SELECT COALESCE(SUM(final_price), 0) FROM orders WHERE status = 'completed') AS amount,
             (SELECT COUNT(*) FROM report WHERE status = 'pending')              AS reports_pending""",
        one=True,
    )
    # 各分類成交量（GROUP BY；LEFT JOIN 讓沒有成交的分類也顯示 0）
    by_category = query(
        """SELECT c.name,
                  COUNT(o.order_id)              AS sold,
                  COALESCE(SUM(o.final_price), 0) AS amount,
                  ROUND(AVG(o.final_price))      AS avg_price
             FROM category c
             LEFT JOIN item   i ON i.category_id = c.category_id
             LEFT JOIN orders o ON o.item_id = i.item_id AND o.status = 'completed'
            GROUP BY c.category_id, c.name
            ORDER BY sold DESC, c.category_id"""
    )
    # 每月成交數與累計（視窗函數 SUM() OVER 算累計）；SQL 裡的百分比符號要寫兩個，因為 PyMySQL 用它當參數符號
    by_month = query(
        """SELECT month, n, amount,
                  SUM(n) OVER (ORDER BY month) AS running_total
             FROM (SELECT DATE_FORMAT(created_at, '%%Y-%%m') AS month,
                          COUNT(*) AS n, SUM(final_price) AS amount
                     FROM orders
                    WHERE status = 'completed'
                    GROUP BY month) t
            ORDER BY month"""
    )
    # 各分類收藏數前 3 名的可購買商品（視窗函數 ROW_NUMBER() OVER (PARTITION BY ...)；
    # 同收藏數時較新上架的排前面，每個分類剛好 3 件）
    hot_items = query(
        """SELECT category_name, item_id, title, price, favorite_count, rk
             FROM (SELECT v.category_name, v.category_id, v.item_id, v.title, v.price, v.favorite_count,
                          ROW_NUMBER() OVER (PARTITION BY v.category_id
                                             ORDER BY v.favorite_count DESC, v.created_at DESC, v.item_id DESC) AS rk
                     FROM v_item_card v
                    WHERE v.status = 'available' AND v.seller_status = 'active' AND v.favorite_count > 0) t
            WHERE rk <= 3
            ORDER BY category_id, rk, item_id"""
    )
    # 成交筆數前 5 名的賣家（RANK：同分同名次，下一名會跳號，例如 1、1、3）
    top_sellers = query(
        """SELECT user_id, nickname, sold, rating_avg, rating_count, rk
             FROM (SELECT u.user_id, u.nickname, u.rating_avg, u.rating_count, COUNT(*) AS sold,
                          RANK() OVER (ORDER BY COUNT(*) DESC) AS rk
                     FROM orders o
                     JOIN item  i ON i.item_id = o.item_id
                     JOIN users u ON u.user_id = i.seller_id
                    WHERE o.status = 'completed'
                    GROUP BY u.user_id, u.nickname, u.rating_avg, u.rating_count) t
            WHERE rk <= 5
            ORDER BY rk, user_id"""
    )
    # 各校區可購買商品數
    by_campus = query(
        """SELECT cp.name, COUNT(v.item_id) AS n
             FROM campus cp
             LEFT JOIN v_item_card v
                    ON v.campus_id = cp.campus_id AND v.status = 'available' AND v.seller_status = 'active'
            GROUP BY cp.campus_id, cp.name
            ORDER BY n DESC, cp.campus_id"""
    )
    return render_template("admin/dashboard.html", totals=totals, by_category=by_category,
                           by_month=by_month, hot_items=hot_items, top_sellers=top_sellers,
                           by_campus=by_campus)


# ---------------------------------------------------------
# 檢舉
# ---------------------------------------------------------
@bp.route("/reports")
@admin_required
def reports():
    status = request.args.get("status", "pending")
    if status not in ("pending", "resolved"):
        status = "pending"
    rows = query(
        """SELECT r.report_id, r.reason, r.status, r.item_id,
                  i.title, i.status AS item_status, i.seller_id,
                  s.nickname AS seller_nickname, s.status AS seller_status,
                  rp.user_id AS reporter_id, rp.nickname AS reporter_nickname,
                  COUNT(*) OVER (PARTITION BY r.item_id) AS same_item_reports
             FROM report r
             JOIN item  i  ON i.item_id  = r.item_id
             JOIN users s  ON s.user_id  = i.seller_id
             JOIN users rp ON rp.user_id = r.reporter_id
            WHERE r.status = %s
            ORDER BY r.report_id DESC""",
        (status,),
    )
    counts = query(
        "SELECT status, COUNT(*) AS n FROM report GROUP BY status",
    )
    counts = {r["status"]: r["n"] for r in counts}
    return render_template("admin/reports.html", rows=rows, status=status, counts=counts)


@bp.route("/reports/<int:report_id>/resolve", methods=["POST"])
@admin_required
def resolve_report(report_id):
    """處理檢舉：dismiss（不成立）、remove_item（下架商品）、ban_seller（停權賣家並下架）。"""
    action = request.form.get("action")
    if action not in ("dismiss", "remove_item", "ban_seller"):
        abort(400)
    conn = get_db()
    notes = []
    with conn.cursor() as cur:
        cur.execute(
            """SELECT r.report_id, r.status, r.item_id, r.reporter_id, i.title, i.seller_id
                 FROM report r JOIN item i ON i.item_id = r.item_id
                WHERE r.report_id = %s FOR UPDATE OF r""",
            (report_id,),
        )
        rp = cur.fetchone()
        if rp is None:
            conn.rollback()
            abort(404)
        if rp["status"] != "pending":
            conn.rollback()
            flash(f"檢舉 #{report_id} 已經處理過了。", "info")
            return redirect(url_for("admin.reports"))

        if action == "dismiss":
            cur.execute("UPDATE report SET status = 'resolved' WHERE report_id = %s", (report_id,))
            message = f"檢舉 #{report_id} 已標為不成立。"
            result = "經管理員確認，檢舉不成立"
        else:
            if action == "ban_seller":
                user, error, ban_notes = ban_user(cur, rp["seller_id"])
                if error:
                    conn.rollback()
                    flash(error, "warning")
                    return redirect(url_for("admin.reports"))
                notes += ban_notes
            _, _, remove_notes = remove_item(cur, rp["item_id"], "違反站規（檢舉成立）")
            notes += remove_notes
            message = (f"已停權賣家並下架「{rp['title']}」。" if action == "ban_seller"
                       else f"已下架「{rp['title']}」。")
            result = "檢舉成立，商品已下架"
    conn.commit()

    notes.append((rp["reporter_id"], f"你對「{rp['title']}」的檢舉已處理：{result}。感謝你的回報！"))
    send_notes(notes)
    flash(message, "success")
    return redirect(url_for("admin.reports"))


# ---------------------------------------------------------
# 下架商品（從商品詳細頁）
# ---------------------------------------------------------
@bp.route("/items/<int:item_id>/remove", methods=["POST"])
@admin_required
def admin_remove_item(item_id):
    reason = request.form.get("reason", "").strip()[:ADMIN_REASON_MAX_LENGTH] or "違反站規"
    conn = get_db()
    with conn.cursor() as cur:
        item, already, notes = remove_item(cur, item_id, reason)
    conn.commit()
    send_notes(notes)
    flash("這件商品本來就是下架狀態。" if already else f"已下架「{item['title']}」並通知賣家。",
          "info" if already else "success")
    return redirect(url_for("items.detail", item_id=item_id))


# ---------------------------------------------------------
# 會員管理
# ---------------------------------------------------------
@bp.route("/users")
@admin_required
def users():
    q = request.args.get("q", "").strip()[:50]
    status = request.args.get("status", "")
    where, params = ["1 = 1"], []
    if q:
        where.append("(u.email LIKE %s OR u.nickname LIKE %s)")
        pattern = f"%{escape_like(q)}%"
        params += [pattern, pattern]
    if status in ("active", "banned"):
        where.append("u.status = %s")
        params.append(status)
    rows = query(
        f"""SELECT u.user_id, u.email, u.nickname, u.role, u.status, u.rating_avg, u.rating_count, u.created_at,
                   (SELECT COUNT(*) FROM item i WHERE i.seller_id = u.user_id AND i.status = 'available') AS on_sale,
                   (SELECT COUNT(*) FROM report r JOIN item i ON i.item_id = r.item_id
                     WHERE i.seller_id = u.user_id) AS reported
              FROM users u
             WHERE {" AND ".join(where)}
             ORDER BY u.user_id
             LIMIT %s""",
        params + [USERS_PER_PAGE],
    )
    return render_template("admin/users.html", rows=rows, q=q, status=status, limit=USERS_PER_PAGE)


@bp.route("/users/<int:user_id>/ban", methods=["POST"])
@admin_required
def ban(user_id):
    back = request.form.get("next", "")
    back = back if is_safe_next(back) else url_for("admin.users")
    if user_id == g.user["user_id"]:
        flash("不能停權自己。", "warning")
        return redirect(back)
    conn = get_db()
    with conn.cursor() as cur:
        user, error, notes = ban_user(cur, user_id)
    if error:
        conn.rollback()
        flash(error, "warning")
        return redirect(back)
    conn.commit()
    send_notes(notes)
    flash(f"已停權「{user['nickname']}」，該會員的商品已從首頁與搜尋隱藏，進行中的訂單已取消。", "success")
    return redirect(back)


@bp.route("/users/<int:user_id>/unban", methods=["POST"])
@admin_required
def unban(user_id):
    back = request.form.get("next", "")
    back = back if is_safe_next(back) else url_for("admin.users")
    conn = get_db()
    with conn.cursor() as cur:
        changed = cur.execute("UPDATE users SET status = 'active' WHERE user_id = %s AND status = 'banned'",
                              (user_id,))
    conn.commit()
    if changed:
        notify(user_id, "你的帳號已解除停權，歡迎回來。", "admin")
        flash("已解除停權，該會員的商品會重新出現在首頁與搜尋。", "success")
    else:
        flash("這個帳號不是停權狀態。", "info")
    return redirect(back)
