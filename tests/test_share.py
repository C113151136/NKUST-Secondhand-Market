"""展示用啟動程式 share.py：只信任 cloudflared 轉來的 IP、不開除錯模式、QR code 頁面。
（真的開臨時網址要連外部網路，不在這裡測。）"""
import testenv  # noqa: F401  測試一律用獨立的測試資料庫（要排在載入 app、config 之前）
import http.client
import os
import re
import sys
import tempfile

os.environ["SHARE_PORT"] = "5077"
sys.path.insert(0, sys.argv[1])
os.chdir(sys.argv[1])

import requests

import share
from app import app
from flask import request
from routes import auth

results = []


def check(label, ok, detail=""):
    results.append((label, ok))
    print(("✅" if ok else "❌"), label, detail)


@app.route("/__ip")
def show_ip():
    return f"{request.remote_addr} {request.scheme}"


@app.route("/__boom")
def boom():
    raise RuntimeError("SECRET-DETAIL")


MEMBER = "c113151001@nkust.edu.tw"
tmp = tempfile.mkdtemp()

try:
    # ---- 網站 ----
    share.start_site()
    base = "http://127.0.0.1:5077"
    check("除錯模式關閉", app.debug is False)
    r = requests.get(base + "/__boom", timeout=10)
    check("程式出錯時不顯示程式碼", r.status_code == 500 and "SECRET-DETAIL" not in r.text and "Traceback" not in r.text)
    check("沒有經過轉送時是本機 IP", requests.get(base + "/__ip", timeout=10).text == "127.0.0.1 http")
    r = requests.get(base + "/__ip", timeout=10, headers={"X-Forwarded-For": "9.9.9.9", "X-Forwarded-Proto": "https"})
    check("讀得到訪客真正的 IP", r.text == "9.9.9.9 https", r.text)
    r = requests.get(base + "/__ip", timeout=10, headers={"X-Forwarded-For": "1.2.3.4, 9.9.9.9"})
    check("訪客自己偽造的 IP 不算", r.text.startswith("9.9.9.9 "), r.text)
    css = re.search(r'href="(/static/[^"]+\.css[^"]*)"', requests.get(base + "/", timeout=10).text).group(1)
    check("CSS、照片會讓瀏覽器快取", "max-age=3600" in requests.get(base + css, timeout=10).headers.get("Cache-Control", ""))
    try:
        share.start_site()
        check("重複開啟會提醒", False)
    except share.ShareError as e:
        check("重複開啟會提醒", "已經開放中" in str(e))

    # cloudflared 會留著約 100 條連線不斷；占滿時新的訪客還是要連得進來
    held = []
    for _ in range(150):
        conn = http.client.HTTPConnection("127.0.0.1", 5077, timeout=5)
        conn.request("GET", css)
        conn.getresponse().read()
        held.append(conn)
    check("已經有 150 條連線時，新的訪客還是連得進來", requests.get(base + "/auth/login", timeout=5).ok)
    for conn in held:
        conn.close()

    # ---- 登入失敗限制：分開計算每個訪客 ----
    def try_login(ip, password):
        s = requests.Session()
        s.headers["X-Forwarded-For"] = ip
        token = re.search(r'name="csrf_token" value="([^"]+)"', s.get(base + "/auth/login", timeout=10).text).group(1)
        return s.post(base + "/auth/login", data={"csrf_token": token, "email": MEMBER, "password": password}, timeout=10).status_code

    codes = [try_login("5.5.5.5", "bad-guess") for _ in range(auth.LOGIN_FAIL_LIMIT + 1)]
    check("同一個訪客連續猜錯會被擋", codes == [200] * auth.LOGIN_FAIL_LIMIT + [429], codes)
    check("被擋時輸入正確密碼也要等", try_login("5.5.5.5", "password123") == 429)
    check("帳號主人從別的地方登入不受影響", try_login("6.6.6.6", "password123") == 200)

    # ---- QR code 頁面 ----
    share.TOOLS_DIR, share.QR_PAGE = tmp, os.path.join(tmp, "qrcode.html")
    share.write_qr_page("https://example-test.trycloudflare.com")
    page = open(share.QR_PAGE, encoding="utf-8").read()
    check("QR code 頁面有圖和網址", "<svg" in page and "https://example-test.trycloudflare.com" in page)
finally:
    for name in os.listdir(tmp):
        os.remove(os.path.join(tmp, name))
    os.rmdir(tmp)
    print("\n已刪除臨時檔")

print(f"\n{sum(ok for _, ok in results)}/{len(results)} 通過")
