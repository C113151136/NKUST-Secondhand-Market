"""不清空資料的資料庫升級：把後來才加的表、欄位補到「已經有資料」的資料庫。

用法（在專案根目錄）：
    .venv\\Scripts\\python sql\\upgrade.py

- 全新安裝不需要執行：init_db.py 用的 schema.sql 已經包含這些表和欄位。
- 可以重複執行：每一項都先檢查，已經有了就跳過，不會動到現有資料。
"""
import os
import sys

import pymysql

SQL_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(SQL_DIR))
sys.path.insert(0, SQL_DIR)
from config import Config  # noqa: E402
from init_db import split_statements  # noqa: E402


def create_table_sql(table):
    """從 schema.sql 取出某張表的 CREATE TABLE，表的定義只寫在 schema.sql 一個地方。"""
    with open(os.path.join(SQL_DIR, "schema.sql"), encoding="utf-8") as f:
        for stmt in split_statements(f.read()):
            if stmt.split("(")[0].split() == ["CREATE", "TABLE", table]:
                return stmt
    raise SystemExit(f"schema.sql 裡找不到 {table} 的 CREATE TABLE")


def table_exists(cur, table):
    cur.execute(
        "SELECT 1 FROM information_schema.tables WHERE table_schema = %s AND table_name = %s",
        (Config.DB_NAME, table),
    )
    return cur.fetchone() is not None


def column_exists(cur, table, column):
    cur.execute(
        """SELECT 1 FROM information_schema.columns
            WHERE table_schema = %s AND table_name = %s AND column_name = %s""",
        (Config.DB_NAME, table, column),
    )
    return cur.fetchone() is not None


def main():
    conn = pymysql.connect(
        host=Config.DB_HOST, port=Config.DB_PORT, user=Config.DB_USER, password=Config.DB_PASSWORD,
        database=Config.DB_NAME, charset="utf8mb4", autocommit=True,
    )
    try:
        with conn.cursor() as cur:
            # 12/24 教科書專區：book 表、item.book_id
            if table_exists(cur, "book"):
                print("－ book 表已存在，跳過")
            else:
                cur.execute(create_table_sql("book"))
                print("✓ 新增 book 表")

            if column_exists(cur, "item", "book_id"):
                print("－ item.book_id 已存在，跳過")
            else:
                # 幫 item 加外鍵時 MySQL 會重建整張表，全文索引 ft_item_text 也跟著重建；
                # 重建前要先關停用詞，否則 iPad 這類含 a、i 的字會搜不到（原因見 schema.sql）。
                cur.execute("SET SESSION innodb_ft_enable_stopword = OFF")
                cur.execute(
                    """ALTER TABLE item
                         ADD COLUMN book_id INT NULL AFTER campus_id,
                         ADD CONSTRAINT fk_item_book FOREIGN KEY (book_id) REFERENCES book (book_id),
                         ADD INDEX idx_item_book (book_id, status)"""
                )
                print("✓ item 新增 book_id 欄位（外鍵指向 book）")

            # 12/25 重新上架：分辨商品是賣家自己下架的，還是管理員下架的
            if column_exists(cur, "item", "removed_by_admin"):
                print("－ item.removed_by_admin 已存在，跳過")
            else:
                cur.execute("SET SESSION innodb_ft_enable_stopword = OFF")   # 理由同上
                cur.execute(
                    """ALTER TABLE item
                         ADD COLUMN removed_by_admin BOOLEAN NOT NULL DEFAULT FALSE AFTER status"""
                )
                # 以前沒有記是誰下架的，從留下的紀錄推回來：有處理過的檢舉，或賣家收過「已被管理員下架」的通知
                marked = cur.execute(
                    """UPDATE item i
                          SET i.removed_by_admin = TRUE
                        WHERE i.status = 'removed'
                          AND (EXISTS (SELECT 1 FROM report r
                                        WHERE r.item_id = i.item_id AND r.status = 'resolved')
                            OR EXISTS (SELECT 1 FROM notification n
                                        WHERE n.user_id = i.seller_id AND n.type = 'admin'
                                          AND LOCATE(CONCAT('你的商品「', i.title, '」已被管理員下架'), n.content) = 1))"""
                )
                print(f"✓ item 新增 removed_by_admin 欄位（{marked} 件已下架的商品標為管理員下架）")

            # 檢視表每次都重建：views.sql 用的是 CREATE OR REPLACE VIEW，重複執行沒有副作用
            with open(os.path.join(SQL_DIR, "views.sql"), encoding="utf-8") as f:
                statements = [s for s in split_statements(f.read()) if not s.upper().startswith("USE ")]
            for stmt in statements:
                cur.execute(stmt)
            print(f"✓ 檢視表已更新（{len(statements)} 個）")
    finally:
        conn.close()
    print("資料庫升級完成，現有資料沒有變動。")


if __name__ == "__main__":
    main()
