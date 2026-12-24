-- =========================================================
-- 觸發程序
-- =========================================================
USE secondhand_market;

DROP TRIGGER IF EXISTS trg_review_after_insert;
DROP TRIGGER IF EXISTS trg_orders_status_sync;
DROP TRIGGER IF EXISTS trg_item_price_drop;

DELIMITER $$

-- ---------------------------------------------------------
-- 新增評價 → 重新計算被評者的 rating_avg、rating_count
-- ---------------------------------------------------------
CREATE TRIGGER trg_review_after_insert
AFTER INSERT ON review
FOR EACH ROW
BEGIN
    UPDATE users u
       SET u.rating_avg   = (SELECT ROUND(AVG(r.score), 2) FROM review r WHERE r.reviewee_id = NEW.reviewee_id),
           u.rating_count = (SELECT COUNT(*)              FROM review r WHERE r.reviewee_id = NEW.reviewee_id)
     WHERE u.user_id = NEW.reviewee_id;
END$$

-- ---------------------------------------------------------
-- 訂單狀態改變 → 同步商品狀態
--   completed          → 商品 sold
--   rejected/cancelled → 商品回到 available（商品若已被下架則不動）
-- ---------------------------------------------------------
CREATE TRIGGER trg_orders_status_sync
AFTER UPDATE ON orders
FOR EACH ROW
BEGIN
    IF NEW.status <> OLD.status THEN
        IF NEW.status = 'completed' THEN
            UPDATE item SET status = 'sold'
             WHERE item_id = NEW.item_id;
        ELSEIF NEW.status IN ('rejected', 'cancelled') THEN
            UPDATE item SET status = 'available'
             WHERE item_id = NEW.item_id
               AND status = 'reserved';
        END IF;
    END IF;
END$$

-- ---------------------------------------------------------
-- （加分）商品降價 → 通知所有收藏者
-- ---------------------------------------------------------
CREATE TRIGGER trg_item_price_drop
AFTER UPDATE ON item
FOR EACH ROW
BEGIN
    IF NEW.price < OLD.price AND NEW.status = 'available' THEN
        INSERT INTO notification (user_id, type, content)
        SELECT f.user_id,
               'price_drop',
               -- FORMAT(價格, 0) 加千分位逗號，和網站上的 $1,290 寫法一致
               CONCAT('你收藏的「', NEW.title, '」降價了：$', FORMAT(OLD.price, 0), ' → $', FORMAT(NEW.price, 0))
          FROM favorite f
         WHERE f.item_id = NEW.item_id;
    END IF;
END$$

DELIMITER ;
