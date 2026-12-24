"""CSRF（跨站請求偽造）防護。

攻擊情境：你登入本站後，又打開某個惡意網頁，那個網頁偷偷送出一個表單到本站
（例如「刊登商品」「下單」），瀏覽器會自動帶上你的登入 cookie，本站就以為是你本人操作。

防護方式（Synchronizer Token）：
1. 每個 session 產生一組隨機 token，存在 session（伺服器簽章過的 cookie）裡。
2. 本站的每個表單都附一個隱藏欄位 csrf_token，內容就是這組 token。
3. 收到 POST 時，比對表單送來的 token 與 session 裡的是否相同；不同就拒絕（400）。
   惡意網站讀不到本站頁面內容，因此拿不到 token，偽造的表單就會被擋下。

用法：模板的 <form method="post"> 裡加上 {{ csrf_field() }}。
     JavaScript 送請求時，可改用 X-CSRFToken 標頭帶 token。
"""
import secrets

from flask import render_template, request, session
from markupsafe import Markup, escape

SESSION_KEY = "_csrf_token"
FORM_FIELD = "csrf_token"
HEADER = "X-CSRFToken"
PROTECTED_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def get_token():
    """取得這個 session 的 token；沒有就產生一組。"""
    token = session.get(SESSION_KEY)
    if not token:
        token = secrets.token_urlsafe(32)
        session[SESSION_KEY] = token
    return token


def csrf_field():
    """給模板用：輸出含 token 的隱藏欄位。"""
    return Markup(f'<input type="hidden" name="{FORM_FIELD}" value="{escape(get_token())}">')


def check_csrf():
    """每個請求開始前執行：會改變資料的請求必須帶正確的 token。"""
    if request.method not in PROTECTED_METHODS:
        return None
    expected = session.get(SESSION_KEY)
    sent = request.form.get(FORM_FIELD) or request.headers.get(HEADER)
    # compare_digest：比對時間固定，避免被用回應時間一個字一個字猜出 token
    if not expected or not sent or not secrets.compare_digest(expected, sent):
        return render_template("errors/csrf.html"), 400
    return None


def init_app(app):
    app.before_request(check_csrf)
    app.add_template_global(csrf_field)
    app.add_template_global(get_token, name="csrf_token")
