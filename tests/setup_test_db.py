"""建立（或重建）自動測試用的資料庫 secondhand_market_test，圖片放在 static/uploads_test/。

用法：.venv\\Scripts\\python tests\\setup_test_db.py
裡面是 30 位假會員與 150 件商品（見 seed_fixture.py），和正式資料庫完全分開：
重建它不會動到正式資料，跑測試也不會改到正式資料。
"""
import testenv  # noqa: F401  一定要在載入 config 之前（改用測試資料庫）

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "sql"))
from config import Config  # noqa: E402
import init_db  # noqa: E402
import seed_fixture  # noqa: E402


def main():
    if Config.DB_NAME != testenv.TEST_DB_NAME or not Config.UPLOAD_FOLDER.endswith(testenv.TEST_UPLOAD_SUBDIR):
        sys.exit("設定不是測試資料庫，停止（避免清掉正式資料）")
    init_db.run_sql_files()
    removed = init_db.clear_uploads()
    os.makedirs(Config.UPLOAD_FOLDER, exist_ok=True)
    print(f"資料庫 {Config.DB_NAME} 建立完成；已清空 static/{testenv.TEST_UPLOAD_SUBDIR}/ 的舊圖片（{removed} 個檔案）")
    seed_fixture.main()


if __name__ == "__main__":
    main()
