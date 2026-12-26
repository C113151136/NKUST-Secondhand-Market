"""由同一個資料夾的 系統架構說明.md 產生 PDF，並把 figures.py 的圖轉成 images/ 的 PNG。

用法（在專案根目錄）：
    .venv\\Scripts\\python docs\\系統架構說明\\make_doc.py

- 文字只改 系統架構說明.md，圖只改 figures.py，改完執行一次，圖片和 PDF 就會一起更新。
- 需要 Playwright 與 Microsoft Edge（和 tests/ 的瀏覽器實測相同）。
- md 裡的 <!-- 換頁 --> 在網頁上看不到，只控制 PDF 從哪裡換頁。
"""
import html
import pathlib
import re
import sys
import tempfile

from playwright.sync_api import sync_playwright

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import figures  # noqa: E402

MD, PDF, IMAGES = HERE / "系統架構說明.md", HERE / "系統架構說明.pdf", HERE / "images"

CSS = """
@page { size: A4; margin: 12mm 12mm 14mm; }
:root { --ink:#1e293b; --muted:#64748b; --line:#dbe3ec; --brand:#0f4c81; }
* { box-sizing: border-box; }
body { margin:0; font-family:"Microsoft JhengHei","PingFang TC","Noto Sans TC",sans-serif; color:var(--ink);
       line-height:1.7; font-size:10.5pt; -webkit-print-color-adjust:exact; print-color-adjust:exact; }
h1 { font-size:22pt; margin:0 0 4px; color:var(--brand); }
.sub { color:var(--muted); margin:0 0 14px; }
h2 { font-size:15pt; margin:22px 0 10px; padding-bottom:5px; border-bottom:2px solid var(--brand); break-after:avoid; }
h3 { font-size:12pt; margin:16px 0 6px; break-after:avoid; }
p { margin:8px 0; }
.lead { break-after:avoid; }
.facts { display:grid; grid-template-columns:repeat(6,1fr); gap:10px; margin:12px 0 6px; }
.fact { border:1px solid var(--line); border-radius:10px; padding:8px 4px 6px; text-align:center; background:#f8fafc; }
.fact b { display:block; font-size:18pt; color:var(--brand); line-height:1.2; }
.fact span { font-size:9pt; color:var(--muted); }
figure { margin:12px 0 8px; break-inside:avoid; }
figure svg { width:100%; height:auto; display:block; }
figcaption { font-size:9.5pt; color:var(--muted); margin-top:6px; text-align:center; }
table { width:100%; border-collapse:collapse; font-size:9.5pt; margin:8px 0 6px; }
th, td { border:1px solid var(--line); padding:5px 8px; vertical-align:top; text-align:left; }
th { background:#eef3f8; font-weight:700; white-space:nowrap; }
td:first-child { white-space:nowrap; }
tr { break-inside:avoid; }
code { font-family:Consolas,"Courier New","Microsoft JhengHei",monospace; font-size:.92em; background:#eef2f6; padding:0 4px; border-radius:4px; }
ol, ul { margin:6px 0; padding-left:1.6em; }
li { margin:3px 0; }
blockquote { border-left:4px solid var(--brand); background:#f0f6fc; padding:8px 14px; border-radius:0 8px 8px 0; margin:12px 0; break-inside:avoid; }
blockquote p { margin:2px 0; }
hr { border:0; border-top:1px solid var(--line); margin:20px 0 8px; }
.pb { break-before:page; margin-top:0; }
""" + figures.CSS


# ---------------------------------------------------------------- Markdown → HTML（只支援這份文件用到的語法）
def inline(s):
    codes = []

    def keep(m):
        codes.append(f"<code>{html.escape(m.group(1))}</code>")
        return f"\0{len(codes) - 1}\0"

    s = re.sub(r"`([^`]+)`", keep, s)
    s = s.replace("<br>", "\1")
    s = html.escape(s, quote=False).replace("\1", "<br>")
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1", s)      # 連結在 PDF 裡只留文字
    return re.sub(r"\0(\d+)\0", lambda m: codes[int(m.group(1))], s)


def cells(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def table(lines):
    head, rows = cells(lines[0]), [cells(x) for x in lines[2:]]
    if all(re.fullmatch(r"\d+", c) for c in head):        # 最上面的數字卡
        return '<div class="facts">' + "".join(
            f"<div class='fact'><b>{n}</b><span>{inline(s)}</span></div>" for n, s in zip(head, rows[0])) + "</div>"
    bad = [r for r in rows if len(r) != len(head)]
    if bad:
        raise SystemExit(f"表格欄數不一致：{bad[0]}")
    return ("<table><thead><tr>" + "".join(f"<th>{inline(c)}</th>" for c in head) + "</tr></thead><tbody>"
            + "".join("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>" for r in rows) + "</tbody></table>")


def to_html(md):
    blocks = [b.strip("\n") for b in re.split(r"\n\s*\n", md.replace("\r\n", "\n")) if b.strip()]
    out, brk, used = [], False, []
    i = 0
    while i < len(blocks):
        b = blocks[i]
        first = b.split("\n")[0]
        cls = ' class="pb"' if brk else ""
        if b == "<!-- 換頁 -->":
            brk = True
            i += 1
            continue
        if brk and not first.startswith("#"):
            raise SystemExit(f"換頁後面要接標題：{first}")
        if m := re.fullmatch(r"(#{1,3}) (.+)", b):
            n = len(m.group(1))
            out.append(f"<h{n}{cls}>{inline(m.group(2))}</h{n}>")
        elif m := re.fullmatch(r"!\[[^\]]*\]\(images/([^)]+)\)", b):
            used.append(m.group(1))
            cap = re.fullmatch(r"\*(圖 .+)\*", blocks[i + 1])
            if not cap:
                raise SystemExit(f"{m.group(1)} 下面缺少圖說")
            out.append(f"<figure>{figures.FIGURES[m.group(1)]()}<figcaption>{inline(cap.group(1))}</figcaption></figure>")
            i += 1
        elif first.startswith("|"):
            out.append(table(b.split("\n")))
        elif re.match(r"(- |\d+\. )", first):
            tag = "ul" if first.startswith("- ") else "ol"
            items = re.split(r"\n(?=- |\d+\. )", b)
            out.append(f"<{tag}>" + "".join(
                f"<li>{inline(re.sub(r'^(- |[0-9]+[.] )', '', x).replace(chr(10), ''))}</li>" for x in items) + f"</{tag}>")
        elif first.startswith(">"):
            out.append("<blockquote><p>" + inline(re.sub(r"(?m)^> ?", "", b).replace("\n", "")) + "</p></blockquote>")
        elif b == "---":
            out.append("<hr>")
        else:
            c = "sub" if out and out[-1].startswith("<h1") else "lead" if b.endswith("：") else ""
            out.append(f'<p class="{c}">' + inline(b.replace("\n", "")) + "</p>")
        brk = False
        i += 1
    if used != list(figures.FIGURES):
        raise SystemExit(f"md 用到的圖和 figures.py 不一致：{used}")
    return ('<!DOCTYPE html><html lang="zh-Hant"><head><meta charset="utf-8"><title>高科大二手市集　系統架構說明</title>'
            f"<style>{CSS}</style></head><body>" + "\n".join(out) + "</body></html>")


def main():
    page_html = to_html(MD.read_text(encoding="utf-8"))
    IMAGES.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        # 圖片：寬 1000、2 倍解析度，放進簡報也清楚
        pg = browser.new_page(viewport={"width": 1040, "height": 900}, device_scale_factor=2)
        for name, draw in figures.FIGURES.items():
            pg.set_content(f"<style>{figures.CSS} body{{margin:0;background:#fff}} svg{{width:1000px;display:block}}</style>{draw()}")
            pg.locator("svg").first.screenshot(path=str(IMAGES / name))
        # PDF：圖用向量嵌入，放大不會糊
        src = pathlib.Path(tmp) / "doc.html"
        src.write_text(page_html, encoding="utf-8")
        pg.goto(src.as_uri())
        pg.pdf(path=str(PDF), format="A4", print_background=True, prefer_css_page_size=True,
               display_header_footer=True, header_template="<span></span>",
               footer_template='<div style="width:100%;text-align:center;font-size:8pt;color:#94a3b8;'
                               'font-family:Microsoft JhengHei">高科大二手市集　系統架構說明　'
                               '<span class="pageNumber"></span> / <span class="totalPages"></span></div>')
        browser.close()
    print("已更新", PDF.name, "與", len(figures.FIGURES), "張圖")


if __name__ == "__main__":
    main()
