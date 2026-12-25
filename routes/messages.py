"""站內訊息（買家 ↔ 賣家，一件商品一位買家一個對話）與通知。"""
import math
from datetime import datetime, timedelta

from flask import (Blueprint, abort, flash, g, jsonify, redirect, render_template, request,
                   url_for)

from db import execute, get_db, query
from routes.auth import login_required
from routes.orders import notify

bp = Blueprint("messages", __name__)

MESSAGE_MAX_LENGTH = 1000
MEET_PLACE_MAX_LENGTH = 100     # 對應 orders.meet_place VARCHAR(100)
MEET_MAX_DAYS_AHEAD = 60
NOTIFICATIONS_PER_PAGE = 30

# notification.type → (圖示, 點了要去的頁面)
NOTIFICATION_TYPES = {
    "order": ("bi-receipt", "orders.my_orders"),
    "review": ("bi-star", "orders.my_orders"),
    "price_drop": ("bi-tag", "items.my_favorites"),
    "report": ("bi-flag", "admin.reports"),
    "admin": ("bi-shield-exclamation", None),
}


def unread_counts(me, open_conv=0):
    """me 有幾則未讀通知 noti、未讀訊息 msg；open_conv 是正打開著的對話，不算進去。"""
    return query(
        """SELECT
             (SELECT COUNT(*) FROM notification WHERE user_id = %s AND is_read = FALSE) AS noti,
             (SELECT COUNT(*)
                FROM message m
                JOIN conversation c ON c.conv_id = m.conv_id
                JOIN item i ON i.item_id = c.item_id
               WHERE (c.buyer_id = %s OR i.seller_id = %s)
                 AND m.sender_id <> %s AND m.is_read = FALSE AND m.conv_id <> %s) AS msg""",
        (me, me, me, me, open_conv),
        one=True,
    )


@bp.app_context_processor
def inject_unread_counts():
    """導覽列的未讀數字：通知、訊息。"""
    if not getattr(g, "user", None):
        return {}
    row = unread_counts(g.user["user_id"])
    return {"unread_noti": row["noti"], "unread_msg": row["msg"]}


@bp.route("/unread")
def unread():
    """導覽列的 JavaScript 每 5 秒來問一次未讀數字（見 base.html）。
    不用 login_required：沒登入時回 401 讓前端停止詢問，而不是導向登入頁、留下「請先登入」的訊息。
    open＝正打開著的對話：那裡的新訊息聊天室會自己顯示並標成已讀，數字不必閃一下。"""
    if g.user is None:
        return jsonify(error="login"), 401
    return jsonify(unread_counts(g.user["user_id"], request.args.get("open", 0, type=int)))


# ---------------------------------------------------------
# 通知
# ---------------------------------------------------------
@bp.route("/notifications")
@login_required
def notifications():
    """通知列表；看過的頁面上的通知標為已讀（畫面上仍會標示哪些是這次新看到的）。"""
    me = g.user["user_id"]
    total = query("SELECT COUNT(*) AS n FROM notification WHERE user_id = %s", (me,), one=True)["n"]
    pages = max(math.ceil(total / NOTIFICATIONS_PER_PAGE), 1)
    page = max(request.args.get("page", 1, type=int), 1)
    if page > pages:
        abort(404)
    rows = query(
        """SELECT noti_id, type, content, is_read, created_at
             FROM notification WHERE user_id = %s
            ORDER BY created_at DESC, noti_id DESC
            LIMIT %s OFFSET %s""",
        (me, NOTIFICATIONS_PER_PAGE, (page - 1) * NOTIFICATIONS_PER_PAGE),
    )
    unread_ids = [r["noti_id"] for r in rows if not r["is_read"]]
    if unread_ids:
        marks = ", ".join(["%s"] * len(unread_ids))
        execute(f"UPDATE notification SET is_read = TRUE WHERE user_id = %s AND noti_id IN ({marks})",
                [me] + unread_ids)
    return render_template("messages/notifications.html", rows=rows, types=NOTIFICATION_TYPES,
                           total=total, page=page, pages=pages)


@bp.route("/notifications/read-all", methods=["POST"])
@login_required
def read_all_notifications():
    execute("UPDATE notification SET is_read = TRUE WHERE user_id = %s AND is_read = FALSE",
            (g.user["user_id"],))
    flash("已全部標為已讀。", "info")
    return redirect(url_for("messages.notifications"))


# ---------------------------------------------------------
# 對話：共用
# ---------------------------------------------------------
def load_conversation(conv_id):
    """讀取對話並確認目前使用者是買家或賣家；不是就 403。"""
    conv = query(
        """SELECT c.conv_id, c.item_id, c.buyer_id, i.seller_id, i.title, i.price, i.status AS item_status,
                  (SELECT im.file_path FROM item_image im WHERE im.item_id = i.item_id
                    ORDER BY im.sort_order, im.image_id LIMIT 1) AS cover_path,
                  b.nickname AS buyer_nickname, b.status AS buyer_status,
                  s.nickname AS seller_nickname, s.status AS seller_status
             FROM conversation c
             JOIN item  i ON i.item_id = c.item_id
             JOIN users b ON b.user_id = c.buyer_id
             JOIN users s ON s.user_id = i.seller_id
            WHERE c.conv_id = %s""",
        (conv_id,),
        one=True,
    )
    if conv is None:
        abort(404)
    me = g.user["user_id"]
    if me not in (conv["buyer_id"], conv["seller_id"]):
        abort(403)
    i_am_buyer = me == conv["buyer_id"]
    conv["i_am_buyer"] = i_am_buyer
    conv["other_id"] = conv["seller_id"] if i_am_buyer else conv["buyer_id"]
    conv["other_nickname"] = conv["seller_nickname"] if i_am_buyer else conv["buyer_nickname"]
    conv["other_active"] = (conv["seller_status"] if i_am_buyer else conv["buyer_status"]) == "active"
    return conv


def get_or_create_conversation(item_id, buyer_id):
    # INSERT IGNORE + UNIQUE(item_id, buyer_id)：同時按兩次也只會有一個對話
    execute("INSERT IGNORE INTO conversation (item_id, buyer_id) VALUES (%s, %s)", (item_id, buyer_id))
    return query("SELECT conv_id FROM conversation WHERE item_id = %s AND buyer_id = %s",
                 (item_id, buyer_id), one=True)["conv_id"]


def active_order(conv):
    """這個對話（商品 + 買家）目前進行中的訂單。"""
    return query(
        """SELECT order_id, status, meet_time, meet_place FROM orders
            WHERE item_id = %s AND buyer_id = %s AND status IN ('pending', 'accepted')""",
        (conv["item_id"], conv["buyer_id"]),
        one=True,
    )


def mark_read(conv_id):
    execute("UPDATE message SET is_read = TRUE WHERE conv_id = %s AND sender_id <> %s AND is_read = FALSE",
            (conv_id, g.user["user_id"]))


# ---------------------------------------------------------
# 開始對話
# ---------------------------------------------------------
@bp.route("/messages/start/<int:item_id>", methods=["POST"])
@login_required
def start(item_id):
    """在商品頁按「私訊賣家」。"""
    item = query(
        """SELECT i.seller_id, i.status, u.status AS seller_status
             FROM item i JOIN users u ON u.user_id = i.seller_id WHERE i.item_id = %s""",
        (item_id,),
        one=True,
    )
    if item is None or item["status"] == "removed" or item["seller_status"] != "active":
        abort(404)
    if item["seller_id"] == g.user["user_id"]:
        flash("不能私訊自己。", "warning")
        return redirect(url_for("items.detail", item_id=item_id))
    conv_id = get_or_create_conversation(item_id, g.user["user_id"])
    return redirect(url_for("messages.thread", conv_id=conv_id))


@bp.route("/messages/order/<int:order_id>", methods=["POST"])
@login_required
def from_order(order_id):
    """在「我的訂單」按「傳訊息」：買賣雙方都可以開啟這筆訂單對應的對話。"""
    order = query(
        """SELECT o.item_id, o.buyer_id, i.seller_id
             FROM orders o JOIN item i ON i.item_id = o.item_id WHERE o.order_id = %s""",
        (order_id,),
        one=True,
    )
    if order is None:
        abort(404)
    if g.user["user_id"] not in (order["buyer_id"], order["seller_id"]):
        abort(403)
    conv_id = get_or_create_conversation(order["item_id"], order["buyer_id"])
    return redirect(url_for("messages.thread", conv_id=conv_id))


# ---------------------------------------------------------
# 對話列表
# ---------------------------------------------------------
@bp.route("/messages")
@login_required
def inbox():
    me = g.user["user_id"]
    convs = query(
        """SELECT c.conv_id, c.item_id, v.title, v.cover_path, v.status AS item_status,
                  IF(c.buyer_id = %s, v.seller_nickname, b.nickname) AS other_nickname,
                  (c.buyer_id = %s) AS i_am_buyer,
                  lm.content AS last_content, lm.sent_at AS last_at, lm.sender_id AS last_sender,
                  (SELECT COUNT(*) FROM message m
                    WHERE m.conv_id = c.conv_id AND m.sender_id <> %s AND m.is_read = FALSE) AS unread
             FROM conversation c
             JOIN v_item_card v ON v.item_id = c.item_id
             JOIN users b ON b.user_id = c.buyer_id
             LEFT JOIN message lm
                    ON lm.msg_id = (SELECT MAX(m2.msg_id) FROM message m2 WHERE m2.conv_id = c.conv_id)
            WHERE (c.buyer_id = %s OR v.seller_id = %s)
              -- 買家開了對話但還沒傳訊息時，賣家那邊先不顯示
              AND (lm.msg_id IS NOT NULL OR c.buyer_id = %s)
            ORDER BY lm.sent_at IS NULL, lm.sent_at DESC, c.conv_id DESC""",
        (me, me, me, me, me, me),
    )
    return render_template("messages/inbox.html", convs=convs)


# ---------------------------------------------------------
# 對話內容、傳送、輪詢新訊息
# ---------------------------------------------------------
def load_messages(conv_id, after=0):
    return query(
        """SELECT msg_id, sender_id, content, sent_at FROM message
            WHERE conv_id = %s AND msg_id > %s ORDER BY msg_id""",
        (conv_id, after),
    )


@bp.route("/messages/<int:conv_id>")
@login_required
def thread(conv_id):
    conv = load_conversation(conv_id)
    msgs = load_messages(conv_id)
    mark_read(conv_id)
    order = active_order(conv)
    # 面交時間的選擇範圍（datetime-local 的 min / max）
    now = datetime.now()
    meet_min = now.strftime("%Y-%m-%dT%H:%M")
    meet_max = (now + timedelta(days=MEET_MAX_DAYS_AHEAD)).strftime("%Y-%m-%dT%H:%M")
    campuses = query("SELECT name FROM campus ORDER BY campus_id")
    return render_template("messages/thread.html", conv=conv, msgs=msgs, order=order,
                           meet_min=meet_min, meet_max=meet_max, campuses=campuses,
                           max_length=MESSAGE_MAX_LENGTH, place_max=MEET_PLACE_MAX_LENGTH)


@bp.route("/messages/<int:conv_id>", methods=["POST"])
@login_required
def send(conv_id):
    conv = load_conversation(conv_id)
    content = request.form.get("content", "").strip()
    wants_json = request.headers.get("X-Requested-With") == "fetch"

    error = None
    if not conv["other_active"]:
        error = "對方帳號已被停權，無法傳送訊息。"
    elif not content:
        error = "訊息不能是空白。"
    elif len(content) > MESSAGE_MAX_LENGTH:
        error = f"訊息最多 {MESSAGE_MAX_LENGTH} 字。"
    if error:
        if wants_json:
            return jsonify(error=error), 400
        flash(error, "warning")
        return redirect(url_for("messages.thread", conv_id=conv_id))

    execute("INSERT INTO message (conv_id, sender_id, content) VALUES (%s, %s, %s)",
            (conv_id, g.user["user_id"], content))
    if wants_json:
        return jsonify(ok=True)
    return redirect(url_for("messages.thread", conv_id=conv_id) + "#bottom")


@bp.route("/messages/<int:conv_id>/poll")
@login_required
def poll(conv_id):
    """前端每幾秒問一次「msg_id 大於 after 的新訊息」，回傳已排版好的 HTML（由 Jinja 跳脫，避免 XSS）。"""
    conv = load_conversation(conv_id)
    after = request.args.get("after", 0, type=int)
    msgs = load_messages(conv_id, after)
    if msgs:
        mark_read(conv_id)
    html = render_template("messages/_bubbles.html", msgs=msgs, conv=conv)
    return jsonify(html=html, last_id=msgs[-1]["msg_id"] if msgs else after)


# ---------------------------------------------------------
# 記錄面交約定（寫入 orders.meet_time、meet_place）
# ---------------------------------------------------------
@bp.route("/messages/<int:conv_id>/meet", methods=["POST"])
@login_required
def record_meet(conv_id):
    """雙方在聊天中談好後，任一方把時間地點記到「已接受」的訂單上，並在對話中留一則紀錄。"""
    conv = load_conversation(conv_id)
    back = redirect(url_for("messages.thread", conv_id=conv_id) + "#bottom")
    place = request.form.get("meet_place", "").strip()
    try:
        when = datetime.strptime(request.form.get("meet_time", ""), "%Y-%m-%dT%H:%M")
    except ValueError:
        when = None

    now = datetime.now()
    error = None
    if when is None:
        error = "請選擇面交時間。"
    elif when < now - timedelta(minutes=5):
        error = "面交時間不能早於現在。"
    elif when > now + timedelta(days=MEET_MAX_DAYS_AHEAD):
        error = f"面交時間請在 {MEET_MAX_DAYS_AHEAD} 天內。"
    elif not place:
        error = "請輸入面交地點。"
    elif len(place) > MEET_PLACE_MAX_LENGTH:
        error = f"面交地點最多 {MEET_PLACE_MAX_LENGTH} 字。"
    if error:
        flash(error, "warning")
        return back

    conn = get_db()
    with conn.cursor() as cur:
        # 只更新「已接受」的訂單；條件寫在 WHERE 裡，影響 0 筆就代表訂單狀態已經變了
        updated = cur.execute(
            """UPDATE orders SET meet_time = %s, meet_place = %s
                WHERE item_id = %s AND buyer_id = %s AND status = 'accepted'""",
            (when, place, conv["item_id"], conv["buyer_id"]),
        )
        if not updated:
            conn.rollback()
            flash("賣家接受訂單後才能記錄面交約定。", "warning")
            return back
        text = f"📌 已記錄面交約定：{when.strftime('%m/%d %H:%M')}，{place}"
        cur.execute("INSERT INTO message (conv_id, sender_id, content) VALUES (%s, %s, %s)",
                    (conv_id, g.user["user_id"], text))
    conn.commit()
    notify(conv["other_id"],
           f"{g.user['nickname']} 記錄了「{conv['title']}」的面交約定：{when.strftime('%m/%d %H:%M')}，{place}")
    flash("已記錄面交約定，雙方在「我的訂單」都看得到。", "success")
    return back
