"""資料庫連線的共用函式（PyMySQL，直接寫 SQL）。

每個 HTTP 請求用一條連線，存在 flask.g，請求結束時自動關閉。

用法：
    from db import query, execute

    items = query("SELECT * FROM v_item_card WHERE status = %s", ("available",))
    user  = query("SELECT * FROM users WHERE email = %s", (email,), one=True)
    new_id = execute("INSERT INTO favorite (user_id, item_id) VALUES (%s, %s)", (uid, iid))

注意：參數一律用 %s 佔位、以 tuple 傳入，不要用字串拼接（防 SQL Injection）。
"""
import pymysql
from flask import current_app, g


def get_db():
    """取得這個請求的連線；第一次呼叫時才建立。"""
    if "db" not in g:
        cfg = current_app.config
        g.db = pymysql.connect(
            host=cfg["DB_HOST"],
            port=cfg["DB_PORT"],
            user=cfg["DB_USER"],
            password=cfg["DB_PASSWORD"],
            database=cfg["DB_NAME"],
            charset="utf8mb4",
            cursorclass=pymysql.cursors.DictCursor,  # 查詢結果是 dict：row["title"]
            autocommit=False,
        )
    return g.db


def close_db(exc=None):
    """請求結束時關閉連線；發生例外時先 rollback。"""
    conn = g.pop("db", None)
    if conn is not None:
        if exc is not None:
            conn.rollback()
        conn.close()


def query(sql, args=(), one=False):
    """執行 SELECT，回傳 list[dict]；one=True 時回傳單筆 dict 或 None。"""
    with get_db().cursor() as cur:
        cur.execute(sql, args)
        return cur.fetchone() if one else cur.fetchall()


def execute(sql, args=()):
    """執行 INSERT / UPDATE / DELETE 並 commit，回傳新資料的自動編號（INSERT 時）。"""
    conn = get_db()
    with conn.cursor() as cur:
        cur.execute(sql, args)
        last_id = cur.lastrowid
    conn.commit()
    return last_id


def call_proc(name, args=()):
    """呼叫預存程序，回傳它 SELECT 出來的第一列（dict）。"""
    conn = get_db()
    with conn.cursor() as cur:
        placeholders = ", ".join(["%s"] * len(args))
        cur.execute(f"CALL {name}({placeholders})", args)
        row = cur.fetchone()
        while cur.nextset():  # 把 CALL 附帶的其他結果集讀完，連線才能繼續用
            pass
    conn.commit()
    return row


def init_app(app):
    app.teardown_appcontext(close_db)
