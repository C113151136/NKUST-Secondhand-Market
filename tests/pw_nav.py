import testenv  # noqa: F401  測試一律用獨立的測試資料庫（要排在載入 app、config 之前）
import os, sys
sys.path.insert(0, sys.argv[1]); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pwlib import BASE, browser, login, new_page, server, shot
from app import app
from db import execute, query
with app.app_context():
    uid = query("SELECT user_id FROM users WHERE email='c113151002@nkust.edu.tw'", one=True)["user_id"]
    mx = query("SELECT MAX(noti_id) m FROM notification", one=True)["m"]
    execute("INSERT INTO notification (user_id, type, content) VALUES (%s, 'order', '測試徽章位置')", (uid,))
errors = []
try:
    with server(), browser() as b:
        pm = new_page(b, errors, 390, 844); login(pm, "c113151002@nkust.edu.tw")
        pm.goto(BASE + "/"); pm.click(".navbar-toggler"); pm.wait_for_timeout(400)
        shot(pm, "nav_mobile", full=False)
        pd = new_page(b, errors, 1280, 200); login(pd, "c113151002@nkust.edu.tw")
        pd.goto(BASE + "/"); shot(pd, "nav_desktop", full=False)
        print("errors:", errors)
finally:
    with app.app_context():
        execute("DELETE FROM notification WHERE noti_id > %s", (mx,))
        execute("ALTER TABLE notification AUTO_INCREMENT = 1")
