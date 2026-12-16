CREATE TABLE orders (order_id TEXT PRIMARY KEY, balance_cents INTEGER NOT NULL);
CREATE TABLE approvals (order_id TEXT PRIMARY KEY, amount_cents INTEGER NOT NULL);
CREATE TABLE reviews (order_id TEXT PRIMARY KEY);
CREATE TABLE refunds (order_id TEXT PRIMARY KEY, amount_cents INTEGER NOT NULL);
CREATE TABLE outbox (order_id TEXT PRIMARY KEY, amount_cents INTEGER NOT NULL);

INSERT INTO orders VALUES ('A-100', 120000), ('B-200', 120000);
INSERT INTO approvals VALUES ('B-200', 120000);
