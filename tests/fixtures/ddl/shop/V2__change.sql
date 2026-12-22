ALTER TABLE shop.orders
  ADD COLUMN memo text COMMENT 'note' AFTER id,
  CHANGE total amount decimal(12,2) NOT NULL,
  ADD INDEX (amount),
  ALGORITHM=INPLACE, LOCK=NONE;
RENAME TABLE shop.customer TO shop.member;
ALTER TABLE shop.member RENAME COLUMN id TO member_id, DROP INDEX email, DROP score;
