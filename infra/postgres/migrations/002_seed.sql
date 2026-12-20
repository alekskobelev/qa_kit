-- QA Kit: демонстрационные данные для учебного стенда.
-- Скрипт идемпотентный: повторный запуск не создаёт дублей.

-- 300 клиентов
INSERT INTO customers (name, email, city, segment, created_at)
SELECT
    'Customer ' || g,
    'customer' || g || '@qa.local',
    (ARRAY['Moscow', 'Kazan', 'Novosibirsk', 'Omsk', 'Samara'])[1 + (g % 5)],
    (ARRAY['new', 'regular', 'vip'])[1 + (g % 3)],
    now() - (g || ' hours')::interval
FROM generate_series(1, 300) AS g
WHERE NOT EXISTS (SELECT 1 FROM customers);

-- 200 товаров
INSERT INTO products (sku, title, category, price, created_at)
SELECT
    'SKU-' || lpad(g::text, 5, '0'),
    'Product ' || g,
    (ARRAY['electronics', 'books', 'clothes', 'sport', 'home'])[1 + (g % 5)],
    round((((g * 137) % 900) + 100)::numeric / 10, 2),
    now() - (g || ' days')::interval
FROM generate_series(1, 200) AS g
WHERE NOT EXISTS (SELECT 1 FROM products);

-- 500 заказов (5 страниц по 100 строк)
INSERT INTO orders (customer, status, customer_id, total_amount, currency, comment, created_at, updated_at)
SELECT
    c.name,
    (ARRAY['created', 'paid', 'shipped', 'delivered', 'cancelled'])[1 + (g % 5)],
    c.id,
    0,
    'RUB',
    CASE WHEN g % 7 = 0 THEN 'generated order #' || g ELSE NULL END,
    now() - ((g * 3) || ' hours')::interval,
    now() - ((g * 3) || ' hours')::interval
FROM generate_series(1, 500) AS g
JOIN customers c ON c.id = ((g - 1) % 300) + 1
WHERE NOT EXISTS (SELECT 1 FROM orders WHERE customer_id IS NOT NULL);

-- 3 позиции в каждом заказе с реальной ценой товара
INSERT INTO order_items (order_id, product_id, quantity, unit_price)
SELECT
    o.id,
    p.id,
    1 + ((o.id + s.n) % 3),
    p.price
FROM orders o
CROSS JOIN generate_series(1, 3) AS s(n)
JOIN products p ON p.id = ((o.id * 7 + s.n) % 200) + 1
WHERE NOT EXISTS (SELECT 1 FROM order_items);

-- Согласуем total_amount заказов с суммой их позиций
UPDATE orders o
SET total_amount = totals.sum_amount
FROM (
    SELECT order_id, COALESCE(SUM(quantity * unit_price), 0) AS sum_amount
    FROM order_items
    GROUP BY order_id
) AS totals
WHERE o.id = totals.order_id
  AND o.total_amount = 0;

-- Платежи по оплаченным и доставленным заказам
INSERT INTO payments (order_id, amount, method, status, paid_at)
SELECT
    o.id,
    o.total_amount,
    (ARRAY['card', 'sbp', 'cash'])[1 + (o.id % 3)],
    'succeeded',
    o.created_at + interval '15 minutes'
FROM orders o
WHERE o.status IN ('paid', 'shipped', 'delivered')
  AND NOT EXISTS (SELECT 1 FROM payments);
