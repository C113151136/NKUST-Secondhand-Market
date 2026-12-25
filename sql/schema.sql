-- =========================================================
-- 高科大二手市集：資料表定義（MySQL 8.x）
-- 執行順序：schema.sql → procedures.sql → triggers.sql → views.sql
-- 一鍵執行：python sql/init_db.py
-- =========================================================

DROP DATABASE IF EXISTS secondhand_market;
CREATE DATABASE secondhand_market
    DEFAULT CHARACTER SET utf8mb4
    DEFAULT COLLATE utf8mb4_0900_ai_ci;
USE secondhand_market;

-- ---------------------------------------------------------
-- 1. users：會員（同一帳號可買可賣；role 區分管理員）
-- ---------------------------------------------------------
CREATE TABLE users (
    user_id       INT          AUTO_INCREMENT PRIMARY KEY,
    email         VARCHAR(100) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    nickname      VARCHAR(30)  NOT NULL,
    rating_avg    DECIMAL(3,2) NOT NULL DEFAULT 0.00,   -- 由觸發程序維護
    rating_count  INT          NOT NULL DEFAULT 0,      -- 由觸發程序維護
    role          VARCHAR(10)  NOT NULL DEFAULT 'member',
    status        VARCHAR(10)  NOT NULL DEFAULT 'active',
    created_at    DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT chk_users_role   CHECK (role IN ('member', 'admin')),
    CONSTRAINT chk_users_status CHECK (status IN ('active', 'banned')),
    CONSTRAINT chk_users_rating CHECK (rating_avg BETWEEN 0 AND 5)
) ENGINE = InnoDB;

-- ---------------------------------------------------------
-- 2. campus：面交校區（固定五個）
-- ---------------------------------------------------------
CREATE TABLE campus (
    campus_id INT         AUTO_INCREMENT PRIMARY KEY,
    name      VARCHAR(20) NOT NULL UNIQUE
) ENGINE = InnoDB;

-- ---------------------------------------------------------
-- 3. category：商品分類
-- ---------------------------------------------------------
CREATE TABLE category (
    category_id INT         AUTO_INCREMENT PRIMARY KEY,
    name        VARCHAR(20) NOT NULL UNIQUE
) ENGINE = InnoDB;

-- ---------------------------------------------------------
-- 13. book：書籍資料（教科書專區用）
--     不是使用者輸入的，是用 ISBN 到網路書店「爬」回來的（crawler/books.py）。
--     爬過的書存在這裡，下次同一個 ISBN 直接讀資料庫，不必再連出去。
--     排在 item 前面，是因為 item.book_id 有外鍵指向它。
-- ---------------------------------------------------------
CREATE TABLE book (
    book_id      INT          AUTO_INCREMENT PRIMARY KEY,
    isbn         CHAR(13)     NOT NULL UNIQUE,          -- 一律存 13 碼（10 碼會先換算）
    title        VARCHAR(200) NOT NULL,
    author       VARCHAR(200) NULL,
    publisher    VARCHAR(100) NULL,
    publish_date DATE         NULL,
    list_price   INT          NULL,                     -- 新書定價；書店沒標就是 NULL
    cover_url    VARCHAR(500) NULL,
    source_url   VARCHAR(500) NOT NULL,                 -- 資料是從哪一頁抓的
    fetched_at   DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT chk_book_price CHECK (list_price IS NULL OR list_price >= 0)
) ENGINE = InnoDB;

-- 建立 ngram 全文索引前關閉停用詞：
-- InnoDB 預設停用詞清單含單一字母 a、i，ngram 會丟掉「含有停用詞」的詞元，
-- 例如 iPad 拆成 ip / pa / ad 全被丟掉 → 搜不到。這個設定只影響本次連線建立的索引。
SET SESSION innodb_ft_enable_stopword = OFF;

-- ---------------------------------------------------------
-- 4. item：商品
--    item_condition：new 全新 / like_new 近全新 / good 良好 / fair 普通 / poor 有明顯使用痕跡
-- ---------------------------------------------------------
CREATE TABLE item (
    item_id        INT          AUTO_INCREMENT PRIMARY KEY,
    seller_id      INT          NOT NULL,
    category_id    INT          NOT NULL,
    campus_id      INT          NOT NULL,
    book_id        INT          NULL,                   -- 這件商品是哪本書；不是書就是 NULL
    title          VARCHAR(100) NOT NULL,
    description    TEXT         NOT NULL,
    price          INT          NOT NULL,
    item_condition VARCHAR(10)  NOT NULL,
    status         VARCHAR(10)  NOT NULL DEFAULT 'available',
    removed_by_admin BOOLEAN    NOT NULL DEFAULT FALSE,  -- 下架時才有意義：TRUE＝管理員下架，賣家不能重新上架
    created_at     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_item_seller   FOREIGN KEY (seller_id)   REFERENCES users (user_id),
    CONSTRAINT fk_item_category FOREIGN KEY (category_id) REFERENCES category (category_id),
    CONSTRAINT fk_item_campus   FOREIGN KEY (campus_id)   REFERENCES campus (campus_id),
    CONSTRAINT fk_item_book     FOREIGN KEY (book_id)     REFERENCES book (book_id),
    CONSTRAINT chk_item_price     CHECK (price >= 0),
    CONSTRAINT chk_item_status    CHECK (status IN ('available', 'reserved', 'sold', 'removed')),
    CONSTRAINT chk_item_condition CHECK (item_condition IN ('new', 'like_new', 'good', 'fair', 'poor')),
    -- 首頁／分類瀏覽：WHERE status=? AND category_id=? ORDER BY created_at DESC
    INDEX idx_item_browse (status, category_id, created_at),
    -- 同一本書有哪些人在賣：WHERE book_id=? AND status='available'
    INDEX idx_item_book (book_id, status),
    -- 中文關鍵字搜尋（ngram 斷詞，預設兩字一組）
    FULLTEXT INDEX ft_item_text (title, description) WITH PARSER ngram
) ENGINE = InnoDB;

-- ---------------------------------------------------------
-- 5. item_image：商品圖片（資料庫只存路徑；sort_order = 0 為封面）
-- ---------------------------------------------------------
CREATE TABLE item_image (
    image_id   INT          AUTO_INCREMENT PRIMARY KEY,
    item_id    INT          NOT NULL,
    file_path  VARCHAR(255) NOT NULL,
    sort_order INT          NOT NULL DEFAULT 0,
    CONSTRAINT fk_image_item FOREIGN KEY (item_id) REFERENCES item (item_id) ON DELETE CASCADE,
    INDEX idx_image_item_sort (item_id, sort_order)
) ENGINE = InnoDB;

-- ---------------------------------------------------------
-- 6. favorite：收藏（users 與 item 的多對多中介表）
-- ---------------------------------------------------------
CREATE TABLE favorite (
    user_id    INT      NOT NULL,
    item_id    INT      NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, item_id),
    CONSTRAINT fk_fav_user FOREIGN KEY (user_id) REFERENCES users (user_id) ON DELETE CASCADE,
    CONSTRAINT fk_fav_item FOREIGN KEY (item_id) REFERENCES item (item_id)  ON DELETE CASCADE,
    INDEX idx_fav_item (item_id)          -- 查「這件商品被誰收藏」
) ENGINE = InnoDB;

-- ---------------------------------------------------------
-- 7. orders：訂單（不存賣家，用 item.seller_id 查 → 正規化）
-- ---------------------------------------------------------
CREATE TABLE orders (
    order_id         INT          AUTO_INCREMENT PRIMARY KEY,
    item_id          INT          NOT NULL,
    buyer_id         INT          NOT NULL,
    final_price      INT          NOT NULL,
    status           VARCHAR(10)  NOT NULL DEFAULT 'pending',
    meet_time        DATETIME     NULL,
    meet_place       VARCHAR(100) NULL,
    buyer_confirmed  BOOLEAN      NOT NULL DEFAULT FALSE,
    seller_confirmed BOOLEAN      NOT NULL DEFAULT FALSE,
    created_at       DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_orders_item  FOREIGN KEY (item_id)  REFERENCES item (item_id),
    CONSTRAINT fk_orders_buyer FOREIGN KEY (buyer_id) REFERENCES users (user_id),
    CONSTRAINT chk_orders_price  CHECK (final_price >= 0),
    CONSTRAINT chk_orders_status CHECK (status IN ('pending', 'accepted', 'completed', 'rejected', 'cancelled')),
    INDEX idx_orders_item_status (item_id, status)
) ENGINE = InnoDB;

-- ---------------------------------------------------------
-- 8. review：交易互評（每筆訂單每人只能評一次）
-- ---------------------------------------------------------
CREATE TABLE review (
    review_id   INT          AUTO_INCREMENT PRIMARY KEY,
    order_id    INT          NOT NULL,
    reviewer_id INT          NOT NULL,
    reviewee_id INT          NOT NULL,
    score       TINYINT      NOT NULL,
    comment     VARCHAR(500) NULL,
    CONSTRAINT fk_review_order    FOREIGN KEY (order_id)    REFERENCES orders (order_id),
    CONSTRAINT fk_review_reviewer FOREIGN KEY (reviewer_id) REFERENCES users (user_id),
    CONSTRAINT fk_review_reviewee FOREIGN KEY (reviewee_id) REFERENCES users (user_id),
    CONSTRAINT uq_review_once  UNIQUE (order_id, reviewer_id),
    CONSTRAINT chk_review_score CHECK (score BETWEEN 1 AND 5),
    CONSTRAINT chk_review_self  CHECK (reviewer_id <> reviewee_id)
) ENGINE = InnoDB;

-- ---------------------------------------------------------
-- 9. conversation：站內對話（一位買家對一件商品只有一個對話）
-- ---------------------------------------------------------
CREATE TABLE conversation (
    conv_id  INT AUTO_INCREMENT PRIMARY KEY,
    item_id  INT NOT NULL,
    buyer_id INT NOT NULL,
    CONSTRAINT fk_conv_item  FOREIGN KEY (item_id)  REFERENCES item (item_id),
    CONSTRAINT fk_conv_buyer FOREIGN KEY (buyer_id) REFERENCES users (user_id),
    CONSTRAINT uq_conv UNIQUE (item_id, buyer_id)
) ENGINE = InnoDB;

-- ---------------------------------------------------------
-- 10. message：對話中的訊息
-- ---------------------------------------------------------
CREATE TABLE message (
    msg_id    BIGINT   AUTO_INCREMENT PRIMARY KEY,
    conv_id   INT      NOT NULL,
    sender_id INT      NOT NULL,
    content   TEXT     NOT NULL,
    is_read   BOOLEAN  NOT NULL DEFAULT FALSE,
    sent_at   DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_msg_conv   FOREIGN KEY (conv_id)   REFERENCES conversation (conv_id) ON DELETE CASCADE,
    CONSTRAINT fk_msg_sender FOREIGN KEY (sender_id) REFERENCES users (user_id),
    INDEX idx_msg_conv_time (conv_id, sent_at)
) ENGINE = InnoDB;

-- ---------------------------------------------------------
-- 11. report：商品檢舉（pending 待處理 / resolved 已處理）
-- ---------------------------------------------------------
CREATE TABLE report (
    report_id   INT          AUTO_INCREMENT PRIMARY KEY,
    reporter_id INT          NOT NULL,
    item_id     INT          NOT NULL,
    reason      VARCHAR(500) NOT NULL,
    status      VARCHAR(10)  NOT NULL DEFAULT 'pending',
    CONSTRAINT fk_report_reporter FOREIGN KEY (reporter_id) REFERENCES users (user_id),
    CONSTRAINT fk_report_item     FOREIGN KEY (item_id)     REFERENCES item (item_id),
    CONSTRAINT chk_report_status CHECK (status IN ('pending', 'resolved')),
    INDEX idx_report_status (status)
) ENGINE = InnoDB;

-- ---------------------------------------------------------
-- 12. notification：站內通知
-- ---------------------------------------------------------
CREATE TABLE notification (
    noti_id    BIGINT       AUTO_INCREMENT PRIMARY KEY,
    user_id    INT          NOT NULL,
    type       VARCHAR(20)  NOT NULL,
    content    VARCHAR(255) NOT NULL,
    is_read    BOOLEAN      NOT NULL DEFAULT FALSE,
    created_at DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_noti_user FOREIGN KEY (user_id) REFERENCES users (user_id) ON DELETE CASCADE,
    INDEX idx_noti_user_read (user_id, is_read, created_at)
) ENGINE = InnoDB;

-- ---------------------------------------------------------
-- 固定的參照資料
-- ---------------------------------------------------------
INSERT INTO campus (name) VALUES ('建工'), ('燕巢'), ('第一'), ('楠梓'), ('旗津');
INSERT INTO category (name) VALUES ('書籍'), ('3C 電子'), ('宿舍用品'), ('服飾'), ('其他');
