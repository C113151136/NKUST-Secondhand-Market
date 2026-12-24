"""一鍵建立資料庫：依序執行 schema → procedures → triggers → views。

用法（在專案根目錄）：
    .venv\\Scripts\\python sql\\init_db.py           只建表（空資料庫）
    .venv\\Scripts\\python sql\\init_db.py --seed    建表後再產生示範資料（見 seed.py）

注意：會 DROP 掉整個 secondhand_market 資料庫重建，並清空 static/uploads/ 的圖片！
（自動測試用的是另一個資料庫和另一個圖片資料夾，由 tests/setup_test_db.py 建立，互不影響。）
"""
import os
import re
import sys

import pymysql

SQL_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(SQL_DIR))
from config import Config  # noqa: E402

SQL_FILES = ["schema.sql", "procedures.sql", "triggers.sql", "views.sql"]
SQL_DB_NAME = "secondhand_market"   # .sql 檔裡寫的資料庫名稱


def use_configured_name(statement):
    """.sql 檔裡寫的資料庫名稱是 secondhand_market；設定檔指定別的名稱時（自動測試用的測試資料庫），
    把 DROP DATABASE／CREATE DATABASE／USE 這三種語句裡的名稱換掉，其他語句不動。"""
    if Config.DB_NAME == SQL_DB_NAME:
        return statement
    if re.match(r"(DROP\s+DATABASE|CREATE\s+DATABASE|USE)\b", statement, re.IGNORECASE):
        return re.sub(rf"\b{SQL_DB_NAME}\b", Config.DB_NAME, statement)
    return statement


def split_statements(sql_text):
    """把 .sql 檔切成一句一句；支援 mysql 用戶端的 DELIMITER 指令。"""
    statements, buffer, delimiter = [], [], ";"
    for line in sql_text.splitlines():
        stripped = line.strip()
        if stripped.upper().startswith("DELIMITER "):
            delimiter = stripped.split(None, 1)[1]
            continue
        if not buffer and (stripped == "" or stripped.startswith("--")):
            continue
        buffer.append(line)
        if stripped.endswith(delimiter):
            statement = "\n".join(buffer).rstrip()
            statement = statement[: -len(delimiter)].strip()
            if statement:
                statements.append(statement)
            buffer = []
    if "\n".join(buffer).strip():
        statements.append("\n".join(buffer).strip())
    return statements


def run_sql_files():
    if not re.fullmatch(r"[A-Za-z0-9_]+", Config.DB_NAME):
        sys.exit("DB_NAME 只能用英文字母、數字和底線")
    conn = pymysql.connect(
        host=Config.DB_HOST,
        port=Config.DB_PORT,
        user=Config.DB_USER,
        password=Config.DB_PASSWORD,
        charset="utf8mb4",
        autocommit=True,
    )
    try:
        with conn.cursor() as cur:
            for name in SQL_FILES:
                with open(os.path.join(SQL_DIR, name), encoding="utf-8") as f:
                    statements = split_statements(f.read())
                for stmt in statements:
                    cur.execute(use_configured_name(stmt))
                print(f"✓ {name}（{len(statements)} 句）")
    finally:
        conn.close()


def clear_uploads():
    """資料庫重建後 item_image 是空的，static/uploads/ 裡的舊圖片都成了沒人用的檔案，一併刪除。"""
    folder = Config.UPLOAD_FOLDER
    if not os.path.isdir(folder):
        return 0
    removed = 0
    for name in os.listdir(folder):
        path = os.path.join(folder, name)
        if name != ".gitkeep" and os.path.isfile(path):
            os.remove(path)
            removed += 1
    return removed


if __name__ == "__main__":
    if not Config.DB_PASSWORD:
        print("提醒：.env 的 DB_PASSWORD 是空的，若 root 有密碼請先填入。")
    run_sql_files()
    print(f"資料庫 {Config.DB_NAME} 建立完成。")
    print(f"✓ 已清空 static/{os.path.basename(Config.UPLOAD_FOLDER)}/ 的舊圖片（{clear_uploads()} 個檔案）")
    if "--seed" in sys.argv:
        import seed

        seed.main()
