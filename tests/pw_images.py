import testenv  # noqa: F401  測試一律用獨立的測試資料庫（要排在載入 app、config 之前）
import sys
from pwlib import BASE, server, browser, new_page, shot
errors, broken = [], []
with server(), browser() as b:
    pg = new_page(b, errors)
    for url in ["/", "/?page=2", "/search?q=&category=1", "/search?q=&category=3"]:
        pg.goto(BASE + url); pg.evaluate('window.scrollTo(0, document.body.scrollHeight)'); pg.wait_for_timeout(800); pg.wait_for_load_state("networkidle")
        # 檢查每張圖都真的載入成功（naturalWidth > 0）
        broken += pg.eval_on_selector_all("img", "els => els.filter(e => !e.complete || e.naturalWidth === 0).map(e => e.src)")
    pg.goto(BASE + "/"); pg.wait_for_load_state("networkidle"); print(shot(pg, "img_home", full=False))
    href = pg.locator(".card a[href*='/items/']").first.get_attribute("href")
    pg.goto(BASE + href); pg.wait_for_load_state("networkidle"); print(shot(pg, "img_detail", full=False))
    m = new_page(b, errors, 390, 844); m.goto(BASE + "/"); m.wait_for_load_state("networkidle"); print(shot(m, "img_mobile", full=False))
print("broken:", broken[:5], len(broken)); print("errors:", errors)
