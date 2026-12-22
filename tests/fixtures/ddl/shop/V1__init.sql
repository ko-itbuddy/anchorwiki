-- Invented shop. CREATE TABLE in a comment is not a table.
CREATE DATABASE IF NOT EXISTS shop;
USE shop;
CREATE TABLE `customer` (
  `id` bigint(20) unsigned NOT NULL AUTO_INCREMENT COMMENT 'it''s; the, key',
  `email` varchar(120) CHARACTER SET ascii NOT NULL DEFAULT '',
  `grade` enum('gold','silver, old') DEFAULT NULL,
  `score` float unsigned DEFAULT '1.5',
  `spot` point NOT NULL /*!80003 SRID 4326 */,
  `seen_at` timestamp,
  PRIMARY KEY (`id`) USING BTREE,
  UNIQUE (`email`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='people'
/*!50100 PARTITION BY RANGE (id) (PARTITION p0 VALUES LESS THAN (10), PARTITION p1 VALUES LESS THAN MAXVALUE) */;
CREATE TABLE orders (
  id int PRIMARY KEY,
  customer_id bigint unsigned,
  total decimal(10,2),
  FOREIGN KEY (customer_id) REFERENCES customer (id) ON DELETE CASCADE
);
INSERT INTO orders VALUES (1, 77, 'CREATE TABLE hidden_value (x int);');
