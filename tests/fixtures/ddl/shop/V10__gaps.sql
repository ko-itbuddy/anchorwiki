USE shop;
CREATE TABLE odd (
  id int,
  broken made_up_type,
  parent int REFERENCES odd (id)
);
CREATE TABLE copied AS SELECT id FROM orders;
ALTER TABLE nowhere ADD x int;
ALTER TABLE orders ADD FOREIGN KEY (memo) REFERENCES missing (id);
SET @ddl = 'ALTER TABLE member ADD later int';
FROBNICATE hidden_value;
