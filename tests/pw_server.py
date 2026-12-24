"""瀏覽器測試用伺服器：python pw_server.py <專案根目錄>，跑在 5077 埠（不開 debug，避免自動重載多開程序）。"""
import testenv  # noqa: F401  測試一律用獨立的測試資料庫（要排在載入 app、config 之前）
import os, sys
sys.path.insert(0, sys.argv[1]); os.chdir(sys.argv[1])
from app import app
app.run(port=5077, debug=False, threaded=True)
