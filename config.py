"""專案設定：連線資訊從 .env 讀取（.env 不要交出去或上傳）。"""
import os

from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-only-change-me")

    # 登入 session 的 cookie：JavaScript 讀不到；其他網站發出的 POST 不會帶上它
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"

    # 資料庫
    DB_HOST = os.getenv("DB_HOST", "127.0.0.1")
    DB_PORT = int(os.getenv("DB_PORT", "3306"))
    DB_USER = os.getenv("DB_USER", "root")
    DB_PASSWORD = os.getenv("DB_PASSWORD", "")
    DB_NAME = os.getenv("DB_NAME", "secondhand_market")

    # 上傳圖片：存在 static/uploads/。自動測試會把 UPLOAD_SUBDIR 換成另一個資料夾，不和正式的圖片混在一起
    UPLOAD_FOLDER = os.path.join(BASE_DIR, "static", os.getenv("UPLOAD_SUBDIR", "uploads"))
    ALLOWED_IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "gif", "webp"}
    MAX_IMAGES_PER_ITEM = 5
    MAX_IMAGE_SIZE = 5 * 1024 * 1024  # 單張上限 5 MB
    # 單次請求上限：5 張 × 5 MB，再留 1 MB 給文字欄位；超過時 Flask 直接回 413
    MAX_CONTENT_LENGTH = MAX_IMAGES_PER_ITEM * MAX_IMAGE_SIZE + 1024 * 1024

    # 只允許本校信箱註冊
    SCHOOL_EMAIL_DOMAIN = "nkust.edu.tw"

    # Demo 同時下單用：下單時鎖住商品後停留的秒數（平常為 0）
    ORDER_LOCK_DEMO_SECONDS = int(os.getenv("ORDER_LOCK_DEMO_SECONDS", "0"))
