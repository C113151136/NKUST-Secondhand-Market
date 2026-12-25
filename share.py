"""成果展示用：開一個臨時的公開網址，讓同學用手機掃 QR code 連進網站。

用法：對 share.bat 按兩下（它會先檢查環境，再執行這支程式）。關掉視窗或按 Ctrl+C 就停止開放。

做了哪些事：
  1. 用 waitress 啟動網站（127.0.0.1:5050）。平常 run.bat 用的是 Flask 的開發模式，出錯時會顯示程式碼，不能公開。
  2. 執行 tools/cloudflared.exe，由這台電腦主動連到 Cloudflare，取得 https://….trycloudflare.com 的臨時網址。
     不用在路由器開連接埠，別人也看不到家裡的 IP。
  3. 確認網址連得到之後，開啟 QR code 頁面。

網址每次執行都不一樣，程式一關就失效。
"""
import collections
import html
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser

import requests
import segno
import waitress

from app import app

ROOT = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.join(ROOT, "tools")
QR_PAGE = os.path.join(TOOLS_DIR, "qrcode.html")
CLOUDFLARED_DOWNLOAD = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"

HOST, PORT = "127.0.0.1", int(os.getenv("SHARE_PORT", "5050"))
THREADS = 32                    # 同時處理幾個請求
# cloudflared 會留著約 100 條連線重複使用，waitress 預設上限正好是 100，占滿後新的訪客就連不進來；
# 但也不能太多，Windows 上一個程式最多同時等 512 條連線
CONNECTION_LIMIT = 400
STATIC_CACHE_SECONDS = 3600     # 照片、CSS 讓手機快取一小時，不用每換一頁就重新問一次
START_TIMEOUT_SECONDS = 60      # 等 cloudflared 回報網址最多幾秒
REACHABLE_TIMEOUT_SECONDS = 150 # 等網址生效最多幾秒
REACHABLE_TIMES = 8             # 連續幾次都連得到，才算穩定


class ShareError(Exception):
    """使用者要自己處理才能繼續的問題；訊息會直接顯示在畫面上。"""


# ---------------------------------------------------------
# 網站（只給這台電腦連；外面的人經由 Cloudflare 進來）
# ---------------------------------------------------------
def port_in_use():
    try:
        with socket.create_connection((HOST, PORT), timeout=1):
            return True
    except OSError:
        return False


def start_site():
    if port_in_use():
        raise ShareError("已經開放中了，請先關掉之前的視窗。")
    app.debug = False
    app.config["SEND_FILE_MAX_AGE_DEFAULT"] = STATIC_CACHE_SECONDS
    # trusted_proxy：請求都是 cloudflared 轉進來的，訪客真正的 IP 在 X-Forwarded-For 的最後一個；
    # 不設定的話，每個人看起來都是 127.0.0.1，登入失敗的次數會算在一起
    server = waitress.create_server(
        app, host=HOST, port=PORT, threads=THREADS, connection_limit=CONNECTION_LIMIT, ident=None,
        trusted_proxy=HOST, trusted_proxy_count=1,
        trusted_proxy_headers={"x-forwarded-for", "x-forwarded-proto"}, clear_untrusted_proxy_headers=True,
    )
    threading.Thread(target=server.run, daemon=True).start()


# ---------------------------------------------------------
# 臨時網址
# ---------------------------------------------------------
def find_cloudflared():
    path = os.path.join(TOOLS_DIR, "cloudflared.exe")
    path = path if os.path.isfile(path) else shutil.which("cloudflared")
    if not path:
        raise ShareError(f"找不到 cloudflared。請下載 {CLOUDFLARED_DOWNLOAD}\n"
                         "  改名成 cloudflared.exe，放進專案的 tools 資料夾後再試一次。")
    return path


def open_tunnel(cloudflared):
    """啟動 cloudflared，等它回報網址並連上 Cloudflare。回傳 (行程, 網址)。"""
    process = subprocess.Popen(
        [cloudflared, "tunnel", "--no-autoupdate", "--url", f"http://{HOST}:{PORT}"],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, encoding="utf-8", errors="replace",
    )
    log, found = collections.deque(maxlen=15), {}
    ready = threading.Event()

    def read_log():     # 一直讀到結束，否則輸出塞滿時 cloudflared 會卡住
        for line in process.stderr:
            log.append(line.rstrip())
            match = re.search(r"https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com", line)
            if match:
                found.setdefault("url", match.group(0))
            if "Registered tunnel connection" in line:
                found["connected"] = True
            if len(found) == 2:
                ready.set()
        ready.set()

    threading.Thread(target=read_log, daemon=True).start()
    ready.wait(START_TIMEOUT_SECONDS)
    if len(found) < 2:
        close_tunnel(process)
        raise ShareError("無法取得臨時網址，請確認網路連線後再試一次。cloudflared 的訊息：\n  " + "\n  ".join(log))
    return process, found["url"]


def close_tunnel(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(5)
        except subprocess.TimeoutExpired:
            process.kill()


def wait_until_reachable(url):
    """等新網址生效。剛開通的一兩分鐘內，有時連得到、有時會出現連線錯誤，所以要連續多次成功才算數。

    先問 Cloudflare 的 DNS 有沒有這個網址，有了才真的連過去：
    太早連的話，家裡的路由器會記住「查無此網址」，好幾分鐘都連不上。"""
    host, deadline = url.split("//")[1], time.time() + REACHABLE_TIMEOUT_SECONDS
    in_dns, times = False, 0
    while time.time() < deadline:
        try:
            if not in_dns:
                answer = requests.get("https://1.1.1.1/dns-query", params={"name": host, "type": "A"},
                                      headers={"Accept": "application/dns-json"}, timeout=5).json()
                in_dns = bool(answer.get("Answer"))
            if in_dns:
                times = times + 1 if requests.get(url + "/auth/login", timeout=10).ok else 0
        except (requests.RequestException, ValueError):
            times = 0
        if times >= REACHABLE_TIMES:
            return True
        time.sleep(1)
    return False


# ---------------------------------------------------------
# QR code 頁面（投影給同學掃）
# ---------------------------------------------------------
QR_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-Hant"><head><meta charset="utf-8"><title>高科大二手市集 — 掃碼進站</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; min-height: 100vh; display: flex; align-items: center; justify-content: center; gap: 5vw; padding: 3vh 4vw;
         font-family: "Microsoft JhengHei", sans-serif; color: #1e293b; background: #f1f5f9; }}
  .qr {{ background: #fff; padding: 2vh; border-radius: 2vh; box-shadow: 0 4px 24px #0002; }}
  .qr svg {{ display: block; width: 72vh; height: 72vh; max-width: 48vw; max-height: 48vw; }}
  h1 {{ font-size: 6vh; margin: 0 0 1vh; color: #0f4c81; white-space: nowrap; }}
  p {{ font-size: 3.4vh; margin: 0 0 3vh; }}
  .url {{ font-family: Consolas, monospace; font-size: 2.8vh; background: #fff; border-radius: 1vh; padding: 1.2vh 1.6vh; overflow-wrap: anywhere; }}
  ul {{ font-size: 2.9vh; line-height: 1.8; padding-left: 1.2em; margin: 0; }}
</style></head><body>
<div class="qr">{svg}</div>
<div>
  <h1>高科大二手市集</h1>
  <p>用手機掃 QR code 進來逛逛</p>
  <p class="url">{url}</p>
  <ul>
    <li>不用註冊就能瀏覽、搜尋</li>
    <li>註冊用學校信箱，<b>不要用平常的密碼</b></li>
    <li>這是課程專題，商品都是示範資料</li>
  </ul>
</div>
</body></html>
"""


def write_qr_page(url):
    svg = segno.make(url, error="m").svg_inline(border=4, omitsize=True)
    os.makedirs(TOOLS_DIR, exist_ok=True)
    with open(QR_PAGE, "w", encoding="utf-8") as f:
        f.write(QR_TEMPLATE.format(svg=svg, url=html.escape(url)))


# ---------------------------------------------------------
def main():
    cloudflared = find_cloudflared()
    start_site()
    print("正在取得臨時網址，等它穩定後會自動開啟 QR code 頁面，最多約 3 分鐘…")
    process, url = open_tunnel(cloudflared)
    try:
        reachable = wait_until_reachable(url)
        write_qr_page(url)
        print(f"\n同學可以連進來了：{url}")
        if not reachable:
            print("（這台電腦還連不到這個網址，請先用手機的行動網路試試看。）")
        print("QR code 頁面已經開啟，投影出來給同學掃。\n\n展示期間不要關掉這個視窗。關掉視窗或按 Ctrl+C，網址就會失效。")
        if not os.getenv("SHARE_NO_BROWSER"):
            webbrowser.open("file:///" + QR_PAGE.replace("\\", "/"))
        while process.poll() is None:
            time.sleep(0.5)
        raise ShareError("臨時網址中斷了。請重新執行 share.bat（網址和 QR code 會換新的）。")
    except KeyboardInterrupt:
        print("\n已停止開放，網址失效了。")
    finally:
        close_tunnel(process)
        if os.path.exists(QR_PAGE):
            os.remove(QR_PAGE)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    try:
        main()
    except ShareError as error:
        print(f"[錯誤] {error}")
        sys.exit(1)
    except KeyboardInterrupt:
        sys.exit(0)
