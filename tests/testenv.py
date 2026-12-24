"""測試環境：所有自動測試都用獨立的測試資料庫和圖片資料夾，不會碰到正式（Demo）的資料。

每個測試檔的第一個 import 都是這個模組，而且一定要排在載入 app 或 config 之前，
因為 config.py 是在被載入的那一刻讀取資料庫名稱的。

測試資料庫由 setup_test_db.py 建立（run_all.sh 每次會先重建一次）。
"""
import os

TEST_DB_NAME = "secondhand_market_test"
TEST_UPLOAD_SUBDIR = "uploads_test"      # 圖片放在 static/uploads_test/

os.environ["DB_NAME"] = TEST_DB_NAME
os.environ["UPLOAD_SUBDIR"] = TEST_UPLOAD_SUBDIR
