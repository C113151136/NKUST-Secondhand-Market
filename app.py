"""程式進入點。

啟動：.venv\\Scripts\\python app.py   → 瀏覽器打開 http://127.0.0.1:5000
"""
from flask import Flask, render_template

import csrf
import db
from config import Config


def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)

    db.init_app(app)
    csrf.init_app(app)  # 所有 POST 都要帶 CSRF token

    # 各功能模組（Blueprint）
    from routes.auth import bp as auth_bp
    from routes.items import bp as items_bp
    from routes.orders import bp as orders_bp
    from routes.users import bp as users_bp
    from routes.messages import bp as messages_bp
    from routes.admin import bp as admin_bp
    from routes.books import bp as books_bp
    app.register_blueprint(auth_bp)
    app.register_blueprint(items_bp)
    app.register_blueprint(orders_bp)
    app.register_blueprint(users_bp)
    app.register_blueprint(messages_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(books_bp)   # 教科書專區

    @app.errorhandler(400)
    def bad_request(e):
        return render_template("errors/http.html", code=400, title="請求格式錯誤",
                               message="送出的資料不完整或格式不對，請回上一頁重新操作。"), 400

    @app.errorhandler(403)
    def forbidden(e):
        return render_template("errors/http.html", code=403, title="沒有權限",
                               message="你不能操作這個頁面（例如編輯別人的商品）。"), 403

    @app.errorhandler(404)
    def not_found(e):
        return render_template("errors/http.html", code=404, title="找不到頁面",
                               message="這個頁面不存在，或商品已經下架。"), 404

    @app.errorhandler(413)
    def request_too_large(e):
        # 上傳總量超過 MAX_CONTENT_LENGTH：Flask 在讀取表單前就拒絕
        return render_template("errors/413.html"), 413

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=True)
