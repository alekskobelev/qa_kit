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

-- 200 товаров с тематическими русскими названиями (по 40 уникальных в каждой категории)
INSERT INTO products (sku, title, category, price, created_at)
SELECT
    'SKU-' || lpad(g::text, 5, '0') AS sku,
    CASE cat_key
        WHEN 'electronics' THEN elec_titles[1 + base_idx] || ' (' || elec_vars[1 + var_idx] || ')'
        WHEN 'books'       THEN book_titles[1 + base_idx] || ' (' || book_vars[1 + var_idx] || ')'
        WHEN 'clothes'     THEN cloth_titles[1 + base_idx] || ' (' || cloth_vars[1 + var_idx] || ')'
        WHEN 'sport'       THEN sport_titles[1 + base_idx] || ' (' || sport_vars[1 + var_idx] || ')'
        ELSE                    home_titles[1 + base_idx] || ' (' || home_vars[1 + var_idx] || ')'
    END AS title,
    cat_key AS category,
    round((((g * 137) % 900) + 100)::numeric / 10, 2) AS price,
    now() - (g || ' days')::interval AS created_at
FROM generate_series(1, 200) AS g
CROSS JOIN (
    SELECT
        ARRAY['Смарт-часы «Пульс QA»','Наушники «Чистый звук»','Смартфон «Нео Тест»','Планшет «СпекПад»','Клавиатура «Механика Кей»','Мышь «Точный клик»','Монитор «Пиксель 4K»','Веб-камера «Фокус Стрим»','Повербанк «Аптайм 20000»','Док-станция «Хаб-Коннект»'] AS elec_titles,
        ARRAY['Стандарт','Плюс','Графит','Изумруд'] AS elec_vars,
        ARRAY['Справочник по тестированию API','Искусство поиска багов','Автотесты без боли','Микросервисы и Kafka','Тайна кода 402','Чек-лист идеального релиза','Нагрузочное тестирование на практике','SQL для тестировщика','Логи, метрики, трейсы','Безопасность веб-приложений'] AS book_titles,
        ARRAY['1-е издание','2-е издание','Практикум','Карманный справочник'] AS book_vars,
        ARRAY['Худи «Охотник за багами»','Свитшот «Зелёный билд»','Кепка «Мастер спринта»','Футболка «200 OK»','Бомбер «Продакшен-страж»','Шопер «Вся логика в сумке»','Поло «QA-Детектив»','Жилет «Ночной деплой»','Носки «Ноль багов»','Шапка «Хотфикс»'] AS cloth_titles,
        ARRAY['размер S','размер M','размер L','размер XL'] AS cloth_vars,
        ARRAY['Кроссовки «Гибкий старт»','Бутылка «SLA 750 мл»','Гиря «Нагрузочный тест»','Фитнес-трекер «Аптайм»','Коврик «Баланс релиза»','Скакалка «Быстрый цикл»','Рюкзак «Спринт 25 л»','Эспандер «Стресс-тест»','Термос «Дежурный»','Сумка «Выездной аудит»'] AS sport_titles,
        ARRAY['классик','графит','изумруд','ультра'] AS sport_vars,
        ARRAY['Лампа «Ночной деплой»','Кружка «Горячий фикс»','Суккулент «Дзен QA»','Плед «Без простоя»','Органайзер «Триаж»','Постер «Карта стенда»','Свеча «Тихий релиз»','Подставка «Кофе и логи»','Блокнот «Улики №402»','Коврик для стола «Схема API»'] AS home_titles,
        ARRAY['классик','мята','графит','подарочный'] AS home_vars
) AS dict
CROSS JOIN LATERAL (
    SELECT
        (ARRAY['electronics', 'books', 'clothes', 'sport', 'home'])[1 + (g % 5)] AS cat_key,
        ((g - 1) / 5) % 10 AS base_idx,
        ((g - 1) / 5) / 10 AS var_idx
) AS idx
WHERE NOT EXISTS (SELECT 1 FROM products);

-- 500 заказов (5 страниц по 100 строк)
INSERT INTO orders (customer, status, customer_id, total_amount, currency, comment, created_at, updated_at)
SELECT
    c.name,
    (ARRAY['created', 'paid', 'shipped', 'delivered', 'cancelled'])[1 + (g % 5)],
    c.id,
    0,
    'RUB',
    CASE WHEN g % 7 = 0 THEN 'Тестовый заказ №' || g ELSE NULL END,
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
