"""檢查這台電腦缺什麼，缺的套件自動裝好，然後啟動網站。

用法：對 run.bat 按兩下（它會呼叫這支程式），或在命令列執行：
    py setup_and_run.py              缺套件就安裝 → 啟動網站
    py setup_and_run.py --check      做完檢查與安裝就結束，不啟動網站
    py setup_and_run.py --dev        連測試用的套件（requirements-dev.txt）一起裝
    py setup_and_run.py --rebuild    刪掉資料庫重建並填入示範資料（會先問一次）
    py setup_and_run.py --share      檢查完改成執行 share.py，讓同學連進來（share.bat 用的就是這個）

一切正常時不顯示任何訊息，只有真的在安裝、建立東西或出錯時才會印出來。
套件清單以 requirements.txt 為準，這裡不另外寫一份；套件只裝進專案的 .venv，不動系統的 Python。
資料庫不存在或沒有資料時會自動建立；已經有資料就保留。
例外：資料庫是空的、但 static/uploads/ 已經有圖片時會先問一次，因為建立資料庫會清空那個資料夾
（例如重裝 MySQL 後、還沒還原備份的情況）。
"""
import argparse
import importlib
import importlib.metadata
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import webbrowser

ROOT = os.path.dirname(os.path.abspath(__file__))
VENV = os.path.join(ROOT, ".venv")
VENV_PY = os.path.join(VENV, "Scripts", "python.exe")
ENV_FILE = os.path.join(ROOT, ".env")
SQL_DIR = os.path.join(ROOT, "sql")
SQL_DB_NAME = "secondhand_market"  # sql/*.sql 裡寫死的資料庫名稱
MIN_PYTHON = (3, 9)
SITE = ("127.0.0.1", 5000)
MYSQL_DOWNLOAD = "https://dev.mysql.com/downloads/mysql/"

# 套件名稱和 import 名稱不同的才需要列；cryptography 要載入到編譯過的部分才算真的能用
IMPORT_NAMES = {
    "flask": "flask",
    "pymysql": "pymysql",
    "python-dotenv": "dotenv",
    "faker": "faker",
    "cryptography": "cryptography.fernet",
    "playwright": "playwright.sync_api",
    "beautifulsoup4": "bs4",
}


class SetupError(Exception):
    """使用者要自己處理才能繼續的問題；訊息會直接顯示在畫面上。"""


def run(*args):
    """在專案資料夾執行命令，回傳結束代碼。

    按 Ctrl+C 時子程式也會收到，這裡等它自己收尾結束後才跟著結束，不會留下沒關的行程。
    """
    process = subprocess.Popen(list(args), cwd=ROOT)
    interrupted = False
    while True:
        try:
            code = process.wait()
            break
        except KeyboardInterrupt:
            interrupted = True
    if interrupted:
        raise KeyboardInterrupt
    return code


def port_open(host, port):
    try:
        with socket.create_connection((host, port), timeout=2):
            return True
    except OSError:
        return False


# ---------- 虛擬環境 ----------

def in_venv():
    return os.path.normcase(os.path.realpath(sys.prefix)) == os.path.normcase(os.path.realpath(VENV))


def venv_works():
    if not os.path.isfile(VENV_PY):
        return False
    return subprocess.call([VENV_PY, "-c", "import pip"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) == 0


def ensure_venv():
    if sys.version_info < MIN_PYTHON:
        raise SetupError("需要 Python {}.{} 以上的版本：https://www.python.org/downloads/".format(*MIN_PYTHON))
    if venv_works():
        return
    print("正在建立虛擬環境（.venv）…")
    if run(sys.executable, "-m", "venv", VENV) != 0 or not venv_works():
        raise SetupError("無法建立 .venv。請刪掉 .venv 資料夾後再試一次。")


# ---------- 套件 ----------

def read_requirements(filename):
    """讀 requirements 檔，回傳 Requirement 清單；支援註解與 -r 引用。"""
    from pip._vendor.packaging.requirements import Requirement

    found = []
    with open(os.path.join(ROOT, filename), encoding="utf-8-sig") as f:
        for line in f:
            line = re.sub(r"(^|\s)#.*", "", line).strip()
            if line.startswith("-r "):
                found += read_requirements(line[3:].strip())
            elif line:
                found.append(Requirement(line))
    return found


def package_ok(req):
    """有安裝、版本符合、而且真的載入得了才算可以用。"""
    try:
        version = importlib.metadata.version(req.name)
    except importlib.metadata.PackageNotFoundError:
        return False
    if not req.specifier.contains(version, prereleases=True):
        return False
    # 另開行程實際載入：避免壞掉的套件影響這支程式，也不會讀到安裝前的快取
    module = IMPORT_NAMES.get(req.name.lower(), req.name.lower().replace("-", "_"))
    return subprocess.call([sys.executable, "-c", f"import {module}"], cwd=ROOT,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) == 0


def missing_packages(requirements):
    importlib.invalidate_caches()
    return [req for req in requirements if not package_ok(req)]


def ensure_packages(filename):
    requirements = read_requirements(filename)
    missing = missing_packages(requirements)
    if not missing:
        return
    print(f"正在安裝套件：{'、'.join(req.name for req in missing)}…")
    code = run(sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
               "--force-reinstall", *[str(req) for req in missing])
    if code != 0:
        raise SetupError("套件安裝失敗。請確認網路連線後再試一次。")
    if missing_packages(requirements):
        raise SetupError("有些套件還是無法使用。請刪掉 .venv 資料夾後再試一次。")


# ---------- 設定檔與資料庫 ----------

def ensure_env():
    if os.path.isfile(ENV_FILE):
        return
    with open(os.path.join(ROOT, ".env.example"), encoding="utf-8-sig") as f:
        text = f.read()
    text = re.sub(r"(?m)^SECRET_KEY=.*$", f"SECRET_KEY={secrets.token_hex(32)}", text)
    with open(ENV_FILE, "w", encoding="utf-8") as f:
        f.write(text)
    print("已建立設定檔（.env）。")


def mysql_service():
    """找出這台電腦的 MySQL 服務名稱（沒在執行的也算）；沒有安裝則回傳 None。"""
    result = subprocess.run(["sc", "query", "type=", "service", "state=", "all"],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding="utf-8", errors="replace")
    match = re.search(r"(?im)^SERVICE_NAME:\s*(\S*mysql\S*)", result.stdout)
    return match.group(1) if match else None


def offer_mysql_download():
    print("這台電腦沒有安裝 MySQL。")
    try:
        input("按 Enter 開啟下載頁面…")
    except EOFError:
        return
    webbrowser.open(MYSQL_DOWNLOAD)


def connect_mysql(cfg):
    import pymysql

    if not port_open(cfg.DB_HOST, cfg.DB_PORT):
        service = mysql_service()
        if service is None and cfg.DB_HOST in ("127.0.0.1", "localhost", "::1"):
            offer_mysql_download()
            raise SetupError(f"需要先安裝 MySQL：請從 {MYSQL_DOWNLOAD} 安裝 MySQL 8.4 LTS，\n"
                             "  再把 root 的密碼填進 .env（DB_PASSWORD），然後重新執行 run.bat。")
        hint = f"\n  請按 Win 鍵搜尋「服務」，找到 {service} 後按「啟動」。" if service else ""
        raise SetupError(f"連不上 MySQL（{cfg.DB_HOST}:{cfg.DB_PORT}）。{hint}")
    try:
        return pymysql.connect(host=cfg.DB_HOST, port=cfg.DB_PORT, user=cfg.DB_USER,
                               password=cfg.DB_PASSWORD, charset="utf8mb4", connect_timeout=5)
    except pymysql.err.OperationalError as e:
        if e.args[0] == 1045:
            problem = "不正確" if cfg.DB_PASSWORD else "是空的"
            raise SetupError(f"MySQL 登入失敗（使用者 {cfg.DB_USER}）：.env 的 DB_PASSWORD {problem}。\n"
                             "  請用記事本打開 .env，填入 MySQL 的密碼，存檔後再試一次。")
        raise SetupError(f"MySQL 連線失敗：{e}")


def expected_tables():
    """從 sql 檔讀出應該要有的資料表與檢視表。"""
    names = set()
    for filename in ("schema.sql", "views.sql"):
        with open(os.path.join(SQL_DIR, filename), encoding="utf-8") as f:
            names.update(re.findall(r"(?im)^\s*CREATE\s+(?:OR\s+REPLACE\s+)?(?:TABLE|VIEW)\s+`?(\w+)`?", f.read()))
    return {name.lower() for name in names}


def database_state(conn, name):
    """回傳 "empty"（沒有任何會員資料）、"incomplete"（有資料但缺表）或 "ready"。"""
    with conn.cursor() as cur:
        cur.execute("SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA = %s", (name,))
        existing = {row[0].lower() for row in cur.fetchall()}
        if not existing:
            return "empty"
        missing = expected_tables() - existing
        if "users" not in missing:
            cur.execute(f"SELECT COUNT(*) FROM `{name}`.`users`")
            if cur.fetchone()[0] == 0:
                return "empty"
    return "incomplete" if missing else "ready"


def build_database(cfg):
    if cfg.DB_NAME != SQL_DB_NAME:
        raise SetupError(f".env 的 DB_NAME 是「{cfg.DB_NAME}」，但 sql 檔只支援「{SQL_DB_NAME}」。\n"
                         f"  請把 DB_NAME 改回 {SQL_DB_NAME} 後再試一次。")
    print("正在建立資料庫與示範資料…")
    # init_db.py 自己的進度訊息先收起來，失敗時才顯示
    result = subprocess.run([sys.executable, os.path.join(SQL_DIR, "init_db.py"), "--seed"], cwd=ROOT,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace")
    if result.returncode != 0:
        print(result.stdout)
        raise SetupError("資料庫建立失敗，請看上面的訊息。")


def confirm_rebuild():
    print("這會刪除所有會員、商品、訂單和上傳的圖片，而且無法復原。")
    try:
        answer = input("要繼續請輸入 YES：")
    except EOFError:
        answer = ""
    if answer.strip() != "YES":
        raise SetupError("已取消重建，沒有改動任何東西。")


def uploaded_images(cfg):
    """static/uploads/ 裡的圖片數量；算法和 sql/init_db.py 的 clear_uploads() 一致（.gitkeep 不算）。"""
    folder = cfg.UPLOAD_FOLDER
    if not os.path.isdir(folder):
        return 0
    return sum(1 for name in os.listdir(folder)
               if name != ".gitkeep" and os.path.isfile(os.path.join(folder, name)))


def confirm_build_over_uploads(cfg):
    """資料庫是空的、但 static/uploads/ 已經有圖片時先問一次。

    建立資料庫（init_db.py）會清空 static/uploads/。全新安裝時那裡沒有圖片，不會問；
    會問的情況是資料庫不見了但圖片還在，例如重裝 MySQL 後還沒還原備份，這時直接重建會把圖片刪掉。
    """
    count = uploaded_images(cfg)
    if count == 0:
        return
    print(f"資料庫是空的，但 static/uploads/ 裡已經有 {count} 張圖片。")
    print("建立新資料庫會刪除這些圖片。")
    print("如果有資料庫備份，請先還原，再重新執行 run.bat。")
    try:
        answer = input("仍然要建立新資料庫請輸入 YES：")
    except EOFError:
        answer = ""
    if answer.strip() != "YES":
        raise SetupError("沒有改動任何東西：資料庫仍是空的，圖片也都保留。")


def ensure_database(rebuild):
    from config import Config

    conn = connect_mysql(Config)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT VERSION()")
            version = cur.fetchone()[0]
        if "mariadb" in version.lower() or int(version.split(".")[0]) < 8:
            raise SetupError(f"需要 MySQL 8.0 以上（目前是 {version}）。不支援 MariaDB／XAMPP。")
        state = database_state(conn, Config.DB_NAME)
    finally:
        conn.close()

    if state == "empty":
        confirm_build_over_uploads(Config)
        build_database(Config)
    elif rebuild:
        confirm_rebuild()
        build_database(Config)
    elif state == "incomplete":
        raise SetupError("資料庫裡有資料，但缺少部分資料表。\n"
                         "  如果不需要這些資料，請執行：run.bat --rebuild")


# ---------- 啟動 ----------

def open_browser_when_ready():
    for _ in range(60):
        if port_open(*SITE):
            webbrowser.open("http://{}:{}".format(*SITE))
            return
        time.sleep(0.5)


def start_site(browser):
    if port_open(*SITE):
        raise SetupError(f"{SITE[1]} 連接埠已經被使用，網站可能已經在執行了。")
    if browser:
        threading.Thread(target=open_browser_when_ready, daemon=True).start()
    return run(sys.executable, "app.py")


def main():
    parser = argparse.ArgumentParser(description="安裝缺少的套件，然後啟動網站。")
    parser.add_argument("--check", action="store_true", help="只做檢查與安裝，不啟動網站")
    parser.add_argument("--dev", action="store_true", help="連測試用的套件一起安裝")
    parser.add_argument("--rebuild", action="store_true", help="刪掉資料庫重建並填入示範資料（會先問一次）")
    parser.add_argument("--share", action="store_true", help="成果展示用：開臨時的公開網址，讓同學連進來")
    parser.add_argument("--no-browser", action="store_true", help="不自動開啟瀏覽器")
    args = parser.parse_args()

    if not in_venv():
        # 前半段用系統的 Python 準備 .venv，後半段改由 .venv 的 Python 執行同一支程式
        ensure_venv()
        return run(VENV_PY, os.path.abspath(__file__), *sys.argv[1:])

    ensure_packages("requirements-dev.txt" if args.dev else "requirements.txt")
    ensure_env()
    ensure_database(args.rebuild)
    if args.check:
        return 0
    if args.share:
        return run(sys.executable, "share.py")
    return start_site(not args.no_browser)


if __name__ == "__main__":
    os.environ["PYTHONIOENCODING"] = "utf-8"  # 子程式的輸出（例如網址裡的中文）統一用 UTF-8
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    try:
        sys.exit(main())
    except SetupError as error:
        print(f"[錯誤] {error}")
        sys.exit(1)
    except KeyboardInterrupt:
        sys.exit(0)
