# 高科大二手市集

國立高雄科技大學「網路資料庫程式設計」期末專題：只限本校學生使用的校園二手交易網站。

- 技術：Python 3 + Flask（Blueprint）、Jinja2 + Bootstrap 5、MySQL 8（PyMySQL，SQL 全部手寫，不用 ORM）
- 爬蟲：`requests` + `BeautifulSoup`，用 ISBN 到網路書店抓書籍資料（見下方「爬蟲」）
- Bootstrap 5.3.3 與 Bootstrap Icons 1.11.3 放在 `static/vendor/`（MIT 授權，附 LICENSE），不連外部 CDN，沒有網路也能使用
  （只有教科書專區的書籍封面是書店的圖片，沒有網路時改顯示圖示）
- 組員：陳瀅屹（組長）、林奕丞、顏良哲

## 安裝與啟動

1. 安裝 Python 3（3.9 以上）、MySQL 8.0 以上（建議 8.4 LTS）。
2. 在檔案總管對 **`run.bat`** 按兩下。它會呼叫 `setup_and_run.py`，第一次執行時自動完成：
   - 建立虛擬環境 `.venv`，安裝 `requirements.txt` 列的套件
   - 從 `.env.example` 產生 `.env`（`SECRET_KEY` 自動產生）
3. MySQL 的 root 有設密碼時，第一次會停在「MySQL 登入失敗：.env 的 DB_PASSWORD 是空的」：
   用記事本打開 `.env`，填入 MySQL 的密碼（`DB_PASSWORD`），存檔後再對 `run.bat` 按兩下。
4. 資料庫還沒建立時，會自動建立並填入示範資料，接著開啟 http://127.0.0.1:5000 。
   之後每次啟動都是對 `run.bat` 按兩下；資料庫已經有資料就保留，不會重建。

示範資料是 3 個帳號和他們之間的 60 件商品、訂單、評價、訊息。每件商品都附封面照片，照片來自 Wikimedia Commons，來源與授權見 [sql/seed_images/CREDITS.md](sql/seed_images/CREDITS.md)。
書籍類的範例商品是 12 本真實存在的書，書名、作者、定價由爬蟲抓回來後存在 `sql/seed_books.json`，建立資料庫時不需要網路。

| 指令 | 作用 |
|---|---|
| `run.bat --check` | 只做檢查與安裝，不啟動網站 |
| `run.bat --dev` | 連測試用的套件（`requirements-dev.txt`）一起安裝 |
| `run.bat --rebuild` | 刪掉資料庫重建並填入示範資料（要輸入 `YES` 才會執行） |
| `run.bat --no-browser` | 啟動網站但不自動開瀏覽器 |

**重建資料庫會刪掉整個 `secondhand_market` 資料庫，並清空 `static/uploads/` 的圖片。**
資料庫是空的、但 `static/uploads/` 已經有圖片時（例如重裝 MySQL 後還沒還原備份），`run.bat` 會先詢問，輸入 `YES` 才會建立新資料庫。

也可以不經過 `run.bat`，手動執行：

- 重建資料庫與示範資料：`.venv\Scripts\python sql\init_db.py --seed`
- 只替現有資料庫裡沒有圖的範例商品補照片、不動其他資料：`.venv\Scripts\python sql\seed.py --images-only`
- 舊的資料庫（缺少後來才加的 `book` 表或欄位）不想重建時，補上新的表與欄位、不動現有資料：`.venv\Scripts\python sql\upgrade.py`。
  原本沒有 `book` 表的，再執行 `.venv\Scripts\python sql\seed.py --link-books` 把舊的範例書換成真實的書
- 單獨測試爬蟲：`.venv\Scripts\python -m crawler.books 9789861371955`
- 只啟動網站：`.venv\Scripts\python app.py`

## 讓別人用手機連進來（成果展示用）

對 `share.bat` 按兩下，會取得一個臨時的公開網址（`https://….trycloudflare.com`）並開啟 QR code 頁面，投影出來掃碼就能進站。
網站和資料庫仍在這台電腦上執行，不用設定路由器；關掉視窗，網址就失效，下次執行會換新的網址。

- 第一次使用前，下載 [cloudflared](https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe)，改名成 `cloudflared.exe` 放進 `tools/` 資料夾。
- 剛開通的網址要一兩分鐘才會穩定，建議提早 10 分鐘開好。Cloudflare 不保證臨時網址不中斷，只適合短時間展示。

## 自動測試

測試用的是另一個資料庫 `secondhand_market_test` 和另一個圖片資料夾 `static/uploads_test/`，
裡面是 30 位假會員與 150 件商品（`tests/seed_fixture.py`，用 Faker 產生），不會動到上面的示範資料。

- 全部跑一次：`bash tests/run_all.sh <專案資料夾>`（會先重建測試資料庫）
- 只重建測試資料庫：`.venv\Scripts\python tests\setup_test_db.py`

## 功能

| 分級 | 功能 |
|---|---|
| 基本 | 註冊（限 @nkust.edu.tw）、登入、登出；刊登／編輯／下架／重新上架商品（1–5 張圖；管理員下架的不能重新上架）；首頁；關鍵字搜尋（全文檢索）與分類、校區、狀況、價格篩選及排序；商品詳細頁；我的商品；下單（防止重複售出）→ 賣家接受／拒絕 → 取消 → 雙方確認面交完成；我的訂單；交易後互評與信用分數；個人頁、帳號設定（改暱稱、改密碼） |
| 進階 | 收藏與收藏清單；站內訊息（即時收發、記錄面交約定）；通知（導覽列未讀數）；檢舉；管理後台（處理檢舉、下架商品、停權／解除停權）；教科書專區（刊登時輸入 ISBN 自動帶入書名、作者、定價；商品卡與商品頁顯示二手價是定價的幾折；同一本書的比價頁 `/books/編號` 列出所有在賣的商品與過去成交價；`/books/` 依書瀏覽，可依最多人在賣、最新、最低價、折扣最多排序） |
| 加分 | 收藏商品降價通知；統計儀表板 |

## 爬蟲

刊登書籍時輸入 ISBN（書背條碼的 13 碼），按「帶入書籍資料」，系統會到網路書店查出書名、作者、出版社、出版日、定價、封面，自動填進表單。程式在 `crawler/books.py`。

- 資料來源是三民網路書店：先抓 ISBN 搜尋結果頁，用 BeautifulSoup 找出商品編號，再抓商品頁，讀頁面內嵌的書籍資料與定價文字。
- 抓過的書存在資料庫的 `book` 表，同一本書只會連出去一次；之後書店網站連不上也不影響已經抓過的書。
- 只在使用者查 ISBN 時才抓；每人每分鐘最多 10 次新的查詢；逾時只重試一次；使用預設的 User-Agent，不偽裝成瀏覽器。該站的 `robots.txt` 允許搜尋頁與商品頁。
- 封面只存圖片網址、不下載；商品頁與商品卡用的是賣家自己拍的照片。
- 進口書在書店標的是含運費的進口價，不適合拿來算折數，所以只有台灣出版的書（ISBN 978-957、978-986、978-626 開頭）才顯示折數。

## 使用到的資料庫技術

| 技術 | 用在哪裡 | 檔案 |
|---|---|---|
| 交易控制、`SELECT … FOR UPDATE` | 下單鎖定商品，兩人同時下單只有一人成功；接受／拒絕／取消／確認鎖定訂單 | `sql/procedures.sql`、`routes/orders.py` |
| 預存程序 | `sp_place_order`（下單）、`sp_confirm_order`（雙方確認完成） | `sql/procedures.sql` |
| 觸發程序 | 新增評價 → 更新信用分數；訂單完成 → 商品已售出；拒絕／取消 → 商品重新開放；降價 → 通知收藏者 | `sql/triggers.sql` |
| 檢視表 | `v_item_card`：商品＋封面＋賣家信用分數＋收藏數＋書的定價（首頁、搜尋、收藏、統計共用；用 `LEFT JOIN` 連到 `book`，不是書的商品也保留） | `sql/views.sql` |
| 把爬蟲結果存進資料表 | `book` 表以 ISBN 為 `UNIQUE`，查過的書不再重抓；`INSERT IGNORE` 處理兩人同時查同一本新書；`item.book_id` 外鍵連到書 | `sql/schema.sql`、`books.py` |
| 索引 | `FULLTEXT … WITH PARSER ngram`（中文搜尋）、`(status, category_id, created_at)` 複合索引 | `sql/schema.sql` |
| CHECK 約束 | 價格 ≥ 0、評分 1–5、各種狀態代碼 | `sql/schema.sql` |
| GROUP BY 與視窗函數 | 分類成交量、每月成交累計 `SUM() OVER`、各分類熱門商品 `ROW_NUMBER() OVER (PARTITION BY …)`、賣家排行 `RANK()`、同商品被檢舉次數 `COUNT() OVER` | `routes/admin.py` |
| GROUP BY 與視窗函數（教科書專區） | 每本書有幾人在賣、最低價、最近上架（`COUNT`、`MIN`、`MAX`）；比價頁用 `RANK() OVER (ORDER BY price)` 標出最低價；成交價的平均、最低、最高 | `routes/books.py` |

## 專案結構

```
NKUST-Secondhand-Market/
├── app.py                  程式進入點
├── config.py               設定（讀取 .env）
├── db.py                   資料庫連線與查詢輔助函式
├── csrf.py                 CSRF 防護
├── uploads.py              圖片上傳檢查與存檔
├── books.py                書籍資料：先查資料庫，沒有才呼叫爬蟲；折數的計算規則
├── crawler/
│   └── books.py            爬蟲：用 ISBN 到網路書店抓書籍資料
├── routes/                 各功能模組（Blueprint）
│   ├── auth.py             註冊、登入、登出
│   ├── items.py            商品、搜尋、收藏、檢舉
│   ├── orders.py           下單、訂單、面交完成、評價
│   ├── users.py            個人頁、帳號設定
│   ├── messages.py         站內訊息、通知
│   ├── admin.py            管理後台、統計儀表板
│   └── books.py            教科書專區、比價頁
├── templates/              Jinja2 模板
├── static/
│   ├── css/                樣式
│   ├── vendor/             Bootstrap 與圖示字型
│   └── uploads/            使用者上傳的商品照片
├── sql/
│   ├── schema.sql          資料表
│   ├── procedures.sql      預存程序
│   ├── triggers.sql        觸發程序
│   ├── views.sql           檢視表
│   ├── init_db.py          建立資料庫
│   ├── seed.py             產生示範資料
│   ├── upgrade.py          不清資料，替舊資料庫補上新的表與欄位
│   ├── fetch_seed_books.py 用爬蟲產生 seed_books.json
│   ├── seed_books.json     範例書籍的資料
│   ├── demo_accounts.example.json   示範帳號的範本
│   └── seed_images/        範例商品的封面照片與 CREDITS.md
├── tests/                  自動測試與瀏覽器實測（使用獨立的測試資料庫）
├── docs/                   系統架構說明
├── requirements.txt        需要的套件
├── run.bat                 一鍵啟動（呼叫 setup_and_run.py）
├── share.bat               成果展示用：開臨時的公開網址與 QR code（呼叫 share.py）
├── share.py                用正式伺服器啟動網站，並透過 Cloudflare 取得臨時網址
└── setup_and_run.py        檢查環境、安裝套件、建立設定檔與資料庫，然後啟動網站
```
