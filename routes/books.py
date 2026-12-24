"""教科書專區：ISBN 查書（刊登表單用）、依書瀏覽、同一本書的比價頁。"""
import math
import time

from flask import Blueprint, abort, g, jsonify, redirect, render_template, request, url_for

import books as book_store
from crawler.books import normalize_isbn
from db import query
from routes.auth import login_required
from routes.items import escape_like

bp = Blueprint("books", __name__, url_prefix="/books")

PER_PAGE = 12
KEYWORD_MAX_LENGTH = 50
SORTS = {
    "sellers": "最多人在賣",
    "new": "最新上架",
    "price": "最低價",
    "discount": "折扣最多",
}

# ISBN 查詢的回覆訊息（顯示在刊登表單上）
LOOKUP_MESSAGES = {
    book_store.INVALID: "ISBN 格式不對：要 10 或 13 碼數字，請對照書背的條碼。",
    book_store.NOT_FOUND: "書店查不到這個 ISBN，請確認號碼；查不到的話，可以清空 ISBN，自己填書名刊登。",
    book_store.ERROR: "目前連不上書店網站，請稍後再試；也可以清空 ISBN，自己填書名刊登。",
}

# 每位使用者一分鐘內最多觸發幾次「真的連到書店」的查詢（資料庫已有的書不算）。
# 避免有人亂試一堆 ISBN，讓我們的網站變成對書店狂發請求的來源。
FETCH_LIMIT, FETCH_WINDOW_SECONDS = 10, 60
_recent_fetches = {}   # user_id → [最近幾次查詢的時間]


def too_many_fetches(user_id):
    now = time.monotonic()
    recent = [t for t in _recent_fetches.get(user_id, []) if now - t < FETCH_WINDOW_SECONDS]
    if len(recent) >= FETCH_LIMIT:
        _recent_fetches[user_id] = recent
        return True
    _recent_fetches[user_id] = recent + [now]
    return False


@bp.app_template_global("book_discount")
def book_discount(price, list_price, isbn):
    """模板用：二手價是定價的幾折（規則見 books.discount）。"""
    return book_store.discount(price, list_price, isbn)


@bp.app_template_global("is_local_book")
def is_local_book(isbn):
    return book_store.is_local_isbn(isbn)


def market_of(book_id):
    """這本書目前在站上的行情：幾件在賣、最低多少錢。"""
    return query(
        """SELECT COUNT(*) AS on_sale, MIN(i.price) AS min_price
             FROM item i JOIN users u ON u.user_id = i.seller_id
            WHERE i.book_id = %s AND i.status = 'available' AND u.status = 'active'""",
        (book_id,), one=True,
    )


# ---------------------------------------------------------
# ISBN 查書（刊登表單按「帶入書籍資料」時呼叫，回傳 JSON）
# ---------------------------------------------------------
@bp.route("/lookup")
@login_required
def lookup():
    isbn = normalize_isbn(request.args.get("isbn", ""))
    if isbn is None:
        return jsonify(ok=False, status=book_store.INVALID, message=LOOKUP_MESSAGES[book_store.INVALID])

    # 資料庫已經有 → 直接回覆；沒有才連到書店去抓（抓到會存進 book 表）
    book, status = book_store.find_by_isbn(isbn), book_store.CACHED
    if book is None:
        if too_many_fetches(g.user["user_id"]):
            return jsonify(ok=False, status="busy", message="查詢太頻繁了，請一分鐘後再試。"), 429
        book, status = book_store.get_or_fetch(isbn)
    if book is None:
        return jsonify(ok=False, status=status, message=LOOKUP_MESSAGES[status])

    return jsonify(
        ok=True,
        status=status,
        book={
            "isbn": book["isbn"],
            "title": book["title"],
            "author": book["author"],
            "publisher": book["publisher"],
            "publish_date": book["publish_date"].strftime("%Y/%m") if book["publish_date"] else None,
            "list_price": book["list_price"],
            "cover_url": book["cover_url"],
            "source_url": book["source_url"],
            "is_local": book_store.is_local_isbn(book["isbn"]),
            "url": url_for("books.detail", book_id=book["book_id"]),
        },
        market=market_of(book["book_id"]),
    )


# ---------------------------------------------------------
# 教科書專區：列出「現在有人在賣」的書
# ---------------------------------------------------------
@bp.route("/")
def index():
    q = request.args.get("q", "").strip()[:KEYWORD_MAX_LENGTH]
    sort = request.args.get("sort", "")
    if sort not in SORTS:
        sort = "sellers"

    where, params = [], []
    searched_isbn = normalize_isbn(q) if q else None
    if searched_isbn:
        # 輸入的是 ISBN：資料庫有這本書就直接到比價頁
        book = book_store.find_by_isbn(searched_isbn)
        if book:
            return redirect(url_for("books.detail", book_id=book["book_id"]))
        where.append("b.isbn = %s")
        params.append(searched_isbn)
    elif q:
        pattern = f"%{escape_like(q)}%"
        where.append("(b.title LIKE %s OR b.author LIKE %s OR b.publisher LIKE %s)")
        params += [pattern, pattern, pattern]

    # 只算「可購買」而且賣家沒被停權的商品
    from_where = """FROM book b
                    JOIN item  i ON i.book_id = b.book_id AND i.status = 'available'
                    JOIN users u ON u.user_id = i.seller_id AND u.status = 'active'"""
    if where:
        from_where += " WHERE " + " AND ".join(where)

    total = query(f"SELECT COUNT(DISTINCT b.book_id) AS n {from_where}", params, one=True)["n"]
    pages = max(math.ceil(total / PER_PAGE), 1)
    page = max(request.args.get("page", 1, type=int), 1)
    if page > pages:
        abort(404)

    order_by = {
        "sellers": "on_sale DESC, latest DESC, b.book_id",
        "new": "latest DESC, b.book_id",
        "price": "min_price ASC, b.book_id",
        # 折扣最多：最低二手價 ÷ 定價 越小越前面；沒有定價的排最後
        "discount": "(b.list_price IS NULL), MIN(i.price) / b.list_price ASC, b.book_id",
    }[sort]
    # GROUP BY 一本書一列：COUNT 算有幾件在賣、MIN 取最低價、MAX 取最近上架時間
    books = query(
        f"""SELECT b.book_id, b.isbn, b.title, b.author, b.publisher, b.list_price, b.cover_url,
                   COUNT(*) AS on_sale, MIN(i.price) AS min_price, MAX(i.created_at) AS latest
            {from_where}
            GROUP BY b.book_id
            ORDER BY {order_by}
            LIMIT %s OFFSET %s""",
        params + [PER_PAGE, (page - 1) * PER_PAGE],
    )
    return render_template("books/index.html", books=books, total=total, page=page, pages=pages,
                           q=q, sort=sort, sorts=SORTS, searched_isbn=searched_isbn)


# ---------------------------------------------------------
# 一本書的比價頁：書籍資料、所有在賣的商品（由便宜到貴）、過去的成交價
# ---------------------------------------------------------
@bp.route("/<int:book_id>")
def detail(book_id):
    book = query(f"SELECT {book_store.BOOK_COLUMNS} FROM book WHERE book_id = %s", (book_id,), one=True)
    if book is None:
        abort(404)

    # RANK() 視窗函數：依價格排名次，同價同名次；名次 1 的標「最低價」
    items = query(
        """SELECT v.item_id, v.title, v.price, v.item_condition, v.campus_name, v.created_at,
                  v.seller_id, v.seller_nickname, v.seller_rating, v.seller_rating_count, v.cover_path,
                  RANK() OVER (ORDER BY v.price) AS price_rank
             FROM v_item_card v
            WHERE v.book_id = %s AND v.status = 'available' AND v.seller_status = 'active'
            ORDER BY v.price, v.created_at DESC, v.item_id""",
        (book_id,),
    )
    # 這本書過去的成交紀錄（已完成的訂單）
    sold = query(
        """SELECT COUNT(*) AS n, ROUND(AVG(o.final_price)) AS avg_price,
                  MIN(o.final_price) AS min_price, MAX(o.final_price) AS max_price
             FROM orders o JOIN item i ON i.item_id = o.item_id
            WHERE i.book_id = %s AND o.status = 'completed'""",
        (book_id,), one=True,
    )
    return render_template("books/detail.html", book=book, items=items, sold=sold)
