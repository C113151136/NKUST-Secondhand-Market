-- =========================================================
-- 檢視表
-- =========================================================
USE secondhand_market;

-- ---------------------------------------------------------
-- v_item_card：商品卡片（首頁、搜尋結果、我的商品、收藏清單共用）
--   商品 + 分類／校區名稱 + 封面圖 + 賣家暱稱、信用分數與帳號狀態 + 收藏數
--   + 書的定價（商品有連到 book 才有值，用來顯示「定價的幾折」）
-- ---------------------------------------------------------
CREATE OR REPLACE VIEW v_item_card AS
SELECT i.item_id,
       i.title,
       i.price,
       i.item_condition,
       i.status,
       i.removed_by_admin,                     -- 「我的商品」用：管理員下架的不能重新上架
       i.created_at,
       i.seller_id,
       i.category_id,
       i.campus_id,
       i.book_id,
       b.isbn          AS book_isbn,
       b.list_price    AS book_list_price,     -- 不是書、或書店沒標定價時是 NULL
       c.name          AS category_name,
       cp.name         AS campus_name,
       u.nickname      AS seller_nickname,
       u.rating_avg    AS seller_rating,
       u.rating_count  AS seller_rating_count,
       u.status        AS seller_status,       -- 賣家被停權時，首頁／搜尋不顯示他的商品
       (SELECT im.file_path
          FROM item_image im
         WHERE im.item_id = i.item_id
         ORDER BY im.sort_order, im.image_id
         LIMIT 1)      AS cover_path,
       (SELECT COUNT(*)
          FROM favorite f
         WHERE f.item_id = i.item_id) AS favorite_count
  FROM item i
  JOIN category c  ON c.category_id = i.category_id
  JOIN campus   cp ON cp.campus_id  = i.campus_id
  JOIN users    u  ON u.user_id     = i.seller_id
  -- LEFT JOIN：不是書的商品（book_id 是 NULL）也要留著
  LEFT JOIN book b ON b.book_id     = i.book_id;
