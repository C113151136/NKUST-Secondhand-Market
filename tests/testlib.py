"""測試共用：自動帶 CSRF token 的測試客戶端（模擬「從本站頁面送出表單」）。"""
from flask.testing import FlaskClient


class CsrfClient(FlaskClient):
    def _token(self):
        with self.session_transaction() as s:
            token = s.get("_csrf_token")
        # 開一個有表單的頁面，讓伺服器產生 token（訪客首頁沒有表單，不會產生，所以要找有表單的頁面）
        for url in ("/", "/auth/login"):
            if token:
                break
            self.get(url)
            with self.session_transaction() as s:
                token = s.get("_csrf_token")
        assert token, "測試工具拿不到 CSRF token"
        return token

    def post(self, *args, **kwargs):
        data = kwargs.get("data")
        if isinstance(data, dict) and "csrf_token" not in data:
            kwargs["data"] = {**data, "csrf_token": self._token()}
        elif data is None and "headers" not in kwargs:
            kwargs["data"] = {"csrf_token": self._token()}
        return super().post(*args, **kwargs)


def use_csrf_client(app):
    app.test_client_class = CsrfClient


# ---- uploads 資料夾：測試前記錄、測試後刪掉新增的圖檔 ----
import os as _os


def uploads_snapshot(app):
    folder = app.config["UPLOAD_FOLDER"]
    return set(_os.listdir(folder))


def uploads_cleanup(app, before):
    folder = app.config["UPLOAD_FOLDER"]
    for name in set(_os.listdir(folder)) - before:
        _os.remove(_os.path.join(folder, name))
