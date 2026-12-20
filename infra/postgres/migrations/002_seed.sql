-- QA Kit: демонстрационные данные для учебного стенда.
-- Скрипт идемпотентный: повторный запуск не создаёт дублей.

-- 300 клиентов с выдуманными русскими ФИО, связанными email и городами на русском языке
INSERT INTO customers (name, email, city, segment, created_at)
SELECT
    CASE
        WHEN g % 2 = 1 THEN
            m_ln[1 + li_m] || ' ' || m_fn[1 + fi_m] || ' ' || m_mn[1 + mi_m]
        ELSE
            f_ln[1 + li_f] || ' ' || f_fn[1 + fi_f] || ' ' || f_mn[1 + mi_f]
    END AS name,
    CASE
        WHEN g % 2 = 1 THEN
            m_fn_tr[1 + fi_m] || '.' || m_ln_tr[1 + li_m] || '@qa.local'
        ELSE
            f_fn_tr[1 + fi_f] || '.' || f_ln_tr[1 + li_f] || '@qa.local'
    END AS email,
    cities[1 + ((g - 1) % 30)] AS city,
    segments[1 + (g % 3)] AS segment,
    now() - (g || ' hours')::interval AS created_at
FROM generate_series(1, 300) AS g
CROSS JOIN (
    SELECT
        ARRAY['Иванов','Смирнов','Кузнецов','Попов','Васильев','Петров','Соколов','Михайлов','Новиков','Фёдоров','Морозов','Волков','Алексеев','Лебедев','Семёнов','Егоров','Павлов','Козлов','Степанов','Николаев'] AS m_ln,
        ARRAY['Иванова','Смирнова','Кузнецова','Попова','Васильева','Петрова','Соколова','Михайлова','Новикова','Фёдорова','Морозова','Волкова','Алексеева','Лебедева','Семёнова','Егорова','Павлова','Козлова','Степанова','Николаева'] AS f_ln,
        ARRAY['ivanov','smirnov','kuznetsov','popov','vasiliev','petrov','sokolov','mikhailov','novikov','fedorov','morozov','volkov','alekseev','lebedev','semenov','egorov','pavlov','kozlov','stepanov','nikolaev'] AS m_ln_tr,
        ARRAY['ivanova','smirnova','kuznetsova','popova','vasilieva','petrova','sokolova','mikhailova','novikova','fedorova','morozova','volkova','alekseeva','lebedeva','semenova','egorova','pavlova','kozlova','stepanova','nikolaeva'] AS f_ln_tr,
        ARRAY['Александр','Дмитрий','Максим','Сергей','Андрей','Алексей','Артём','Илья','Кирилл','Михаил','Никита','Матвей','Роман','Егор','Иван'] AS m_fn,
        ARRAY['aleksandr','dmitriy','maksim','sergey','andrey','aleksey','artem','ilya','kirill','mikhail','nikita','matvey','roman','egor','ivan'] AS m_fn_tr,
        ARRAY['Александрович','Дмитриевич','Сергеевич','Андреевич','Алексеевич','Иванович','Михайлович','Николаевич','Петрович','Викторович','Владимирович','Олегович'] AS m_mn,
        ARRAY['Анна','Мария','Елена','Ольга','Наталья','Татьяна','Екатерина','Светлана','Юлия','Дарья','Алина','Полина','Ксения','Виктория','Ирина'] AS f_fn,
        ARRAY['anna','maria','elena','olga','natalya','tatyana','ekaterina','svetlana','yulia','darya','alina','polina','ksenia','victoria','irina'] AS f_fn_tr,
        ARRAY['Александровна','Дмитриевна','Сергеевна','Андреевна','Алексеевна','Ивановна','Михайловна','Николаевна','Петровна','Викторовна','Владимировна','Олеговна'] AS f_mn,
        ARRAY[
            'Москва', 'Санкт-Петербург', 'Новосибирск', 'Екатеринбург', 'Казань',
            'Нижний Новгород', 'Челябинск', 'Красноярск', 'Самара', 'Уфа',
            'Ростов-на-Дону', 'Омск', 'Краснодар', 'Воронеж', 'Пермь',
            'Волгоград', 'Саратов', 'Тюмень', 'Тольятти', 'Барнаул',
            'Ижевск', 'Махачкала', 'Хабаровск', 'Ульяновск', 'Иркутск',
            'Владивосток', 'Ярославль', 'Севастополь', 'Томск', 'Калининград'
        ] AS cities,
        ARRAY['new', 'regular', 'vip'] AS segments
) AS dict
CROSS JOIN LATERAL (
    SELECT
        ((g - 1) / 2) % 20 AS li_m,
        ((((g - 1) / 2) / 20) + ((((g - 1) / 2) % 20) * 7)) % 15 AS fi_m,
        ((((g - 1) / 2) / 20) * 5 + ((((g - 1) / 2) % 20) * 3) + 2) % 12 AS mi_m,
        (((g - 1) / 2) + 7) % 20 AS li_f,
        ((((g - 1) / 2) / 20) + (((((g - 1) / 2) + 7) % 20) * 4) + 3) % 15 AS fi_f,
        ((((g - 1) / 2) / 20) * 7 + (((((g - 1) / 2) + 7) % 20) * 5) + 1) % 12 AS mi_f
) AS idx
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
