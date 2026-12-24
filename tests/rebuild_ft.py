import sys
sys.path.insert(0, sys.argv[1])
import pymysql
from config import Config as C

conn = pymysql.connect(host=C.DB_HOST, port=C.DB_PORT, user=C.DB_USER, password=C.DB_PASSWORD,
                       database=C.DB_NAME, charset="utf8mb4", autocommit=True)
cur = conn.cursor()
mode = sys.argv[2] if len(sys.argv) > 2 else "OFF"
cur.execute(f"SET SESSION innodb_ft_enable_stopword = {mode}")
cur.execute("ALTER TABLE item DROP INDEX ft_item_text")
cur.execute("ALTER TABLE item ADD FULLTEXT INDEX ft_item_text (title, description) WITH PARSER ngram")
print(f"已重建 ft_item_text（innodb_ft_enable_stopword = {mode}）")
