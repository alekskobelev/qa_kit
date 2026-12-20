-- QA Kit: миграция существующих демо-клиентов на русские ФИО, связанные email и 30 русских городов.
-- Скрипт идемпотентный: на чистом томе после обновлённого 002_seed.sql ничего не меняет.

BEGIN;

WITH dict AS (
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
        ARRAY['Александровна','Дмитриевна','Сергеевна','Андреевна','Алексеевна','Ивановна','Михайловна','Николаевна','Петровна','Викторовна','Владимировна','Олеговна'] AS f_mn
),
localized AS (
    SELECT
        c.id,
        CASE
            WHEN c.id % 2 = 1 THEN
                dict.m_ln[1 + idx.li_m] || ' ' || dict.m_fn[1 + idx.fi_m] || ' ' || dict.m_mn[1 + idx.mi_m]
            ELSE
                dict.f_ln[1 + idx.li_f] || ' ' || dict.f_fn[1 + idx.fi_f] || ' ' || dict.f_mn[1 + idx.mi_f]
        END AS new_name,
        CASE
            WHEN c.id % 2 = 1 THEN
                dict.m_fn_tr[1 + idx.fi_m] || '.' || dict.m_ln_tr[1 + idx.li_m] || '@qa.local'
            ELSE
                dict.f_fn_tr[1 + idx.fi_f] || '.' || dict.f_ln_tr[1 + idx.li_f] || '@qa.local'
        END AS new_email
    FROM customers c
    CROSS JOIN dict
    CROSS JOIN LATERAL (
        SELECT
            ((c.id - 1) / 2) % 20 AS li_m,
            ((((c.id - 1) / 2) / 20) + ((((c.id - 1) / 2) % 20) * 7)) % 15 AS fi_m,
            ((((c.id - 1) / 2) / 20) * 5 + ((((c.id - 1) / 2) % 20) * 3) + 2) % 12 AS mi_m,
            (((c.id - 1) / 2) + 7) % 20 AS li_f,
            ((((c.id - 1) / 2) / 20) + (((((c.id - 1) / 2) + 7) % 20) * 4) + 3) % 15 AS fi_f,
            ((((c.id - 1) / 2) / 20) * 7 + (((((c.id - 1) / 2) + 7) % 20) * 5) + 1) % 12 AS mi_f
    ) AS idx
    WHERE c.id BETWEEN 1 AND 300
      AND (c.name ~ '^Customer [0-9]+$' OR c.email ~ '^customer[0-9]+@qa\.local$')
)
UPDATE customers c
SET
    name = l.new_name,
    email = l.new_email
FROM localized l
WHERE c.id = l.id;

-- Распределяем демо-клиентов по 30 городам России (по 10 клиентов на город)
UPDATE customers c
SET city = (ARRAY[
    'Москва', 'Санкт-Петербург', 'Новосибирск', 'Екатеринбург', 'Казань',
    'Нижний Новгород', 'Челябинск', 'Красноярск', 'Самара', 'Уфа',
    'Ростов-на-Дону', 'Омск', 'Краснодар', 'Воронеж', 'Пермь',
    'Волгоград', 'Саратов', 'Тюмень', 'Тольятти', 'Барнаул',
    'Ижевск', 'Махачкала', 'Хабаровск', 'Ульяновск', 'Иркутск',
    'Владивосток', 'Ярославль', 'Севастополь', 'Томск', 'Калининград'
])[1 + ((c.id - 1) % 30)]
WHERE c.id BETWEEN 1 AND 300
  AND c.city IN (
      'Moscow', 'Kazan', 'Novosibirsk', 'Omsk', 'Samara', 'Saint Petersburg',
      'Москва', 'Казань', 'Новосибирск', 'Омск', 'Самара'
  )
  AND (SELECT count(DISTINCT city) FROM customers WHERE id BETWEEN 1 AND 300) < 30;

-- Синхронизируем имя клиента в заказах, привязанных по customer_id
UPDATE orders o
SET customer = c.name
FROM customers c
WHERE o.customer_id = c.id
  AND o.customer ~ '^Customer [0-9]+$';

-- Синхронизируем старые заказы без customer_id, если в имени осталось 'Customer N'
UPDATE orders o
SET customer = c.name
FROM customers c
WHERE o.customer_id IS NULL
  AND o.customer = 'Customer ' || c.id;

-- Синхронизируем журнал событий заказов
UPDATE order_events oe
SET customer = c.name
FROM customers c
WHERE oe.customer = 'Customer ' || c.id;

COMMIT;
