"""系統架構說明的 5 張圖（SVG）。由 make_doc.py 匯入：轉成 images/ 的 PNG，並直接嵌進 PDF。"""
import html

E = html.escape
LINE = "#475569"
G = {  # 資料表分組顏色：(邊框, 淺底)
    "member": ("#2563eb", "#dbeafe"),
    "goods": ("#16a34a", "#dcfce7"),
    "trade": ("#ea580c", "#ffedd5"),
    "msg": ("#7c3aed", "#ede9fe"),
}
PROC = ("#1d4ed8", "#dbeafe")  # 預存程序：藍
TRIG = ("#c2410c", "#ffedd5")  # 觸發程序：橘

CSS = """
svg text { font-family:"Microsoft JhengHei","PingFang TC","Noto Sans TC",sans-serif; fill:#1e293b; }
svg .zt { font-size:16px; font-weight:700; }
svg .bt { font-size:15px; font-weight:700; }
svg .bt2 { font-size:13.5px; font-weight:700; }
svg .bh { font-size:12.5px; font-weight:700; fill:#0369a1; }
svg .bs { font-size:12.5px; fill:#334155; }
svg .note { font-size:11.5px; fill:#64748b; }
svg .al { font-size:12px; font-weight:700; fill:#0f172a; }
svg .mono, svg .tn, svg .fld, svg .rl, svg .sc { font-family:Consolas,"Courier New","Microsoft JhengHei",monospace; }
svg .b { font-weight:700; }
svg .tn { font-size:13px; font-weight:700; }
svg .tz { font-size:11.5px; fill:#475569; }
svg .fld { font-size:11.5px; }
svg .pk { font-size:10px; font-weight:700; fill:#b45309; }
svg .fk { font-size:10px; font-weight:700; fill:#64748b; }
svg .uk { font-size:10px; font-weight:700; fill:#0f766e; }
svg .rl { font-size:10.5px; fill:#64748b; }
svg .st { font-size:14px; font-weight:700; }
svg .sc { font-size:11px; fill:#64748b; }
"""


# ---------------------------------------------------------------- 基本圖形
def t(x, y, s, cls="", anchor="start", fill=None, size=None, weight=None, raw=False):
    a = [f'x="{x:g}"', f'y="{y:g}"']
    if cls:
        a.append(f'class="{cls}"')
    if anchor != "start":
        a.append(f'text-anchor="{anchor}"')
    st = []
    if fill:
        st.append(f"fill:{fill}")
    if size:
        st.append(f"font-size:{size}px")
    if weight:
        st.append(f"font-weight:{weight}")
    if st:
        a.append(f'style="{";".join(st)}"')
    return f'<text {" ".join(a)}>{s if raw else E(s)}</text>'


def r(x, y, w, h, fill="#fff", stroke=LINE, rx=8, sw=1.4, dash=None):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    return (f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" rx="{rx}" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{d}/>')


def ln(x1, y1, x2, y2, start=None, end=None, color=LINE, sw=1.5, dash=None):
    a = f' marker-start="url(#{start})"' if start else ""
    b = f' marker-end="url(#{end})"' if end else ""
    d = f' stroke-dasharray="{dash}"' if dash else ""
    return (f'<line x1="{x1:g}" y1="{y1:g}" x2="{x2:g}" y2="{y2:g}" stroke="{color}" '
            f'stroke-width="{sw}"{d}{a}{b}/>')


def chip(cx, cy, label, color):
    w = len(label) * 12 + 16
    return (r(cx - w / 2, cy - 10, w, 20, fill=color[1], stroke=color[0], rx=10, sw=1)
            + t(cx, cy + 4.5, label, anchor="middle", fill=color[0], size=11.5, weight=700))


def num(cx, cy, n):
    return (f'<circle cx="{cx:g}" cy="{cy:g}" r="9" fill="#0f4c81"/>'
            + t(cx, cy + 4, str(n), anchor="middle", fill="#fff", size=11.5, weight=700))


def badge_label(cx, y, n, label):
    """圓形編號＋文字，整組以 cx 置中。"""
    w = 18 + 4 + len(label) * 12
    x0 = cx - w / 2
    return num(x0 + 9, y - 4, n) + t(x0 + 22, y, label, cls="al")


def arrow_defs(p):
    return (f'<defs><marker id="{p}arw" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="9" '
            f'markerHeight="9" markerUnits="userSpaceOnUse" orient="auto-start-reverse">'
            f'<path d="M0,0 L10,5 L0,10 z" fill="{LINE}"/></marker></defs>')


def box(x, y, w, h, lines, stroke=LINE, fill="#fff", dash=None, first="mono b", first_size=13.5, gap=18):
    """方框＋置中的幾行字，第一行是標題；整組在框裡上下置中。"""
    o = [r(x, y, w, h, fill=fill, stroke=stroke, dash=dash)]
    top = y + (h - (len(lines) - 1) * gap) / 2 + 5
    for i, s in enumerate(lines):
        o.append(t(x + w / 2, top + i * gap, s, cls=first if i == 0 else "bs", anchor="middle",
                   size=first_size if i == 0 else None))
    return "\n".join(o)


# ---------------------------------------------------------------- 圖 1 系統架構
def fig_arch():
    o = ['<svg viewBox="0 0 1000 520" role="img" aria-label="系統架構圖">', arrow_defs("a")]
    # 使用者端
    o += [r(10, 10, 176, 500, fill="#f8fafc", stroke="#94a3b8", rx=12),
          t(98, 37, "使用者端", cls="zt", anchor="middle"),
          box(24, 54, 148, 100, ["瀏覽器", "電腦或手機", "訪客・會員・管理員"], "#64748b", first="bt", first_size=15, gap=23),
          box(24, 172, 148, 196, ["看到的畫面", "HTML 網頁", "Bootstrap 5 版面", "JavaScript 自動更新：",
                                  "聊天室每 3 秒", "未讀數字每 5 秒"], "#64748b", first="bt", first_size=15, gap=25),
          t(98, 402, "Bootstrap 檔案放在本機，", cls="note", anchor="middle"),
          t(98, 420, "沒有網路也能使用", cls="note", anchor="middle")]
    # 網站伺服器
    x0, cw = 278, 109
    o += [r(262, 10, 492, 500, fill="#f0f9ff", stroke="#0284c7", rx=12),
          t(508, 37, "網站伺服器：Flask（Python 3）", cls="zt", anchor="middle"),
          box(x0, 54, 226, 54, ["app.py　程式進入點", "載入設定、註冊 7 個模組"], "#0284c7", first="bt2", gap=20),
          box(x0 + 234, 54, 226, 54, ["config.py ＋ .env", "資料庫帳密、密鑰等設定"], "#0284c7", first="bt2", gap=20),
          r(x0, 122, 460, 36, fill="#e0f2fe", stroke="#0284c7", rx=6, dash="5 3"),
          t(508, 145, "每個請求先檢查：csrf.py 擋偽造表單・登入與權限", cls="bs", anchor="middle"),
          t(x0, 184, "routes/　7 個功能模組（Blueprint）", cls="bh")]
    for i, m in enumerate([("auth", "註冊・登入", "登出"), ("items", "商品・搜尋", "收藏・檢舉"),
                           ("orders", "下單・訂單", "面交・評價"), ("books", "教科書專區", "ISBN・比價")]):
        o.append(box(x0 + i * (cw + 8), 194, cw, 70, list(m), "#38bdf8"))
    for i, m in enumerate([("users", "個人頁", "帳號設定"), ("messages", "站內訊息", "通知"),
                           ("admin", "管理後台", "檢舉處理・統計")]):
        o.append(box(x0 + i * 156, 274, 148, 70, list(m), "#38bdf8"))
    o.append(t(x0, 372, "各模組共用的程式", cls="bh"))
    for i, m in enumerate([("templates/", "36 個 Jinja2", "畫面模板"), ("db.py", "資料庫連線", "手寫 SQL"),
                           ("uploads.py", "照片檢查", "與存檔"), ("crawler/", "爬蟲：用 ISBN", "抓書籍資料")]):
        o.append(box(x0 + i * (cw + 8), 382, cw, 70, list(m), "#0284c7"))
    o += [t(x0, 480, "books.py：查書時先找資料庫的 book 表，沒有這本書才呼叫爬蟲", cls="note")]
    # 資料儲存
    o += [r(830, 10, 160, 370, fill="#fffbeb", stroke="#d97706", rx=12),
          t(910, 37, "資料儲存", cls="zt", anchor="middle"),
          r(842, 54, 136, 216, stroke="#d97706"),
          t(910, 80, "MySQL 8.4", cls="bt", anchor="middle"),
          ln(856, 94, 964, 94, color="#fcd34d", sw=1)]
    for i, s in enumerate(["13 張資料表", "2 個預存程序", "3 個觸發程序", "1 個檢視表", "全文索引（中文）", "交易控制與鎖定"]):
        o.append(t(910, 118 + i * 27, s, cls="bs", anchor="middle"))
    o += [box(842, 286, 136, 80, ["static/uploads/", "商品照片檔", "資料庫只存路徑"], "#d97706", first_size=12.5, gap=21),
          r(830, 396, 160, 114, fill="#fdf2f8", stroke="#be185d", rx=12, dash="6 4"),
          t(910, 422, "外部網站", cls="zt", anchor="middle"),
          box(842, 436, 136, 60, ["三民網路書店", "書名・作者・定價"], "#be185d", first="bt2", gap=21)]
    # 箭頭
    o += [ln(188, 88, 260, 88, end="aarw"), badge_label(224, 78, 1, "請求"),
          ln(260, 124, 188, 124, end="aarw"), t(224, 162, "回傳網頁", cls="al", anchor="middle"), num(224, 141, 4),
          ln(756, 122, 840, 122, end="aarw"), badge_label(792, 112, 2, "SQL"),
          ln(840, 162, 756, 162, end="aarw"), badge_label(792, 184, 3, "結果"),
          ln(756, 326, 840, 326, end="aarw"), t(792, 316, "存照片", cls="al", anchor="middle"),
          ln(756, 466, 840, 466, start="aarw", end="aarw"), t(792, 440, "查新書時", cls="al", anchor="middle"),
          t(792, 456, "才抓網頁", cls="al", anchor="middle"), "</svg>"]
    return "\n".join(o)


# ---------------------------------------------------------------- 圖 2 資料表關係圖
def er_defs():
    return ('<defs>'
            '<marker id="eone" viewBox="0 0 12 12" refX="0" refY="6" markerWidth="12" markerHeight="12" '
            'markerUnits="userSpaceOnUse" orient="auto"><path d="M5,0 L5,12" stroke="#475569" stroke-width="1.6"/></marker>'
            '<marker id="emany" viewBox="0 0 12 12" refX="12" refY="6" markerWidth="12" markerHeight="12" '
            'markerUnits="userSpaceOnUse" orient="auto"><path d="M0,6 L12,0 M0,6 L12,6 M0,6 L12,12" '
            'stroke="#475569" stroke-width="1.4" fill="none"/></marker>'
            '</defs>')


def tag_cls(tag):
    return {"P": "pk", "F": "fk", "U": "uk"}[tag[0]]


def wide_box(x, y, w, name, zh, rows, g):
    """橫的資料表（users、item）；rows 是一行或兩行欄位。"""
    s, l = G[g]
    h = 36 + 24 * len(rows)
    o = [r(x, y, w, h, fill=l, stroke="none", rx=6),
         f'<rect x="{x + 140}" y="{y}" width="{w - 146}" height="{h}" fill="#fff"/>',
         r(x + 160, y, w - 160, h, fill="#fff", stroke="none", rx=6),
         ln(x + 140, y, x + 140, y + h, color=s, sw=1),
         r(x, y, w, h, fill="none", stroke=s, rx=6, sw=1.6),
         t(x + 14, y + h / 2 - 4, name, cls="tn", size=14.5),
         t(x + 14, y + h / 2 + 16, zh, cls="tz", size=12.5)]
    for i, fields in enumerate(rows):
        cur, yy = x + 158, y + 34 + i * 24
        for f, tag in fields:
            o.append(t(cur, yy, f, cls="fld"))
            cur += len(f) * 6.35
            if tag:
                o.append(t(cur + 4, yy, tag, cls=tag_cls(tag)))
                cur += 4 + len(tag) * 7
            cur += 18
    return "\n".join(o)


def tbl_h(n):
    return 55 + 15 * n


def tbl(x, y, w, name, zh, fields, g, cols=1):
    """直的資料表；cols=2 時欄位分兩欄排。"""
    s, l = G[g]
    per = -(-len(fields) // cols)
    h, cw = tbl_h(per), w / cols
    o = [f'<path d="M{x},{y + 40} V{y + 6} Q{x},{y} {x + 6},{y} H{x + w - 6} Q{x + w},{y} {x + w},{y + 6} V{y + 40} Z" fill="{l}"/>',
         f'<rect x="{x}" y="{y + 40}" width="{w}" height="{h - 46}" fill="#fff"/>',
         ln(x, y + 40, x + w, y + 40, color=s, sw=1),
         r(x, y, w, h, fill="none", stroke=s, rx=6, sw=1.6),
         t(x + 8, y + 18, name, cls="tn"),
         t(x + 8, y + 34, zh, cls="tz")]
    for i, (f, tag) in enumerate(fields):
        xx, yy = x + (i // per) * cw, y + 58 + (i % per) * 15
        o.append(t(xx + 8, yy, f, cls="fld"))
        if tag:
            o.append(t(xx + cw - 7, yy, tag, cls=tag_cls(tag), anchor="end"))
    return "\n".join(o)


ROW = [
    ("notification", "通知", [("noti_id", "PK"), ("user_id", "FK"), ("type", ""), ("content", ""), ("is_read", ""), ("created_at", "")], "msg"),
    ("favorite", "收藏", [("user_id", "PK FK"), ("item_id", "PK FK"), ("created_at", "")], "goods"),
    ("orders", "訂單", [("order_id", "PK"), ("item_id", "FK"), ("buyer_id", "FK"), ("final_price", ""), ("status", ""), ("meet_time", ""),
                       ("meet_place", ""), ("buyer_confirmed", ""), ("seller_confirmed", ""), ("created_at", "")], "trade"),
    ("review", "評價", [("review_id", "PK"), ("order_id", "FK"), ("reviewer_id", "FK"), ("reviewee_id", "FK"), ("score", ""), ("comment", "")], "trade"),
    ("conversation", "對話", [("conv_id", "PK"), ("item_id", "FK"), ("buyer_id", "FK")], "msg"),
    ("message", "訊息", [("msg_id", "PK"), ("conv_id", "FK"), ("sender_id", "FK"), ("content", ""), ("is_read", ""), ("sent_at", "")], "msg"),
    ("report", "檢舉", [("report_id", "PK"), ("reporter_id", "FK"), ("item_id", "FK"), ("reason", ""), ("status", "")], "msg"),
]
USERS = [[("user_id", "PK"), ("email", "UK"), ("password_hash", ""), ("nickname", ""), ("rating_avg", ""),
          ("rating_count", ""), ("role", ""), ("status", ""), ("created_at", "")]]
ITEM = [[("item_id", "PK"), ("seller_id", "FK"), ("category_id", "FK"), ("campus_id", "FK"), ("book_id", "FK")],
        [("title", ""), ("description", ""), ("price", ""), ("item_condition", ""), ("status", ""),
         ("removed_by_admin", ""), ("created_at", "")]]
CATEGORY = [("category_id", "PK"), ("name", "UK")]
CAMPUS = [("campus_id", "PK"), ("name", "UK")]
IMAGE = [("image_id", "PK"), ("item_id", "FK"), ("file_path", ""), ("sort_order", "")]
BOOK = [("book_id", "PK"), ("isbn", "UK"), ("title", ""), ("author", ""), ("publisher", ""),
        ("publish_date", ""), ("list_price", ""), ("cover_url", ""), ("source_url", ""), ("fetched_at", "")]


def fig_er():
    top, item_y, low = 144, 420, 562
    item_b = item_y + 84
    o = ['<svg viewBox="0 0 1000 706" role="img" aria-label="資料表關係圖">', er_defs(),
         wide_box(20, 14, 960, "users", "會員", USERS, "member")]
    bottom = {}
    for i, (n, zh, f, g) in enumerate(ROW):
        o.append(tbl(22 + 140 * i, top, 116, n, zh, f, g))
        bottom[80 + 140 * i] = top + tbl_h(len(f))
    o.append(wide_box(20, item_y, 960, "item", "商品", ITEM, "goods"))
    o += [tbl(40, low, 140, "category", "分類", CATEGORY, "goods"),
          tbl(205, low, 140, "campus", "校區", CAMPUS, "goods"),
          tbl(370, low, 150, "item_image", "商品照片", IMAGE, "goods"),
          tbl(545, low, 240, "book", "書籍資料（爬蟲抓回來的）", BOOK, "goods", cols=2)]
    # users（一）→ 第二排（多）
    for cx, fk in [(80, "user_id"), (220, "user_id"), (360, "buyer_id"), (640, "buyer_id"), (780, "sender_id"), (920, "reporter_id")]:
        o += [ln(cx, 74, cx, top, start="eone", end="emany"), t(cx + 6, 107, fk, cls="rl")]
    o += [ln(490, 74, 490, top, start="eone", end="emany"), t(484, 122, "reviewer_id", cls="rl", anchor="end"),
          ln(510, 74, 510, top, start="eone", end="emany"), t(516, 107, "reviewee_id", cls="rl"),
          ln(150, 74, 150, item_y, start="eone", end="emany"), t(144, 394, "seller_id", cls="rl", anchor="end")]
    # item（一）→ 第二排（多）
    for cx in (220, 360, 640, 920):
        o += [ln(cx, item_y, cx, bottom[cx], start="eone", end="emany"), t(cx + 6, 394, "item_id", cls="rl")]
    o += [ln(418, 200, 442, 200, start="eone", end="emany"),   # orders → review
          ln(698, 200, 722, 200, start="eone", end="emany")]   # conversation → message
    # item 與第四排
    for cx, fk in [(110, "category_id"), (275, "campus_id"), (665, "book_id（不是書就留空）")]:
        o += [ln(cx, low, cx, item_b, start="eone", end="emany"), t(cx + 6, 538, fk, cls="rl")]
    o += [ln(445, item_b, 445, low, start="eone", end="emany"), t(451, 538, "item_id", cls="rl")]
    # 圖例
    o.append(r(808, low, 172, 130, fill="#f8fafc", stroke="#cbd5e1", rx=8))
    for i, (g, label) in enumerate([("member", "會員"), ("goods", "商品"), ("trade", "交易"), ("msg", "訊息與管理")]):
        x, y = 822 + (i % 2) * 62, low + 24 + (i // 2) * 22
        o += [r(x, y - 10, 14, 12, fill=G[g][1], stroke=G[g][0], rx=2, sw=1.2), t(x + 19, y, label, cls="bs", size=12)]
    o += [t(822, low + 71, "PK 主鍵　FK 外鍵", cls="bs", size=12), t(822, low + 91, "UK 不可重複", cls="bs", size=12),
          ln(824, low + 112, 864, low + 112, start="eone", end="emany"), t(872, low + 116, "一對多", cls="bs", size=12), "</svg>"]
    return "\n".join(o)


# ---------------------------------------------------------------- 圖 3 訂單狀態
def state_box(x, y, zh, code, line2, line3, kind, style):
    fill, stroke = style
    o = [r(x, y, 184, 92, fill=fill, stroke=stroke, rx=10, sw=1.6),
         t(x + 92, y + 28, f'<tspan class="st">{E(zh)}</tspan><tspan class="sc" dx="6">{E(code)}</tspan>',
           anchor="middle", raw=True),
         t(x + 92, y + 53, line2, cls="bs", anchor="middle")]
    if kind == "text":
        o.append(t(x + 92, y + 76, line3, cls="bs", anchor="middle"))
    else:
        o.append(chip(x + 92, y + 72, line3, kind))
    return "\n".join(o)


def fig_state():
    active, done, closed, rev = ("#eff6ff", "#3b82f6"), ("#f0fdf4", "#16a34a"), ("#f8fafc", "#94a3b8"), ("#fefce8", "#ca8a04")
    o = ['<svg viewBox="0 0 960 366" role="img" aria-label="訂單狀態圖">', arrow_defs("s"),
         r(10, 34, 110, 52, fill="#f1f5f9", stroke="#94a3b8", rx=26),
         t(65, 56, "買家按", cls="bs", anchor="middle"),
         t(65, 75, "「我要買」", cls="bs b", anchor="middle"),
         state_box(200, 14, "待賣家確認", "pending", "商品變成「已被預約」", "預存程序", PROC, active),
         state_box(470, 14, "已接受・待面交", "accepted", "商品仍是「已被預約」", "用站內訊息約面交", "text", active),
         state_box(766, 14, "已完成", "completed", "商品變成「已售出」", "觸發程序", TRIG, done),
         state_box(200, 224, "賣家已拒絕", "rejected", "商品回到「可購買」", "觸發程序", TRIG, closed),
         state_box(470, 224, "已取消", "cancelled", "商品回到「可購買」", "觸發程序", TRIG, closed),
         state_box(766, 224, "互相評價", "1～5 星", "更新被評者的信用分數", "觸發程序", TRIG, rev),
         ln(122, 60, 198, 60, end="sarw"),
         ln(386, 60, 468, 60, end="sarw"), t(427, 50, "賣家接受", cls="al", anchor="middle"),
         ln(656, 60, 764, 60, end="sarw"), t(710, 34, "雙方都按", cls="al", anchor="middle"),
         t(710, 50, "「面交完成」", cls="al", anchor="middle"), chip(710, 80, "預存程序", PROC),
         ln(290, 108, 290, 222, end="sarw"), t(282, 169, "賣家拒絕", cls="al", anchor="end"),
         ln(374, 108, 500, 222, end="sarw"), t(447, 156, "買家取消", cls="al"),
         ln(590, 108, 590, 222, end="sarw"), t(598, 169, "任一方取消", cls="al"),
         ln(858, 108, 858, 222, end="sarw"), t(866, 169, "交易完成後", cls="al"),
         chip(50, 348, "預存程序", PROC), t(90, 352, "網站呼叫資料庫裡寫好的程式", cls="bs"),
         chip(370, 348, "觸發程序", TRIG), t(410, 352, "資料表一有變化，資料庫自動處理", cls="bs"),
         "</svg>"]
    return "\n".join(o)


# ---------------------------------------------------------------- 圖 4 兩人同時下單
def step(x, y, w, lines, stroke, fill="#fff", dash=None, mono_line=None):
    o = [r(x, y, w, 52, fill=fill, stroke=stroke, rx=8, dash=dash)]
    if len(lines) == 1:
        o.append(t(x + w / 2, y + 31, lines[0], cls="bs b", anchor="middle"))
    else:
        o.append(t(x + w / 2, y + 22, lines[0], cls="bs b", anchor="middle"))
        o.append(t(x + w / 2, y + 41, lines[1], cls="mono bs" if mono_line == 1 else "bs", anchor="middle",
                   size=11.5 if mono_line == 1 else None))
    return "\n".join(o)


def fig_race():
    o = ['<svg viewBox="0 0 1000 316" role="img" aria-label="兩人同時下單的時間軸">', arrow_defs("r")]
    lanes = [(6, "#eff6ff", "#dbeafe", "同學 A", None), (98, "#fff7ed", "#ffedd5", "資料庫", "（商品這一列）"),
             (190, "#f5f3ff", "#ede9fe", "同學 B", None)]
    for y, bg, head, label, sub in lanes:
        o += [r(10, y, 980, 80, fill=bg, stroke="none", rx=10), r(10, y, 100, 80, fill=head, stroke="none", rx=10)]
        if sub:
            o += [t(60, y + 38, label, cls="bt", anchor="middle"), t(60, y + 58, sub, cls="note", anchor="middle")]
        else:
            o.append(t(60, y + 46, label, cls="bt", anchor="middle"))
    blue, orange, purple = "#3b82f6", "#ea580c", "#7c3aed"
    o += [step(125, 20, 150, ["按「我要買」"], blue),
          step(300, 20, 165, ["鎖住這件商品", "SELECT … FOR UPDATE"], blue, mono_line=1),
          step(490, 20, 180, ["確認還是「可購買」", "建立訂單、改成已被預約"], blue),
          step(695, 20, 150, ["完成交易、解鎖", "→ 預約成功"], blue),
          ln(275, 46, 298, 46, end="rarw"), ln(465, 46, 488, 46, end="rarw"), ln(670, 46, 693, 46, end="rarw"),
          step(125, 112, 150, ["狀態：可購買"], "#94a3b8"),
          r(300, 112, 545, 52, fill="#fed7aa", stroke=orange, rx=8),
          t(572, 134, "這一列被 A 鎖住", cls="bs b", anchor="middle"),
          t(572, 154, "其他人也要鎖這一列時，只能排隊等", cls="bs", anchor="middle"),
          step(870, 112, 115, ["狀態：已被預約"], orange),
          step(125, 204, 150, ["按「我要買」"], purple),
          r(300, 204, 545, 52, fill="#fff", stroke=purple, rx=8, dash="6 4"),
          t(572, 235, "也想鎖住同一件商品 → 排隊等待 A 解鎖", cls="bs b", anchor="middle"),
          step(870, 204, 115, ["讀到已被預約", "回覆「手慢了」"], purple),
          ln(275, 230, 298, 230, end="rarw"), ln(845, 230, 868, 230, end="rarw"),
          ln(857, 10, 857, 282, color="#0f4c81", sw=1.3, dash="4 3"),
          ln(125, 290, 985, 290, end="rarw"), t(60, 294, "時間", cls="bs b", anchor="middle"),
          t(857, 308, "A 解鎖的瞬間，B 才往下執行", cls="note", anchor="middle"),
          "</svg>"]
    return "\n".join(o)


# ---------------------------------------------------------------- 圖 5 用 ISBN 查書
def fig_isbn():
    blue, green, pink, gray = "#0284c7", "#16a34a", "#be185d", "#64748b"
    kw = dict(first="bt2", gap=20)
    o = ['<svg viewBox="0 0 1000 388" role="img" aria-label="用 ISBN 查書的流程">', arrow_defs("i"),
         box(10, 24, 180, 72, ["賣家輸入 ISBN", "按「帶入書籍資料」"], gray, **kw),
         box(228, 24, 180, 72, ["檢查號碼", "10 碼換算成 13 碼", "驗算檢查碼"], blue, **kw),
         box(446, 24, 180, 72, ["資料庫有這本書嗎？", "用 ISBN 查 book 表"], green, fill="#f0fdf4", **kw),
         box(806, 24, 184, 72, ["自動填好刊登表單", "書名、分類、說明", "並顯示定價"], blue, **kw),
         ln(192, 60, 226, 60, end="iarw"), ln(410, 60, 444, 60, end="iarw"),
         ln(628, 60, 804, 60, end="iarw"), t(716, 50, "有：直接用，不連網路", cls="al", anchor="middle"),
         # 沒有 → 爬蟲
         ln(536, 98, 536, 160, end="iarw"), t(544, 134, "沒有：呼叫爬蟲", cls="al"),
         r(396, 162, 280, 112, fill="#fff", stroke=blue),
         t(536, 186, "爬蟲　crawler/books.py", cls="bt2", anchor="middle"),
         num(420, 211, 1), t(436, 215, "搜尋頁：用 ISBN 找到商品編號", cls="bs"),
         num(420, 239, 2), t(436, 243, "商品頁：讀書名、作者、出版社、", cls="bs"),
         t(436, 262, "出版日、定價、封面網址", cls="bs"),
         r(40, 162, 210, 112, fill="#fdf2f8", stroke=pink, dash="6 4"),
         t(145, 199, "三民網路書店", cls="bt", anchor="middle"),
         t(145, 224, "外部網站", cls="bs", anchor="middle"),
         t(145, 246, "只抓公開的搜尋頁和商品頁", cls="bs", anchor="middle"),
         ln(394, 205, 252, 205, end="iarw"), t(323, 196, "要網頁", cls="al", anchor="middle"),
         ln(252, 235, 394, 235, end="iarw"), t(323, 254, "回傳 HTML", cls="al", anchor="middle"),
         box(730, 172, 170, 92, ["存進 book 表", "同一個 ISBN 只存一筆", "下次不必再抓"], green, fill="#f0fdf4", first="bt2", gap=22),
         ln(678, 218, 728, 218, end="iarw"), ln(850, 170, 850, 98, end="iarw"),
         # 失敗、刊登後
         box(396, 320, 280, 56, ["查不到或連不上書店", "提示清空 ISBN，自己填書名刊登"], gray, fill="#f8fafc", **kw),
         ln(536, 276, 536, 318, end="iarw", dash="5 4"),
         box(730, 320, 260, 56, ["刊登後", "顯示定價的幾折，並列入比價頁"], blue, fill="#f0f9ff", **kw),
         ln(948, 98, 948, 318, end="iarw"), "</svg>"]
    return "\n".join(o)


# 檔名 → 畫圖函式；檔名要和 系統架構說明.md 裡的圖片路徑一致
FIGURES = {
    "圖1_系統架構.png": fig_arch,
    "圖2_資料表關係.png": fig_er,
    "圖3_訂單狀態.png": fig_state,
    "圖4_兩人同時下單.png": fig_race,
    "圖5_用ISBN查書.png": fig_isbn,
}
