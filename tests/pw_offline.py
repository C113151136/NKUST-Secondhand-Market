"""模擬沒有網路：擋掉所有不是本機的請求，檢查版面、圖示、下拉選單、彈出視窗、手機選單是否正常。"""
import testenv  # noqa: F401  測試一律用獨立的測試資料庫（要排在載入 app、config 之前）
import sys
from pwlib import BASE, server, browser, new_page, login, shot
tag = sys.argv[2] if len(sys.argv) > 2 else "x"
errors, external = [], []
results = []
def check(label, ok, detail=""):
    results.append(ok); print(("✅" if ok else "❌"), label, detail)
def offline(pg):
    def handler(route):
        url = route.request.url
        if url.startswith(BASE):
            route.continue_()
        else:
            external.append(url); route.abort()
    pg.context.route("**/*", handler)
STATUS_JS = """async () => {
  await document.fonts.ready;
  const flex = document.querySelector('.d-flex');
  return {
    bootstrapCss: flex ? getComputedStyle(flex).display === 'flex' : null,
    bootstrapJs: typeof window.bootstrap !== 'undefined',
    iconFont: [...document.fonts].some(f => f.family.replace(/["']/g, '') === 'bootstrap-icons' && f.status === 'loaded'),
  };
}"""
with server(), browser() as b:
    pg = new_page(b, errors); offline(pg)
    pg.goto(BASE + "/"); pg.wait_for_load_state("networkidle")
    st = pg.evaluate(STATUS_JS)
    check("Bootstrap 版面樣式有載入", st["bootstrapCss"] is True)
    check("Bootstrap 圖示字型有載入", st["iconFont"] is True)
    check("Bootstrap 的 JavaScript 有載入", st["bootstrapJs"] is True)
    print(shot(pg, f"offline_home_{tag}", full=False))
    login(pg, "c113151001@nkust.edu.tw")
    try:
        pg.click("nav .dropdown-toggle", timeout=3000); pg.wait_for_timeout(400)
        check("登入後的帳號下拉選單打得開（登出在裡面）", pg.locator("nav .dropdown-menu.show").count() == 1)
    except Exception as e:
        check("登入後的帳號下拉選單打得開（登出在裡面）", False, type(e).__name__)
    # 找一件別人賣的、可購買的商品，測「檢舉」彈出視窗
    pg.goto(BASE + "/search?q="); pg.wait_for_load_state("networkidle")
    hrefs = pg.locator(".card a.stretched-link").evaluate_all("els => els.map(e => e.getAttribute('href'))")
    opened = False
    for href in hrefs[:10]:
        pg.goto(BASE + href); pg.wait_for_load_state("networkidle")
        btn = pg.locator("[data-bs-target='#reportModal']")
        if btn.count():
            btn.first.click(); pg.wait_for_timeout(600)
            opened = pg.locator("#reportModal.show").count() == 1
            break
    check("商品頁的「檢舉」彈出視窗打得開", opened)
    m = new_page(b, errors, 390, 844); offline(m)
    m.goto(BASE + "/"); m.wait_for_load_state("networkidle")
    try:
        m.click(".navbar-toggler", timeout=3000); m.wait_for_timeout(600)
        check("手機版選單（☰）打得開", m.locator(".navbar-collapse.show").count() == 1)
    except Exception as e:
        check("手機版選單（☰）打得開", False, type(e).__name__)
check("沒有任何對外連線", not external, f"{len(set(external))} 個外部網址被擋：" + "、".join(sorted({u.split('/')[2] for u in external})))
check("沒有 JS 錯誤或伺服器錯誤", not errors, str(errors[:3]))
print(f"\n{sum(results)}/{len(results)} 通過")
