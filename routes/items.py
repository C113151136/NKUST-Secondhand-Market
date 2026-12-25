"""商品相關頁面：首頁、搜尋、商品詳細、刊登、編輯、下架、重新上架、我的商品、收藏、檢舉。"""
import math
import re

from flask import (Blueprint, abort, current_app, flash, g, redirect, render_template, request,
                   url_for)

import books as book_store
import uploads
from crawler.books import normalize_isbn
from db import get_db, query
from routes.auth import is_safe_next, login_required
from routes.orders import notify

bp = Blueprint("items", __name__)

PER_PAGE = 20
HOT_BOOKS_LIMIT = 4            # 首頁「教科書專區」精選顯示幾本
TITLE_MAX_LENGTH = 100        # 對應 item.title VARCHAR(100)
ISBN_INPUT_MAX_LENGTH = 20    # 13 碼加上連字號、空白的寬裕長度
DESCRIPTION_MAX_LENGTH = 2000
PRICE_MAX = 1_000_000

# item.item_condition 代碼 → 畫面顯示文字
CONDITION_LABELS = {
    "new": "全新",
    "like_new": "近全新",
    "good": "良好",
    "fair": "普通",
    "poor": "有明顯使用痕跡",
}


# item.status 代碼 → (Bootstrap 顏色, 畫面文字)；依這個順序顯示「我的商品」分頁
STATUS_BADGES = {
    "available": ("success", "可購買"),
    "reserved": ("warning", "已被預約"),
    "sold": ("secondary", "已售出"),
    "removed": ("dark", "已下架"),
}


@bp.app_context_processor
def inject_status_badges():
    return {"status_badges": STATUS_BADGES}


@bp.app_template_filter("condition_label")
def condition_label(code):
    return CONDITION_LABELS.get(code, code)


@bp.app_template_filter("price")
def format_price(value):
    """1290 → $1,290"""
    return f"${value:,}"


@bp.app_template_global("page_url")
def page_url(n):
    """目前頁面的第 n 頁網址，保留其他查詢參數（例如之後的搜尋關鍵字、篩選條件）。"""
    args = request.args.to_dict()
    args["page"] = n
    return url_for(request.endpoint, **(request.view_args or {}), **args)


@bp.route("/")
def index():
    page = max(request.args.get("page", 1, type=int), 1)

    total = query(
        "SELECT COUNT(*) AS n FROM v_item_card WHERE status = %s AND seller_status = 'active'",
        ("available",), one=True
    )["n"]
    pages = max(math.ceil(total / PER_PAGE), 1)
    if page > pages:
        abort(404)

    items = query(
        """SELECT item_id, title, price, item_condition, campus_name, created_at,
                  seller_nickname, seller_rating, seller_rating_count, cover_path, favorite_count,
                  book_isbn, book_list_price
             FROM v_item_card
            WHERE status = %s AND seller_status = 'active'   -- 停權者的商品不顯示
            ORDER BY created_at DESC, item_id DESC
            LIMIT %s OFFSET %s""",
        ("available", PER_PAGE, (page - 1) * PER_PAGE),
    )
    # 第一頁才顯示「教科書專區」精選：最多人在賣的 4 本書
    hot_books = []
    if page == 1:
        hot_books = query(
            """SELECT b.book_id, b.isbn, b.title, b.list_price,
                      COUNT(*) AS on_sale, MIN(i.price) AS min_price
                 FROM book b
                 JOIN item  i ON i.book_id = b.book_id AND i.status = 'available'
                 JOIN users u ON u.user_id = i.seller_id AND u.status = 'active'
                GROUP BY b.book_id
                ORDER BY on_sale DESC, MAX(i.created_at) DESC, b.book_id
                LIMIT %s""",
            (HOT_BOOKS_LIMIT,),
        )
    return render_template("index.html", items=items, total=total, page=page, pages=pages,
                           hot_books=hot_books)


@bp.route("/items/<int:item_id>")
def detail(item_id):
    item = query(
        """SELECT i.item_id, i.seller_id, i.title, i.description, i.price, i.item_condition,
                  i.status, i.removed_by_admin, i.created_at,
                  c.category_id, c.name AS category_name, cp.name AS campus_name,
                  u.nickname AS seller_nickname, u.rating_avg AS seller_rating,
                  u.rating_count AS seller_rating_count, u.created_at AS seller_since,
                  u.status AS seller_status,
                  b.book_id, b.isbn AS book_isbn, b.title AS book_title, b.author AS book_author,
                  b.publisher AS book_publisher, b.publish_date AS book_publish_date,
                  b.list_price AS book_list_price
             FROM item i
             JOIN category c  ON c.category_id = i.category_id
             JOIN campus   cp ON cp.campus_id  = i.campus_id
             JOIN users    u  ON u.user_id     = i.seller_id
             LEFT JOIN book b ON b.book_id     = i.book_id
            WHERE i.item_id = %s""",
        (item_id,),
        one=True,
    )
    if item is None:
        abort(404)

    is_owner = g.user is not None and g.user["user_id"] == item["seller_id"]
    is_admin = g.user is not None and g.user["role"] == "admin"
    # 已下架的商品只有賣家本人與管理員看得到
    if item["status"] == "removed" and not (is_owner or is_admin):
        abort(404)
    # 賣家被停權：商品只有管理員看得到
    if item["seller_status"] != "active" and not is_admin:
        abort(404)

    images = query(
        "SELECT file_path FROM item_image WHERE item_id = %s ORDER BY sort_order, image_id",
        (item_id,),
    )
    favorite_count = query(
        "SELECT COUNT(*) AS n FROM favorite WHERE item_id = %s", (item_id,), one=True
    )["n"]
    # 賣家已成交筆數（訂單不存賣家，透過 item.seller_id 找）
    seller_sold = query(
        """SELECT COUNT(*) AS n
             FROM orders o JOIN item i ON i.item_id = o.item_id
            WHERE i.seller_id = %s AND o.status = 'completed'""",
        (item["seller_id"],),
        one=True,
    )["n"]
    # 目前使用者對這件商品「進行中」的訂單（顯示「你已預約」用）
    my_order = None
    if g.user and not is_owner:
        my_order = query(
            """SELECT order_id, status FROM orders
                WHERE item_id = %s AND buyer_id = %s AND status IN ('pending', 'accepted')""",
            (item_id, g.user["user_id"]),
            one=True,
        )

    is_favorited = bool(g.user and query(
        "SELECT 1 FROM favorite WHERE user_id = %s AND item_id = %s", (g.user["user_id"], item_id), one=True))

    # 是書的話：同一本書還有幾個人在賣、最低多少（不含這件商品）
    other_offers = None
    if item["book_id"]:
        other_offers = query(
            """SELECT COUNT(*) AS n, MIN(i.price) AS min_price
                 FROM item i JOIN users u ON u.user_id = i.seller_id
                WHERE i.book_id = %s AND i.item_id <> %s
                  AND i.status = 'available' AND u.status = 'active'""",
            (item["book_id"], item_id), one=True,
        )

    return render_template(
        "items/detail.html",
        is_favorited=is_favorited,
        item=item,
        images=images,
        favorite_count=favorite_count,
        seller_sold=seller_sold,
        is_owner=is_owner,
        my_order=my_order,
        other_offers=other_offers,
    )


# ---------------------------------------------------------
# 刊登商品（編輯商品之後也會共用表單檢查）
# ---------------------------------------------------------
def load_form_options():
    """下拉選單的選項：分類、校區（從資料庫讀，不寫死在程式裡）。"""
    return {
        "categories": query("SELECT category_id, name FROM category ORDER BY category_id"),
        "campuses": query("SELECT campus_id, name FROM campus ORDER BY campus_id"),
        "conditions": CONDITION_LABELS,
    }


def validate_item_form(form, options):
    """檢查商品表單。回傳 (整理好的資料, {欄位: 錯誤訊息})。"""
    data = {
        "title": form.get("title", "").strip(),
        "description": form.get("description", "").replace("\r\n", "\n").strip(),
        "price": form.get("price", "").strip(),
        "item_condition": form.get("item_condition", ""),
        "category_id": form.get("category_id", ""),
        "campus_id": form.get("campus_id", ""),
        "isbn": form.get("isbn", "").strip()[:ISBN_INPUT_MAX_LENGTH],   # 選填；由 resolve_book 檢查
    }
    errors = {}

    if not data["title"]:
        errors["title"] = "請輸入商品名稱。"
    elif len(data["title"]) > TITLE_MAX_LENGTH:
        errors["title"] = f"商品名稱最多 {TITLE_MAX_LENGTH} 個字。"

    if not data["description"]:
        errors["description"] = "請輸入商品說明。"
    elif len(data["description"]) > DESCRIPTION_MAX_LENGTH:
        errors["description"] = f"商品說明最多 {DESCRIPTION_MAX_LENGTH} 個字。"

    # 價格只接受 0–9 組成的整數（擋掉 -5、12.5、1e3 等）
    if not re.fullmatch(r"[0-9]{1,7}", data["price"]):
        errors["price"] = "請輸入整數價格（0 表示免費贈送）。"
    elif int(data["price"]) > PRICE_MAX:
        errors["price"] = f"價格不能超過 {PRICE_MAX:,} 元。"
    else:
        data["price"] = int(data["price"])

    if data["item_condition"] not in CONDITION_LABELS:
        errors["item_condition"] = "請選擇商品狀況。"

    # 分類、校區必須是資料庫裡有的編號（防止有人改表單送出不存在的值）
    for field, key, label in (("category_id", "categories", "分類"), ("campus_id", "campuses", "面交校區")):
        valid_ids = {str(row[field]) for row in options[key]}
        if data[field] not in valid_ids:
            errors[field] = f"請選擇{label}。"

    return data, errors


def resolve_book(data, errors, options):
    """依表單填的 ISBN 決定這件商品連到哪本書：設定 data["book_id"]，並回傳那本書（給表單預覽用）。

    - 沒填 ISBN → 不連任何書。
    - 資料庫已有這本書 → 直接用，不連網路。
    - 資料庫沒有 → 表單其他欄位都沒問題時才到書店查（爬蟲），查到會存進 book 表。
      查不到或連不上時回報錯誤；使用者可以清空 ISBN 欄位，改成自己填書名刊登。
    """
    data["book_id"] = None
    if not data["isbn"]:
        return None

    isbn = normalize_isbn(data["isbn"])
    if isbn is None:
        errors["isbn"] = "ISBN 格式不對：要 10 或 13 碼數字，請對照書背的條碼。"
        return None
    data["isbn"] = isbn

    book_category = next((str(c["category_id"]) for c in options["categories"] if c["name"] == "書籍"), None)
    if book_category and "category_id" not in errors and data["category_id"] != book_category:
        errors["isbn"] = "有填 ISBN 時，分類請選「書籍」。"

    book = book_store.find_by_isbn(isbn)
    if book is None and not errors:
        book, status = book_store.get_or_fetch(isbn)
        if status == book_store.NOT_FOUND:
            errors["isbn"] = "書店查不到這個 ISBN。請確認號碼，或清空這一欄，自己填書名刊登。"
        elif status == book_store.ERROR:
            errors["isbn"] = "目前連不上書店網站。請稍後再試，或清空這一欄，自己填書名刊登。"
    if book:
        data["book_id"] = book["book_id"]
    return book


def move_new_cover_first(form, files, image_types):
    """使用者選了「新上傳的某一張」當封面（表單的 cover_image 是 new0、new1…，數字是選檔的順序）
    → 把那張移到最前面，回傳 True；沒選新圖、或數字超出範圍就不動，回傳 False。"""
    match = re.fullmatch(r"new([0-9]{1,2})", form.get("cover_image", ""))
    if match is None or int(match.group(1)) >= len(files):
        return False
    index = int(match.group(1))
    files.insert(0, files.pop(index))
    image_types.insert(0, image_types.pop(index))
    return True


@bp.route("/items/new", methods=["GET", "POST"])
@login_required
def create():
    options = load_form_options()
    # 從教科書專區按「我也有這本要賣」過來時，網址會帶 ?isbn=…，表單載入後自動帶入書籍資料
    data, errors, book = {"isbn": request.args.get("isbn", "").strip()[:ISBN_INPUT_MAX_LENGTH]}, {}, None

    if request.method == "POST":
        data, errors = validate_item_form(request.form, options)
        book = resolve_book(data, errors, options)
        files = uploads.selected_files(request.files)
        image_types, image_error = uploads.validate_images(files, required=True)
        if image_error:
            errors["images"] = image_error

        if not errors:
            move_new_cover_first(request.form, files, image_types)
            item_id = create_item_with_images(data, files, image_types)
            flash("商品已刊登！", "success")
            return redirect(url_for("items.detail", item_id=item_id))

    return render_template("items/form.html", data=data, errors=errors, book=book,
                           autofill_isbn=request.method == "GET" and bool(data.get("isbn")), **options)


def create_item_with_images(data, files, image_types):
    """新增商品與圖片：先存檔，再把 item 與 item_image 包在同一個交易寫入。
    任何一步失敗 → 資料庫 ROLLBACK（商品與圖片紀錄都不會留下），並刪掉已存的圖檔。"""
    paths = uploads.save_images(files, image_types)
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO item (seller_id, category_id, campus_id, book_id, title, description,
                                     price, item_condition)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                (g.user["user_id"], data["category_id"], data["campus_id"], data["book_id"], data["title"],
                 data["description"], data["price"], data["item_condition"]),
            )
            item_id = cur.lastrowid
            # 第 0 張是封面（使用者選的那張已經移到最前面），其餘照選檔的順序
            cur.executemany(
                "INSERT INTO item_image (item_id, file_path, sort_order) VALUES (%s, %s, %s)",
                [(item_id, path, order) for order, path in enumerate(paths)],
            )
        conn.commit()
    except Exception:
        conn.rollback()
        uploads.delete_images(paths)
        raise
    return item_id


# ---------------------------------------------------------
# 編輯商品
# ---------------------------------------------------------
class ItemNotEditable(Exception):
    """交易中重新檢查時，發現商品已不能編輯（例如剛好被人下單）。"""


def load_own_item(item_id):
    """讀取商品並確認是自己的：不存在 → 404，不是賣家本人 → 403。"""
    item = query(
        """SELECT i.item_id, i.seller_id, i.title, i.description, i.price, i.item_condition,
                  i.category_id, i.campus_id, i.status, i.book_id, b.isbn
             FROM item i LEFT JOIN book b ON b.book_id = i.book_id
            WHERE i.item_id = %s""",
        (item_id,),
        one=True,
    )
    if item is None:
        abort(404)
    if item["seller_id"] != g.user["user_id"]:
        abort(403)
    return item


@bp.route("/items/<int:item_id>/edit", methods=["GET", "POST"])
@login_required
def edit(item_id):
    item = load_own_item(item_id)
    if item["status"] != "available":
        flash("只有「可購買」狀態的商品可以編輯（已被預約、已售出或已下架的不行）。", "warning")
        return redirect(url_for("items.detail", item_id=item_id))

    options = load_form_options()
    images = query(
        "SELECT image_id, file_path FROM item_image WHERE item_id = %s ORDER BY sort_order, image_id",
        (item_id,),
    )
    data, errors = dict(item, isbn=item["isbn"] or ""), {}
    book = book_store.find_by_isbn(item["isbn"]) if item["isbn"] else None
    delete_ids, cover_id = set(), images[0]["image_id"] if images else None

    if request.method == "POST":
        data, errors = validate_item_form(request.form, options)
        book = resolve_book(data, errors, options)
        existing_ids = [img["image_id"] for img in images]
        # 只接受「這件商品自己的」圖片編號，避免有人改表單去刪別人的圖
        delete_ids = {int(x) for x in request.form.getlist("delete_images")
                      if x.isdigit() and int(x) in existing_ids}
        cover = request.form.get("cover_image", "")
        if cover.isdigit() and int(cover) in existing_ids:
            cover_id = int(cover)      # 否則維持原本的封面（選新上傳的圖時，見下面的 new_cover）

        files = uploads.selected_files(request.files)
        image_types, image_error = uploads.validate_images(files, required=False)
        kept = [i for i in existing_ids if i not in delete_ids]
        total = len(kept) + len(files)
        max_count = current_app.config["MAX_IMAGES_PER_ITEM"]
        if image_error:
            errors["images"] = image_error
        elif total == 0:
            errors["images"] = "至少要保留或上傳 1 張圖片。"
        elif total > max_count:
            errors["images"] = f"圖片最多 {max_count} 張（目前保留 {len(kept)} 張＋新增 {len(files)} 張）。"

        if not errors:
            # 封面若被刪除或沒選，就用保留下來的第一張
            if cover_id not in kept:
                cover_id = kept[0] if kept else None
            order = ([cover_id] if cover_id else []) + [i for i in kept if i != cover_id]
            new_cover = move_new_cover_first(request.form, files, image_types)
            try:
                update_item_with_images(item_id, data, order, delete_ids, files, image_types, new_cover)
            except ItemNotEditable:
                flash("商品狀態剛剛改變了（可能有人下單），這次的修改沒有儲存。", "warning")
                return redirect(url_for("items.detail", item_id=item_id))
            flash("商品已更新！", "success")
            return redirect(url_for("items.detail", item_id=item_id))

    return render_template("items/form.html", data=data, errors=errors, mode="edit", book=book,
                           autofill_isbn=False, item_id=item_id, images=images, delete_ids=delete_ids,
                           cover_id=cover_id, **options)


def update_item_with_images(item_id, data, kept_order, delete_ids, files, image_types, new_cover=False):
    """在同一個交易裡更新商品、刪除／新增圖片、重排封面順序。

    1. SELECT ... FOR UPDATE 鎖住商品列，重新確認仍是自己的、仍是 available
       （與下單的 sp_place_order 用同一把鎖，兩者不會同時進行）。
    2. UPDATE 商品；若降價，觸發程序 trg_item_price_drop 會自動通知收藏者。
    3. 刪除勾選的圖片紀錄、新增新圖片、依新順序重寫 sort_order。
    4. COMMIT 之後才刪掉舊圖檔；失敗則 ROLLBACK 並刪掉剛存的新圖檔。
    """
    new_paths = uploads.save_images(files, image_types)
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT seller_id, status FROM item WHERE item_id = %s FOR UPDATE", (item_id,))
            row = cur.fetchone()
            if row is None or row["seller_id"] != g.user["user_id"] or row["status"] != "available":
                raise ItemNotEditable()

            cur.execute(
                """UPDATE item
                      SET title = %s, description = %s, price = %s, item_condition = %s,
                          category_id = %s, campus_id = %s, book_id = %s
                    WHERE item_id = %s""",
                (data["title"], data["description"], data["price"], data["item_condition"],
                 data["category_id"], data["campus_id"], data["book_id"], item_id),
            )

            old_paths = []
            if delete_ids:
                placeholders = ", ".join(["%s"] * len(delete_ids))
                cur.execute(
                    f"SELECT file_path FROM item_image WHERE item_id = %s AND image_id IN ({placeholders})",
                    (item_id, *delete_ids),
                )
                old_paths = [r["file_path"] for r in cur.fetchall()]
                cur.execute(
                    f"DELETE FROM item_image WHERE item_id = %s AND image_id IN ({placeholders})",
                    (item_id, *delete_ids),
                )

            # 保留的圖依新順序排在前面（第 0 張是封面），新上傳的接在後面；
            # 封面選的是新圖（new_cover，已移到 files 第一張）時，它排第 0，保留的圖往後移一位
            for order, image_id in enumerate(kept_order, start=1 if new_cover else 0):
                cur.execute("UPDATE item_image SET sort_order = %s WHERE image_id = %s AND item_id = %s",
                            (order, image_id, item_id))
            cur.executemany(
                "INSERT INTO item_image (item_id, file_path, sort_order) VALUES (%s, %s, %s)",
                [(item_id, path, 0 if new_cover and i == 0 else len(kept_order) + i)
                 for i, path in enumerate(new_paths)],
            )
        conn.commit()
    except Exception:
        conn.rollback()
        uploads.delete_images(new_paths)
        raise
    uploads.delete_images(old_paths)


# ---------------------------------------------------------
# 下架商品
# ---------------------------------------------------------
@bp.route("/items/<int:item_id>/remove", methods=["POST"])
@login_required
def remove(item_id):
    load_own_item(item_id)  # 不存在 → 404；不是自己的 → 403

    # 鎖住商品列再檢查狀態：避免「剛好有人下單」時把已被預約的商品下架
    conn = get_db()
    with conn.cursor() as cur:
        cur.execute("SELECT status FROM item WHERE item_id = %s FOR UPDATE", (item_id,))
        status = cur.fetchone()["status"]
        if status == "available":
            cur.execute("UPDATE item SET status = 'removed', removed_by_admin = FALSE WHERE item_id = %s",
                        (item_id,))
    conn.commit()

    if status == "available":
        flash("商品已下架，其他人將看不到這件商品。之後可以在「已下架」分頁重新上架。", "success")
    elif status == "removed":
        flash("這件商品已經下架了。", "info")
    else:
        flash("只有「可購買」的商品可以下架（已被預約或已售出的不行）。", "warning")
    return redirect(url_for("items.my_items"))


# ---------------------------------------------------------
# 重新上架
# ---------------------------------------------------------
@bp.route("/items/<int:item_id>/relist", methods=["POST"])
@login_required
def relist(item_id):
    """把自己下架的商品放回「可購買」；被管理員下架的不行。
    created_at 不變：避免有人用「下架再上架」把商品一直頂到首頁最前面。"""
    load_own_item(item_id)  # 不存在 → 404；不是自己的 → 403

    # 鎖住商品列再檢查：避免管理員同時下架時，被賣家的重新上架蓋掉
    conn = get_db()
    with conn.cursor() as cur:
        cur.execute("SELECT status, removed_by_admin FROM item WHERE item_id = %s FOR UPDATE", (item_id,))
        item = cur.fetchone()
        ok = item["status"] == "removed" and not item["removed_by_admin"]
        if ok:
            cur.execute("UPDATE item SET status = 'available' WHERE item_id = %s", (item_id,))
    conn.commit()

    if ok:
        flash("商品已重新上架，其他人又看得到了。需要的話可以按「編輯」更新價格或說明。", "success")
        return redirect(url_for("items.my_items"))
    if item["status"] == "removed":
        flash("這件商品是管理員下架的，不能重新上架。", "warning")
        return redirect(url_for("items.my_items", status="removed"))
    flash("這件商品沒有下架，不需要重新上架。", "info")
    return redirect(url_for("items.my_items", status=item["status"]))


# ---------------------------------------------------------
# 我的商品
# ---------------------------------------------------------
@bp.route("/my/items")
@login_required
def my_items():
    # 預設先看「可購買」：只有這些能編輯、下架；已被預約、已售出的主要在「我的訂單」處理
    status = request.args.get("status", "available")
    if status not in STATUS_BADGES and status != "all":
        status = "available"

    # 各狀態的件數（分頁標籤上顯示）
    counts = {row["status"]: row["n"] for row in query(
        "SELECT status, COUNT(*) AS n FROM item WHERE seller_id = %s GROUP BY status",
        (g.user["user_id"],),
    )}

    # order_id：這件商品進行中或已完成的訂單（給「查看訂單」用）；被拒絕、取消的不算
    sql = """SELECT v.item_id, v.title, v.price, v.status, v.removed_by_admin, v.created_at, v.cover_path,
                    v.favorite_count,
                    (SELECT MAX(o.order_id) FROM orders o
                      WHERE o.item_id = v.item_id
                        AND o.status IN ('pending', 'accepted', 'completed')) AS order_id
               FROM v_item_card v
              WHERE v.seller_id = %s"""
    args = [g.user["user_id"]]
    if status != "all":
        sql += " AND v.status = %s"
        args.append(status)
    sql += " ORDER BY v.created_at DESC, v.item_id DESC"

    return render_template("items/my_items.html", items=query(sql, args), counts=counts,
                           total=sum(counts.values()), current=status)


# ---------------------------------------------------------
# 搜尋與篩選
# ---------------------------------------------------------
KEYWORD_MAX_LENGTH = 50
SORTS = {
    "relevance": "最相關",
    "new": "最新上架",
    "price_asc": "價格：低 → 高",
    "price_desc": "價格：高 → 低",
}


def parse_keywords(q):
    """把關鍵字拆成「全文索引用」與「LIKE 用」兩組。

    ngram 以 2 個字為一組建索引，單一個字（例如「書」）在索引裡查不到，改用 LIKE。
    每個詞用雙引號包成片語，並去掉雙引號本身，避免使用者輸入的 + - * 等被當成全文檢索運算子。
    """
    fulltext, like = [], []
    for term in q.split():
        term = term.replace('"', "")
        if not term:
            continue
        (like if len(term) == 1 else fulltext).append(term)
    return fulltext, like


def escape_like(term):
    """LIKE 的萬用字元 % _ 與跳脫字元（反斜線）要先跳脫，讓使用者輸入的 % 只代表字面上的 %。
    例：50% → 50\\%（MySQL LIKE 預設以反斜線為跳脫字元）"""
    return term.replace("\\", r"\\").replace("%", r"\%").replace("_", r"\_")


def parse_price(value):
    value = (value or "").strip()
    return int(value) if re.fullmatch(r"[0-9]{1,7}", value) else None


@bp.route("/search")
def search():
    options = load_form_options()
    args = request.args
    q = args.get("q", "").strip()[:KEYWORD_MAX_LENGTH]

    # 搜尋框輸入的是 ISBN，而且資料庫有這本書 → 直接到那本書的比價頁
    searched_isbn = normalize_isbn(q) if q else None
    if searched_isbn:
        book = book_store.find_by_isbn(searched_isbn)
        if book:
            return redirect(url_for("books.detail", book_id=book["book_id"]))

    # ---- 讀取並檢查篩選條件（不合法的值直接忽略）----
    category_ids = {str(c["category_id"]) for c in options["categories"]}
    campus_ids = {str(c["campus_id"]) for c in options["campuses"]}
    f = {
        "category": args.get("category", "") if args.get("category", "") in category_ids else "",
        "campus": args.get("campus", "") if args.get("campus", "") in campus_ids else "",
        "condition": args.get("condition", "") if args.get("condition", "") in CONDITION_LABELS else "",
        "min_price": parse_price(args.get("min_price")),
        "max_price": parse_price(args.get("max_price")),
    }
    if f["min_price"] is not None and f["max_price"] is not None and f["min_price"] > f["max_price"]:
        f["min_price"], f["max_price"] = f["max_price"], f["min_price"]

    fulltext_terms, like_terms = parse_keywords(q)
    sort = args.get("sort", "")
    if sort not in SORTS or (sort == "relevance" and not fulltext_terms):
        sort = "relevance" if fulltext_terms else "new"

    # ---- 組 WHERE（只組條件字串，值一律用 %s 參數傳入）----
    where = ["v.status = 'available'", "v.seller_status = 'active'"]  # 停權者的商品不顯示
    params = []
    score_sql = "0"
    if fulltext_terms:
        against = " ".join(f'+"{t}"' for t in fulltext_terms)   # 每個詞都必須出現
        where.append("MATCH(i.title, i.description) AGAINST(%s IN BOOLEAN MODE)")
        params.append(against)
        score_sql = "MATCH(i.title, i.description) AGAINST(%s IN BOOLEAN MODE)"
    for term in like_terms:
        where.append("(i.title LIKE %s OR i.description LIKE %s)")
        pattern = f"%{escape_like(term)}%"
        params += [pattern, pattern]
    for key, column in (("category", "v.category_id"), ("campus", "v.campus_id"),
                        ("condition", "v.item_condition")):
        if f[key]:
            where.append(f"{column} = %s")
            params.append(f[key])
    if f["min_price"] is not None:
        where.append("v.price >= %s")
        params.append(f["min_price"])
    if f["max_price"] is not None:
        where.append("v.price <= %s")
        params.append(f["max_price"])

    from_where = "FROM v_item_card v JOIN item i ON i.item_id = v.item_id WHERE " + " AND ".join(where)
    order_by = {
        "relevance": "score DESC, v.created_at DESC, v.item_id DESC",
        "new": "v.created_at DESC, v.item_id DESC",
        "price_asc": "v.price ASC, v.created_at DESC, v.item_id DESC",
        "price_desc": "v.price DESC, v.created_at DESC, v.item_id DESC",
    }[sort]

    total = query(f"SELECT COUNT(*) AS n {from_where}", params, one=True)["n"]
    pages = max(math.ceil(total / PER_PAGE), 1)
    page = max(args.get("page", 1, type=int), 1)
    if page > pages:
        abort(404)

    score_params = [against] if fulltext_terms else []
    items = query(
        f"""SELECT v.item_id, v.title, v.price, v.item_condition, v.campus_name, v.created_at,
                   v.seller_nickname, v.seller_rating, v.seller_rating_count, v.cover_path,
                   v.favorite_count, v.book_isbn, v.book_list_price, {score_sql} AS score
            {from_where}
            ORDER BY {order_by}
            LIMIT %s OFFSET %s""",
        score_params + params + [PER_PAGE, (page - 1) * PER_PAGE],
    )

    return render_template("items/search.html", items=items, total=total, page=page, pages=pages,
                           q=q, f=f, sort=sort, sorts=SORTS, has_keyword=bool(fulltext_terms),
                           **options)


# ---------------------------------------------------------
# 收藏
# ---------------------------------------------------------
@bp.route("/items/<int:item_id>/favorite", methods=["POST"])
@login_required
def toggle_favorite(item_id):
    """加入／取消收藏（同一個按鈕切換）。收藏後商品降價時，觸發程序 trg_item_price_drop 會通知。"""
    me = g.user["user_id"]
    item = query(
        """SELECT i.seller_id, i.status, u.status AS seller_status
             FROM item i JOIN users u ON u.user_id = i.seller_id
            WHERE i.item_id = %s""",
        (item_id,),
        one=True,
    )
    if item is None or item["status"] == "removed" or item["seller_status"] != "active":
        abort(404)

    back = request.form.get("next", "")
    back = back if is_safe_next(back) else url_for("items.detail", item_id=item_id)
    if item["seller_id"] == me:
        flash("不能收藏自己的商品。", "warning")
        return redirect(back)

    conn = get_db()
    with conn.cursor() as cur:
        removed = cur.execute("DELETE FROM favorite WHERE user_id = %s AND item_id = %s", (me, item_id))
        if not removed:
            # INSERT IGNORE：連按兩次（兩個請求同時進來）也不會因為主鍵重複而出錯
            cur.execute("INSERT IGNORE INTO favorite (user_id, item_id) VALUES (%s, %s)", (me, item_id))
    conn.commit()
    flash("已取消收藏。" if removed else "已加入收藏，降價時會通知你。", "info" if removed else "success")
    return redirect(back)


@bp.route("/my/favorites")
@login_required
def my_favorites():
    """收藏清單：不顯示已下架、或賣家已被停權的商品。"""
    items = query(
        """SELECT v.item_id, v.title, v.price, v.item_condition, v.campus_name, v.created_at, v.status,
                  v.seller_nickname, v.seller_rating, v.seller_rating_count, v.cover_path, v.favorite_count,
                  v.book_isbn, v.book_list_price, f.created_at AS favorited_at
             FROM favorite f
             JOIN v_item_card v ON v.item_id = f.item_id
             JOIN users u ON u.user_id = v.seller_id
            WHERE f.user_id = %s AND v.status <> 'removed' AND u.status = 'active'
            ORDER BY (v.status = 'available') DESC, f.created_at DESC, v.item_id DESC""",
        (g.user["user_id"],),
    )
    return render_template("items/favorites.html", items=items)


# ---------------------------------------------------------
# 檢舉
# ---------------------------------------------------------
REPORT_REASONS = ["違禁品或不當物品", "商品資訊不實", "疑似詐騙", "重複刊登", "其他"]
REPORT_DETAIL_MAX_LENGTH = 300


@bp.app_context_processor
def inject_report_reasons():
    return {"report_reasons": REPORT_REASONS, "report_detail_max": REPORT_DETAIL_MAX_LENGTH}


@bp.route("/items/<int:item_id>/report", methods=["POST"])
@login_required
def report(item_id):
    """檢舉商品。同一人對同一件商品只能有一筆待處理的檢舉；送出後通知所有管理員。"""
    me = g.user["user_id"]
    item = query("SELECT seller_id, title, status FROM item WHERE item_id = %s", (item_id,), one=True)
    if item is None or item["status"] == "removed":
        abort(404)
    back = redirect(url_for("items.detail", item_id=item_id))
    if item["seller_id"] == me:
        flash("不能檢舉自己的商品。", "warning")
        return back

    category = request.form.get("category", "")
    detail = request.form.get("detail", "").strip()
    if category not in REPORT_REASONS:
        flash("請選擇檢舉原因。", "warning")
        return back
    if category == "其他" and not detail:
        flash("選「其他」時請說明原因。", "warning")
        return back
    if len(detail) > REPORT_DETAIL_MAX_LENGTH:
        flash(f"說明最多 {REPORT_DETAIL_MAX_LENGTH} 字。", "warning")
        return back
    reason = f"【{category}】{detail}"   # report.reason VARCHAR(500)

    conn = get_db()
    with conn.cursor() as cur:
        # 鎖住檢舉者自己的 users 列，讓同一人連按兩次時排隊，避免重複檢舉
        cur.execute("SELECT user_id FROM users WHERE user_id = %s FOR UPDATE", (me,))
        cur.execute("SELECT 1 FROM report WHERE reporter_id = %s AND item_id = %s AND status = 'pending'",
                    (me, item_id))
        if cur.fetchone():
            conn.rollback()
            flash("你已經檢舉過這件商品，管理員處理中。", "info")
            return back
        cur.execute("INSERT INTO report (reporter_id, item_id, reason) VALUES (%s, %s, %s)", (me, item_id, reason))
        cur.execute("SELECT user_id FROM users WHERE role = 'admin' AND status = 'active'")
        admins = [r["user_id"] for r in cur.fetchall()]
    conn.commit()
    for admin_id in admins:
        notify(admin_id, f"新檢舉：「{item['title']}」{reason}", "report")
    flash("已送出檢舉，管理員會盡快處理。謝謝你的回報！", "success")
    return back
