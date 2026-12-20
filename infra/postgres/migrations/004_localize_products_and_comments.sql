-- QA Kit: тематическая русификация товаров (products.title) и комментариев заказов (orders.comment).
-- Скрипт идемпотентный: на чистом томе после обновлённого 002_seed.sql ничего не меняет.

BEGIN;

WITH dict AS (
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
),
localized AS (
    SELECT
        p.id,
        CASE p.category
            WHEN 'electronics' THEN dict.elec_titles[1 + idx.base_idx] || ' (' || dict.elec_vars[1 + idx.var_idx] || ')'
            WHEN 'books'       THEN dict.book_titles[1 + idx.base_idx] || ' (' || dict.book_vars[1 + idx.var_idx] || ')'
            WHEN 'clothes'     THEN dict.cloth_titles[1 + idx.base_idx] || ' (' || dict.cloth_vars[1 + idx.var_idx] || ')'
            WHEN 'sport'       THEN dict.sport_titles[1 + idx.base_idx] || ' (' || dict.sport_vars[1 + idx.var_idx] || ')'
            ELSE                    dict.home_titles[1 + idx.base_idx] || ' (' || dict.home_vars[1 + idx.var_idx] || ')'
        END AS new_title
    FROM products p
    CROSS JOIN dict
    CROSS JOIN LATERAL (
        SELECT
            ((p.id - 1) / 5) % 10 AS base_idx,
            ((p.id - 1) / 5) / 10 AS var_idx
    ) AS idx
    WHERE p.id BETWEEN 1 AND 200
      AND p.title ~ '^Product [0-9]+$'
)
UPDATE products p
SET title = l.new_title
FROM localized l
WHERE p.id = l.id;

-- Переводим шаблонные комментарии сгенерированных заказов на русский язык
UPDATE orders
SET comment = regexp_replace(comment, '^generated order #([0-9]+)$', 'Тестовый заказ №\1')
WHERE comment ~ '^generated order #[0-9]+$';

-- Переводим английские названия городов, попавшие в старые комментарии доставки
UPDATE orders
SET comment = replace(
    replace(
        replace(
            replace(
                replace(
                    replace(comment, 'Saint Petersburg', 'Санкт-Петербург'),
                    'Novosibirsk', 'Новосибирск'
                ),
                'Moscow', 'Москва'
            ),
            'Kazan', 'Казань'
        ),
        'Omsk', 'Омск'
    ),
    'Samara', 'Самара'
)
WHERE comment ~ '(Moscow|Kazan|Novosibirsk|Omsk|Samara|Saint Petersburg)';

COMMIT;

-- Восстанавливаем физический порядок строк по первичному ключу
CLUSTER products USING products_pkey;
CLUSTER orders USING orders_pkey;
ANALYZE products, orders;
