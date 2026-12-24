"""用「沒有網路」的狀態跑完整 Demo 流程（pw_full.py）：每個分頁都擋掉非本機的請求。"""
import testenv  # noqa: F401  測試一律用獨立的測試資料庫（要排在載入 app、config 之前）
import os, runpy, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import pwlib
external = []
_orig = pwlib.new_page
def new_page(b, errors, *a, **k):
    pg = _orig(b, errors, *a, **k)
    def handler(route):
        if route.request.url.startswith(pwlib.BASE): route.continue_()
        else: external.append(route.request.url); route.abort()
    pg.context.route("**/*", handler)
    return pg
pwlib.new_page = new_page
try:
    runpy.run_path(os.path.join(HERE, "pw_full.py"), run_name="__main__")
finally:
    print("被擋下的對外連線：", len(external), sorted({u.split('/')[2] for u in external}))
