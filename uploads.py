"""商品圖片上傳：檢查、存檔、刪檔。

安全措施：
1. 副檔名限制：只接受 jpg / jpeg / png / gif / webp。
2. 內容檢查：讀檔案開頭的「特徵位元組」（magic bytes），確認真的是圖片，
   避免有人把程式或網頁改名成 .jpg 上傳。
3. 大小限制：單張 5 MB；整個請求另有 MAX_CONTENT_LENGTH（超過 Flask 直接回 413）。
4. 隨機檔名：存檔用 secrets 產生的隨機名稱，不用使用者的原始檔名
   （避免檔名衝突、路徑穿越如 ../../app.py、或猜到別人的檔名）。
5. 資料庫只存相對於 static/ 的路徑，例如 uploads/3f2a...c9.jpg。
"""
import os
import secrets

from flask import current_app

# 檔頭特徵 → 存檔副檔名
SIGNATURES = [
    (b"\xff\xd8\xff", "jpg"),
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"GIF87a", "gif"),
    (b"GIF89a", "gif"),
]


def detect_image_type(head):
    """依檔頭判斷圖片格式，回傳副檔名；不是支援的圖片則回傳 None。"""
    for signature, ext in SIGNATURES:
        if head.startswith(signature):
            return ext
    # WebP：RIFF....WEBP
    if len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    return None


def file_size(storage):
    """上傳檔案的大小（位元組），讀完把指標移回開頭。"""
    stream = storage.stream
    stream.seek(0, os.SEEK_END)
    size = stream.tell()
    stream.seek(0)
    return size


def selected_files(request_files, field="images"):
    """取出使用者真的有選的檔案（沒選檔案時瀏覽器也會送一個空欄位）。"""
    return [f for f in request_files.getlist(field) if f and f.filename]


def validate_images(files, required=True):
    """檢查上傳的圖片。回傳 (每個檔案偵測到的副檔名 list, 錯誤訊息或 None)。"""
    cfg = current_app.config
    max_count = cfg["MAX_IMAGES_PER_ITEM"]
    max_mb = cfg["MAX_IMAGE_SIZE"] // (1024 * 1024)

    if required and not files:
        return [], "請至少上傳 1 張商品圖片。"
    if len(files) > max_count:
        return [], f"最多只能上傳 {max_count} 張圖片。"

    types = []
    for f in files:
        name = f.filename
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        if ext not in cfg["ALLOWED_IMAGE_EXTENSIONS"]:
            return [], f"「{name}」不是支援的格式，只接受 jpg、png、gif、webp。"
        if file_size(f) > cfg["MAX_IMAGE_SIZE"]:
            return [], f"「{name}」超過 {max_mb} MB。"
        head = f.stream.read(16)
        f.stream.seek(0)
        image_type = detect_image_type(head)
        if image_type is None:
            return [], f"「{name}」的內容不是圖片檔。"
        types.append(image_type)
    return types, None


def save_images(files, types):
    """把檔案用隨機檔名存到 static/uploads/，回傳資料庫要存的路徑 list。
    中途失敗會刪掉已存的檔案再丟出例外。"""
    folder = current_app.config["UPLOAD_FOLDER"]
    os.makedirs(folder, exist_ok=True)
    paths = []
    try:
        for f, ext in zip(files, types):
            filename = f"{secrets.token_hex(16)}.{ext}"
            f.save(os.path.join(folder, filename))
            paths.append(f"{os.path.basename(folder)}/{filename}")   # 例如 uploads/3f2a...c9.jpg
    except Exception:
        delete_images(paths)
        raise
    return paths


def delete_images(paths):
    """刪除圖片檔（paths 為資料庫存的 uploads/xxx 路徑）；檔案不存在就略過。"""
    static_root = os.path.dirname(current_app.config["UPLOAD_FOLDER"])
    for path in paths:
        try:
            os.remove(os.path.join(static_root, path))
        except FileNotFoundError:
            pass
