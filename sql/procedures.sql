-- =========================================================
-- 預存程序
-- 兩支程序都以「結果集」回傳執行結果（一列），方便 Python 讀取：
--   result 欄位為結果代碼，由程式轉成中文訊息
-- =========================================================
USE secondhand_market;

DROP PROCEDURE IF EXISTS sp_place_order;
DROP PROCEDURE IF EXISTS sp_confirm_order;

DELIMITER $$

-- ---------------------------------------------------------
-- sp_place_order：買家下單（防止同一件商品被賣兩次）
--
--   1. 開始交易
--   2. SELECT ... FOR UPDATE 鎖住商品列
--      → 另一個同時下單的連線會在這裡「排隊等待」
--   3. 確認商品仍是 available，才建立訂單並把商品改成 reserved
--   4. COMMIT 釋放鎖；排隊的連線接著讀到 reserved，回覆「已被預約」
--
--   p_lock_seconds：Demo 用，確定可以下單後抓著鎖故意停留幾秒，
--                   讓兩個瀏覽器同時下單時看得出第二個人在等待；
--                   後到的人拿到鎖就直接回覆，不會再多停。平常傳 0。
--
--   result：OK / NOT_FOUND / OWN_ITEM / NOT_AVAILABLE / USER_BANNED（買家停權）
--           SELLER_BANNED（賣家停權）
-- ---------------------------------------------------------
CREATE PROCEDURE sp_place_order(
    IN p_item_id      INT,
    IN p_buyer_id     INT,
    IN p_lock_seconds INT
)
BEGIN
    DECLARE v_seller_id   INT;
    DECLARE v_status      VARCHAR(10);
    DECLARE v_price       INT;
    DECLARE v_user_status VARCHAR(10);
    DECLARE v_seller_status VARCHAR(10);
    DECLARE v_order_id    INT DEFAULT NULL;
    DECLARE v_result      VARCHAR(20);

    -- 發生任何 SQL 錯誤：回復交易並把錯誤往外丟
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    START TRANSACTION;

    SELECT status INTO v_user_status
      FROM users
     WHERE user_id = p_buyer_id;

    -- 鎖住商品列（查不到時變數維持 NULL）
    -- FOR UPDATE OF i：只鎖商品列，不鎖賣家的 users 列（同一賣家的不同商品不必互相排隊）
    SELECT i.seller_id, i.status, i.price, u.status
      INTO v_seller_id, v_status, v_price, v_seller_status
      FROM item i
      JOIN users u ON u.user_id = i.seller_id
     WHERE i.item_id = p_item_id
       FOR UPDATE OF i;

    IF v_user_status IS NULL OR v_user_status <> 'active' THEN
        SET v_result = 'USER_BANNED';
        ROLLBACK;
    ELSEIF v_seller_id IS NULL THEN
        SET v_result = 'NOT_FOUND';
        ROLLBACK;
    ELSEIF v_seller_id = p_buyer_id THEN
        SET v_result = 'OWN_ITEM';
        ROLLBACK;
    ELSEIF v_seller_status <> 'active' THEN
        SET v_result = 'SELLER_BANNED';
        ROLLBACK;
    ELSEIF v_status <> 'available' THEN
        SET v_result = 'NOT_AVAILABLE';
        ROLLBACK;
    ELSE
        -- Demo 用：確定可以下單後，抓著鎖停留幾秒，讓後來的人看得出在排隊
        IF p_lock_seconds > 0 THEN
            DO SLEEP(p_lock_seconds);
        END IF;

        INSERT INTO orders (item_id, buyer_id, final_price, status)
        VALUES (p_item_id, p_buyer_id, v_price, 'pending');
        SET v_order_id = LAST_INSERT_ID();

        UPDATE item SET status = 'reserved' WHERE item_id = p_item_id;

        COMMIT;
        SET v_result = 'OK';
    END IF;

    SELECT v_order_id AS order_id, v_result AS result;
END$$

-- ---------------------------------------------------------
-- sp_confirm_order：記錄一方「面交完成」，雙方都確認時訂單 completed
--   （訂單變 completed 後，由觸發程序 trg_orders_status_sync 把商品改成 sold）
--
--   result：CONFIRMED（已記錄，等待對方）/ COMPLETED（雙方確認，交易完成）
--           NOT_FOUND / NOT_PARTY（不是買賣雙方）/ BAD_STATUS（訂單不是 accepted）
--           ALREADY（自己已確認過）
-- ---------------------------------------------------------
CREATE PROCEDURE sp_confirm_order(
    IN p_order_id INT,
    IN p_user_id  INT
)
BEGIN
    DECLARE v_buyer_id   INT;
    DECLARE v_seller_id  INT;
    DECLARE v_status     VARCHAR(10);
    DECLARE v_buyer_ok   BOOLEAN;
    DECLARE v_seller_ok  BOOLEAN;
    DECLARE v_result     VARCHAR(20);

    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    START TRANSACTION;

    -- 鎖住訂單列，避免雙方同時按「完成」、或一方按完成一方按取消而互相覆蓋
    -- FOR UPDATE OF o：只鎖訂單列（和接受／拒絕／取消一樣先鎖訂單、再由觸發程序改商品，
    --                  上鎖順序一致才不會互相等待造成死結）
    SELECT o.buyer_id, i.seller_id, o.status, o.buyer_confirmed, o.seller_confirmed
      INTO v_buyer_id, v_seller_id, v_status, v_buyer_ok, v_seller_ok
      FROM orders o
      JOIN item i ON i.item_id = o.item_id
     WHERE o.order_id = p_order_id
       FOR UPDATE OF o;

    IF v_buyer_id IS NULL THEN
        SET v_result = 'NOT_FOUND';
    ELSEIF p_user_id <> v_buyer_id AND p_user_id <> v_seller_id THEN
        SET v_result = 'NOT_PARTY';
    ELSEIF v_status <> 'accepted' THEN
        SET v_result = 'BAD_STATUS';
    ELSEIF (p_user_id = v_buyer_id AND v_buyer_ok)
        OR (p_user_id = v_seller_id AND v_seller_ok) THEN
        SET v_result = 'ALREADY';
    ELSE
        IF p_user_id = v_buyer_id THEN
            SET v_buyer_ok = TRUE;
        ELSE
            SET v_seller_ok = TRUE;
        END IF;

        UPDATE orders
           SET buyer_confirmed  = v_buyer_ok,
               seller_confirmed = v_seller_ok,
               status = IF(v_buyer_ok AND v_seller_ok, 'completed', status)
         WHERE order_id = p_order_id;

        SET v_result = IF(v_buyer_ok AND v_seller_ok, 'COMPLETED', 'CONFIRMED');
    END IF;

    COMMIT;
    SELECT v_result AS result;
END$$

DELIMITER ;
