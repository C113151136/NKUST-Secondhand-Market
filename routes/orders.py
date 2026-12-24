"""交易：下單、我的訂單、賣家接受／拒絕、取消、雙方確認完成、互評。"""
import re

import pymysql
from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, url_for

from db import call_proc, execute, get_db, query
from routes.auth import login_required

bp = Blueprint("orders", __name__, url_prefix="/orders")

# orders.status 代碼 → (Bootstrap 顏色, 畫面文字)
ORDER_STATUS = {
    "pending": ("warning", "待賣家確認"),
    "accepted": ("primary", "已接受・待面交"),
    "completed": ("success", "已完成"),
    "rejected": ("secondary", "賣家已拒絕"),
    "cancelled": ("secondary", "已取消"),
}
ACTIVE_STATUSES = ("pending", "accepted")

# sp_place_order 回傳的結果代碼 → (提示類型, 訊息)
PLACE_ORDER_MESSAGES = {
    "OK": ("success", "預約成功！已通知賣家，請等待賣家確認後再約面交。"),
    "NOT_AVAILABLE": ("warning", "手慢了！這件商品剛剛已被其他人預約。"),
    "OWN_ITEM": ("warning", "不能購買自己的商品。"),
    "SELLER_BANNED": ("warning", "賣家帳號已被停權，無法購買這件商品。"),
    "USER_BANNED": ("error", "你的帳號已被停權，無法下單。"),
}


@bp.app_context_processor
def inject_order_status():
    return {"order_status": ORDER_STATUS}


NOTIFICATION_MAX_LENGTH = 255  # 對應 notification.content VARCHAR(255)


def notify(user_id, content, type_="order"):
    """新增一則通知；內容含商品名稱、地點等使用者輸入，太長時截斷（不讓 INSERT 失敗）。"""
    if len(content) > NOTIFICATION_MAX_LENGTH:
        content = content[:NOTIFICATION_MAX_LENGTH - 1] + "…"
    execute("INSERT INTO notification (user_id, type, content) VALUES (%s, %s, %s)",
            (user_id, type_, content))


# ---------------------------------------------------------
# 下單
# ---------------------------------------------------------
@bp.route("/place/<int:item_id>", methods=["POST"])
@login_required
def place(item_id):
    """按「我要買」：交給預存程序 sp_place_order 在交易中鎖定商品並建立訂單。"""
    lock_seconds = current_app.config["ORDER_LOCK_DEMO_SECONDS"]
    row = call_proc("sp_place_order", (item_id, g.user["user_id"], lock_seconds))
    result = row["result"]

    if result == "NOT_FOUND":
        abort(404)

    if result == "NOT_AVAILABLE" and query(
        """SELECT 1 FROM orders
            WHERE item_id = %s AND buyer_id = %s AND status IN ('pending', 'accepted')""",
        (item_id, g.user["user_id"]),
        one=True,
    ):
        # 其實是自己已經預約了（例如開著舊分頁又按一次）
        flash("你已經預約過這件商品了，請等待賣家確認。", "info")
        return redirect(url_for("items.detail", item_id=item_id))

    if result == "OK":
        item = query("SELECT title, seller_id FROM item WHERE item_id = %s", (item_id,), one=True)
        notify(item["seller_id"],
               f"{g.user['nickname']} 想買你的「{item['title']}」（訂單 #{row['order_id']}），請盡快確認。")

    category, message = PLACE_ORDER_MESSAGES[result]
    flash(message, category)
    return redirect(url_for("items.detail", item_id=item_id))


# ---------------------------------------------------------
# 我的訂單（我買的／我賣的）
# ---------------------------------------------------------
@bp.route("/my")
@login_required
def my_orders():
    tab = request.args.get("tab", "buying")
    if tab not in ("buying", "selling"):
        tab = "buying"
    me = g.user["user_id"]

    # 「我買的」對方是賣家；「我賣的」對方是買家（訂單不存賣家，透過 item.seller_id 找）
    if tab == "buying":
        sql = """SELECT o.order_id, o.status, o.final_price, o.created_at, o.meet_time, o.meet_place,
                        o.buyer_confirmed, o.seller_confirmed,
                        v.item_id, v.title, v.cover_path, v.seller_nickname AS other_nickname, v.seller_id AS other_id,
                        mr.score AS my_score, mr.comment AS my_comment,
                        tr.score AS their_score, tr.comment AS their_comment
                   FROM orders o JOIN v_item_card v ON v.item_id = o.item_id
                   LEFT JOIN review mr ON mr.order_id = o.order_id AND mr.reviewer_id = %s
                   LEFT JOIN review tr ON tr.order_id = o.order_id AND tr.reviewee_id = %s
                  WHERE o.buyer_id = %s"""
    else:
        sql = """SELECT o.order_id, o.status, o.final_price, o.created_at, o.meet_time, o.meet_place,
                        o.buyer_confirmed, o.seller_confirmed,
                        v.item_id, v.title, v.cover_path, b.nickname AS other_nickname, o.buyer_id AS other_id,
                        mr.score AS my_score, mr.comment AS my_comment,
                        tr.score AS their_score, tr.comment AS their_comment
                   FROM orders o
                   JOIN v_item_card v ON v.item_id = o.item_id
                   JOIN users b ON b.user_id = o.buyer_id
                   LEFT JOIN review mr ON mr.order_id = o.order_id AND mr.reviewer_id = %s
                   LEFT JOIN review tr ON tr.order_id = o.order_id AND tr.reviewee_id = %s
                  WHERE v.seller_id = %s"""
    # 進行中的排前面，其餘依時間新到舊
    sql += " ORDER BY (o.status IN ('pending', 'accepted')) DESC, o.created_at DESC, o.order_id DESC"
    orders = query(sql, (me, me, me))

    # 兩個分頁上顯示「進行中」筆數
    counts = query(
        """SELECT
             (SELECT COUNT(*) FROM orders WHERE buyer_id = %s AND status IN ('pending', 'accepted')) AS buying,
             (SELECT COUNT(*) FROM orders o JOIN item i ON i.item_id = o.item_id
               WHERE i.seller_id = %s AND o.status IN ('pending', 'accepted')) AS selling""",
        (me, me),
        one=True,
    )
    return render_template("orders/my_orders.html", orders=orders, tab=tab, counts=counts)


# ---------------------------------------------------------
# 賣家接受／拒絕
# ---------------------------------------------------------
def seller_decide(order_id, new_status):
    """賣家把 pending 訂單改成 accepted 或 rejected。

    交易中用 SELECT ... FOR UPDATE OF o 鎖住訂單列，確認「是賣家本人」且「仍是 pending」才更新，
    避免與買家同時取消、或在兩個分頁連按接受／拒絕而互相覆蓋。
    改成 rejected 時，觸發程序 trg_orders_status_sync 會自動把商品改回 available。
    回傳訂單資料（給通知用）；不能改時回傳 None 並 flash 原因。
    """
    conn = get_db()
    with conn.cursor() as cur:
        cur.execute(
            """SELECT o.order_id, o.status, o.buyer_id, i.seller_id, i.title
                 FROM orders o JOIN item i ON i.item_id = o.item_id
                WHERE o.order_id = %s
                  FOR UPDATE OF o""",
            (order_id,),
        )
        order = cur.fetchone()
        if order is None:
            conn.rollback()
            abort(404)
        if order["seller_id"] != g.user["user_id"]:
            conn.rollback()
            abort(403)
        if order["status"] != "pending":
            conn.rollback()
            flash(f"這筆訂單目前是「{ORDER_STATUS[order['status']][1]}」，不能再接受或拒絕。", "warning")
            return None
        cur.execute("UPDATE orders SET status = %s WHERE order_id = %s", (new_status, order_id))
    conn.commit()
    return order


@bp.route("/<int:order_id>/accept", methods=["POST"])
@login_required
def accept(order_id):
    order = seller_decide(order_id, "accepted")
    if order:
        notify(order["buyer_id"],
               f"賣家接受了你的訂單 #{order_id}「{order['title']}」，請透過站內訊息約面交時間與地點。")
        flash(f"已接受訂單 #{order_id}，請和買家約面交。", "success")
    return redirect(url_for("orders.my_orders", tab="selling"))


@bp.route("/<int:order_id>/reject", methods=["POST"])
@login_required
def reject(order_id):
    order = seller_decide(order_id, "rejected")
    if order:
        notify(order["buyer_id"], f"賣家婉拒了你的訂單 #{order_id}「{order['title']}」。")
        flash(f"已拒絕訂單 #{order_id}，商品已重新開放購買。", "info")
    return redirect(url_for("orders.my_orders", tab="selling"))


# ---------------------------------------------------------
# 取消訂單
# ---------------------------------------------------------
def tab_for(order):
    """操作完回到「我買的」或「我賣的」。"""
    return "buying" if order["buyer_id"] == g.user["user_id"] else "selling"


@bp.route("/<int:order_id>/cancel", methods=["POST"])
@login_required
def cancel(order_id):
    """取消訂單。

    - 買家：pending、accepted 都可以取消
    - 賣家：只能取消 accepted（pending 請用「拒絕」）
    - 自己已按過「面交完成」就不能再取消（已經表示交易完成了）
    交易中鎖住訂單列再檢查，避免和對方的接受／確認同時發生而互相覆蓋。
    改成 cancelled 後，觸發程序 trg_orders_status_sync 會把商品改回 available。
    """
    me = g.user["user_id"]
    conn = get_db()
    with conn.cursor() as cur:
        cur.execute(
            """SELECT o.order_id, o.status, o.buyer_id, o.buyer_confirmed, o.seller_confirmed,
                      i.seller_id, i.title
                 FROM orders o JOIN item i ON i.item_id = o.item_id
                WHERE o.order_id = %s
                  FOR UPDATE OF o""",
            (order_id,),
        )
        order = cur.fetchone()
        if order is None:
            conn.rollback()
            abort(404)
        is_buyer = order["buyer_id"] == me
        if not is_buyer and order["seller_id"] != me:
            conn.rollback()
            abort(403)

        error = None
        if order["status"] not in ACTIVE_STATUSES:
            error = f"這筆訂單目前是「{ORDER_STATUS[order['status']][1]}」，不能取消。"
        elif not is_buyer and order["status"] == "pending":
            error = "待確認的訂單請用「拒絕」。"
        elif order["buyer_confirmed" if is_buyer else "seller_confirmed"]:
            error = "你已經按過「面交完成」，不能再取消。"
        if error:
            conn.rollback()
            flash(error, "warning")
            return redirect(url_for("orders.my_orders", tab=tab_for(order)))

        cur.execute("UPDATE orders SET status = 'cancelled' WHERE order_id = %s", (order_id,))
    conn.commit()

    who = "買家" if is_buyer else "賣家"
    notify(order["seller_id"] if is_buyer else order["buyer_id"],
           f"{who}取消了訂單 #{order_id}「{order['title']}」。")
    flash(f"已取消訂單 #{order_id}，商品已重新開放購買。", "info")
    return redirect(url_for("orders.my_orders", tab=tab_for(order)))


# ---------------------------------------------------------
# 面交完成（雙方各按一次）
# ---------------------------------------------------------
# sp_confirm_order 回傳的結果代碼 → (提示類型, 訊息)
CONFIRM_MESSAGES = {
    "CONFIRMED": ("success", "已記錄你的確認，等待對方也按「面交完成」。"),
    "COMPLETED": ("success", "雙方都確認了，交易完成！"),
    "ALREADY": ("info", "你已經確認過了，等待對方確認。"),
    "BAD_STATUS": ("warning", "這筆訂單目前不是「已接受」狀態，不能確認完成。"),
}


@bp.route("/<int:order_id>/confirm", methods=["POST"])
@login_required
def confirm(order_id):
    """按「面交完成」：交給預存程序 sp_confirm_order 在交易中記錄，雙方都確認時訂單 completed。"""
    me = g.user["user_id"]
    result = call_proc("sp_confirm_order", (order_id, me))["result"]
    if result == "NOT_FOUND":
        abort(404)
    if result == "NOT_PARTY":
        abort(403)

    order = query(
        """SELECT o.buyer_id, i.seller_id, i.title
             FROM orders o JOIN item i ON i.item_id = o.item_id
            WHERE o.order_id = %s""",
        (order_id,),
        one=True,
    )
    other = order["seller_id"] if order["buyer_id"] == me else order["buyer_id"]
    if result == "CONFIRMED":
        notify(other, f"{g.user['nickname']} 已確認訂單 #{order_id}「{order['title']}」面交完成，"
                      "請你也到「我的訂單」確認。")
    elif result == "COMPLETED":
        notify(other, f"訂單 #{order_id}「{order['title']}」雙方都已確認，交易完成！")

    category, message = CONFIRM_MESSAGES[result]
    flash(message, category)
    return redirect(url_for("orders.my_orders", tab=tab_for(order)))


# ---------------------------------------------------------
# 互評（訂單完成後，雙方各評對方一次）
# ---------------------------------------------------------
REVIEW_COMMENT_MAX = 500


@bp.route("/<int:order_id>/review", methods=["POST"])
@login_required
def review(order_id):
    """給交易對象 1–5 星與留言。

    - 只有 completed 訂單的買賣雙方可以評，每人每筆訂單只能評一次（UNIQUE(order_id, reviewer_id) 把關）
    - 新增後由觸發程序 trg_review_after_insert 重新計算被評者的 rating_avg、rating_count
    - 先 SELECT ... FOR UPDATE 鎖住被評者的 users 列：兩人同時評同一個人時排隊進行，
      避免觸發程序同時重算平均而互相等待（死結）
    """
    me = g.user["user_id"]
    order = query(
        """SELECT o.order_id, o.status, o.buyer_id, i.seller_id, i.title
             FROM orders o JOIN item i ON i.item_id = o.item_id
            WHERE o.order_id = %s""",
        (order_id,),
        one=True,
    )
    if order is None:
        abort(404)
    if me not in (order["buyer_id"], order["seller_id"]):
        abort(403)
    back = redirect(url_for("orders.my_orders", tab=tab_for(order)))

    score = request.form.get("score", "")
    comment = request.form.get("comment", "").strip()
    if order["status"] != "completed":
        flash("訂單完成後才能評價。", "warning")
        return back
    if not re.fullmatch(r"[1-5]", score):
        flash("請選擇 1 到 5 顆星。", "warning")
        return back
    if len(comment) > REVIEW_COMMENT_MAX:
        flash(f"留言最多 {REVIEW_COMMENT_MAX} 字。", "warning")
        return back

    reviewee = order["seller_id"] if me == order["buyer_id"] else order["buyer_id"]
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT user_id FROM users WHERE user_id = %s FOR UPDATE", (reviewee,))
            cur.execute(
                """INSERT INTO review (order_id, reviewer_id, reviewee_id, score, comment)
                   VALUES (%s, %s, %s, %s, %s)""",
                (order_id, me, reviewee, int(score), comment or None),
            )
        conn.commit()
    except pymysql.err.IntegrityError as e:
        conn.rollback()
        if e.args[0] != 1062:  # 只有「重複評價」（違反 UNIQUE）是預期中的，其他錯誤照常拋出
            raise
        flash("你已經評價過這筆訂單了。", "info")
        return back

    notify(reviewee, f"{g.user['nickname']} 給了你 {score} 星評價（訂單 #{order_id}「{order['title']}」）。",
           "review")
    flash("感謝你的評價！", "success")
    return back
