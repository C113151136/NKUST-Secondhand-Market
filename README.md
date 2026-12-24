# 高科大二手市集

國立高雄科技大學「網路資料庫程式設計」期末專題：只限本校學生使用的校園二手交易網站。

- 技術：Python 3 + Flask（Blueprint）、Jinja2 + Bootstrap 5、MySQL 8（PyMySQL，SQL 全部手寫，不用 ORM）
- Bootstrap 5.3.3 與 Bootstrap Icons 1.11.3 放在 `static/vendor/`（MIT 授權，附 LICENSE），不連外部 CDN，沒有網路也能完整使用
- 組員：陳瀅屹（組長）、林奕丞、顏良哲

## 安裝與啟動

1. 安裝 Python 3（3.9 以上）、MySQL 8.0 以上（建議 8.4 LTS）。
2. 在檔案總管對 **`run.bat`** 按兩下。它會呼叫 `setup_and_run.py`，第一次執行時自動完成：
   - 建立虛擬環境 `.venv`，安裝 `requirements.txt` 列的套件
   - 從 `.env.example` 產生 `.env`（`SECRET_KEY` 自動產生）
3. MySQL 的 root 有設密碼時，第一次會停在「MySQL 登入失敗：.env 的 DB_PASSWORD 是空的」：
   用記事本打開 `.env`，填入 MySQL 的密碼（`DB_PASSWORD`），存檔後再對 `run.bat` 按兩下。
4. 資料庫還沒建立時，會自動建立並填入測試資料，接著開啟 http://127.0.0.1:5000 。
   之後每次啟動都是對 `run.bat` 按兩下；資料庫已經有資料就保留，不會重建。

150 件範例商品都會附上封面照片，照片來自 Wikimedia Commons，來源與授權見 [sql/seed_images/CREDITS.md](sql/seed_images/CREDITS.md)。

| 指令 | 作用 |
|---|---|
| `run.bat --check` | 只做檢查與安裝，不啟動網站 |
| `run.bat --dev` | 連測試用的套件（`requirements-dev.txt`）一起安裝 |
| `run.bat --rebuild` | 刪掉資料庫重建並填入測試資料（要輸入 `YES` 才會執行） |
| `run.bat --no-browser` | 啟動網站但不自動開瀏覽器 |

**重建資料庫會刪掉整個 `secondhand_market` 資料庫，並清空 `static/uploads/` 的圖片。**
資料庫是空的、但 `static/uploads/` 已經有圖片時（例如重裝 MySQL 後還沒還原備份），`run.bat` 會先詢問，輸入 `YES` 才會建立新資料庫。

也可以不經過 `run.bat`，手動執行：

- 重建資料庫與測試資料：`.venv\Scripts\python sql\init_db.py --seed`
- 只替現有資料庫裡沒有圖的範例商品補照片、不動其他資料：`.venv\Scripts\python sql\seed.py --images-only`
- 只啟動網站：`.venv\Scripts\python app.py`

## 測試帳號（密碼都是 `password123`）

| 帳號 | 說明 |
|---|---|
| `admin@nkust.edu.tw` | 管理員（可進管理後台） |
| `c113151001@nkust.edu.tw` ～ `c113151029@nkust.edu.tw` | 一般會員 |
| `c113151030@nkust.edu.tw` | 已停權（無法登入） |

## 功能

| 分級 | 功能 |
|---|---|
| 基本 | 註冊（限 @nkust.edu.tw）、登入、登出；刊登／編輯／下架商品（1–5 張圖）；首頁；關鍵字搜尋（全文檢索）與分類、校區、狀況、價格篩選及排序；商品詳細頁；我的商品；下單（防止重複售出）→ 賣家接受／拒絕 → 取消 → 雙方確認面交完成；我的訂單；交易後互評與信用分數；個人頁、帳號設定（改暱稱、改密碼） |
| 進階 | 收藏與收藏清單；站內訊息（即時收發、記錄面交約定）；通知（導覽列未讀數）；檢舉；管理後台（處理檢舉、下架商品、停權／解除停權） |
| 加分 | 收藏商品降價通知；統計儀表板 |

## 使用到的資料庫技術

| 技術 | 用在哪裡 | 檔案 |
|---|---|---|
| 交易控制、`SELECT … FOR UPDATE` | 下單鎖定商品，兩人同時下單只有一人成功；接受／拒絕／取消／確認鎖定訂單 | `sql/procedures.sql`、`routes/orders.py` |
| 預存程序 | `sp_place_order`（下單）、`sp_confirm_order`（雙方確認完成） | `sql/procedures.sql` |
| 觸發程序 | 新增評價 → 更新信用分數；訂單完成 → 商品已售出；拒絕／取消 → 商品重新開放；降價 → 通知收藏者 | `sql/triggers.sql` |
| 檢視表 | `v_item_card`：商品＋封面＋賣家信用分數＋收藏數（首頁、搜尋、收藏、統計共用） | `sql/views.sql` |
| 索引 | `FULLTEXT … WITH PARSER ngram`（中文搜尋）、`(status, category_id, created_at)` 複合索引 | `sql/schema.sql` |
| CHECK 約束 | 價格 ≥ 0、評分 1–5、各種狀態代碼 | `sql/schema.sql` |
| GROUP BY 與視窗函數 | 分類成交量、每月成交累計 `SUM() OVER`、各分類熱門商品 `ROW_NUMBER() OVER (PARTITION BY …)`、賣家排行 `RANK()`、同商品被檢舉次數 `COUNT() OVER` | `routes/admin.py` |

## Demo 小技巧：兩個瀏覽器同時下單

把 `.env` 的 `ORDER_LOCK_DEMO_SECONDS` 改成 `5` 後重開網站，用兩個瀏覽器（或一般視窗＋無痕視窗）登入不同帳號，
對同一件商品同時按「我要買」：先按的人等約 5 秒後成功，後按的人會排隊等待，接著看到「手慢了！這件商品剛剛已被其他人預約」。
Demo 結束後記得改回 `0`。

## 專案結構

```
app.py              程式進入點
config.py           設定（讀取 .env）
db.py               資料庫連線與查詢輔助函式
csrf.py             CSRF 防護
uploads.py          圖片上傳檢查與存檔
routes/             auth、items、orders、users、messages、admin
templates/          Jinja2 模板
static/             CSS、上傳的圖片（uploads/）、Bootstrap 檔案（vendor/）
sql/                schema、procedures、triggers、views、init_db.py、seed.py
sql/seed_images/    範例商品的封面照片（38 張）與 CREDITS.md
run.bat             一鍵啟動（呼叫 setup_and_run.py）
setup_and_run.py    檢查環境、安裝缺少的套件、建立設定檔與資料庫，然後啟動網站
```
