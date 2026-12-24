"""Playwright 共用工具：開測試伺服器、登入、截圖、確認畫面沒有 JS 錯誤。"""
import testenv  # noqa: F401  測試一律用獨立的測試資料庫（要排在載入 app、config 之前）
import contextlib, os, socket, subprocess, sys, time
from playwright.sync_api import sync_playwright

ROOT = sys.argv[1]
HERE = os.path.dirname(os.path.abspath(__file__))
BASE = "http://127.0.0.1:5077"
SHOTS = os.path.join(HERE, "shots")
PY = os.path.join(ROOT, ".venv", "Scripts", "python.exe")


@contextlib.contextmanager
def server():
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    log = open(os.path.join(HERE, "pw_server.log"), "w", encoding="utf-8")
    p = subprocess.Popen([PY, os.path.join(HERE, "pw_server.py"), ROOT], stdout=log, stderr=subprocess.STDOUT, env=env)
    try:
        for _ in range(100):
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", 5077)) == 0:
                    break
            time.sleep(0.1)
        else:
            raise RuntimeError("測試伺服器沒有啟動，請看 pw_server.log")
        yield
    finally:
        p.terminate()
        p.wait(10)
        log.close()


@contextlib.contextmanager
def browser():
    with sync_playwright() as pw:
        b = pw.chromium.launch(channel="msedge", headless=True)
        try:
            yield b
        finally:
            b.close()


def new_page(b, errors, width=1280, height=900):
    """每個使用者用自己的 context（各自的 cookie）；收集 JS 錯誤與 5xx 回應。"""
    ctx = b.new_context(viewport={"width": width, "height": height}, locale="zh-TW")
    pg = ctx.new_page()
    pg.on("pageerror", lambda e: errors.append(f"JS 錯誤：{e}"))
    pg.on("response", lambda r: errors.append(f"HTTP {r.status} {r.url}") if r.status >= 500 else None)
    pg.on("dialog", lambda d: d.accept())   # confirm() 一律按確定
    return pg


def login(pg, email, password="password123"):
    pg.goto(BASE + "/auth/login")
    pg.fill("input[name=email]", email)
    pg.fill("input[name=password]", password)
    pg.click("main form button[type=submit]")
    pg.wait_for_load_state()


def shot(pg, name, full=True):
    path = os.path.join(SHOTS, name + ".png")
    pg.screenshot(path=path, full_page=full)
    return path


def flash_text(pg):
    return " / ".join(pg.locator(".alert").all_inner_texts())
