# Руководство по запуску стенда QA Kit

Это руководство описывает требования, запуск стенда и подключение к PostgreSQL 18.

---

## 1. Что вам понадобится

Для запуска проекта необходимо:

1. Windows, macOS или Linux.
2. Git.
3. Docker Desktop (Windows/macOS) либо Docker Engine с Docker Compose plugin (Linux).
4. Интернет при первом запуске для загрузки образов.

Сервисы запускаются в контейнерах. Установленный на компьютере Python не требуется; Python-сервисы используют runtime 3.12 внутри Docker (особенности реализации SOAP см. в [руководстве по SOAP API](soap.md)).

---

## 2. Установка инструментов

Если какой-то инструмент уже установлен — пропустите шаг.

### 2.1. Установите редактор кода

Рекомендуется один из вариантов:

* **Visual Studio Code** — [https://code.visualstudio.com/](https://code.visualstudio.com/)
* **PyCharm Community** — [https://www.jetbrains.com/pycharm/download/](https://www.jetbrains.com/pycharm/download/)

### 2.2. Установите Git

Скачать для Windows:

```
https://git-scm.com/download/win
```

Проверить установку:

```
git --version
```

### 2.3. Установите Docker Desktop

Скачать:

```
https://www.docker.com/products/docker-desktop/
```

После установки:

1. Запустите Docker Desktop.
2. Дождитесь статуса **Running**.
3. Не закрывайте во время работы стенда.

---

## 3. Скачиваем проект QA Kit

Откройте терминал и выполните:

```
git clone https://github.com/alekskobelev/qa_kit.git
cd qa_kit
```

---

## 4. Первый запуск стенда

Все команды выполняются **в корне проекта**.

Локальный Sentry-совместимый приёмник ошибок (`services/sentry-mock`, порт `9999`, DSN по умолчанию `http://qa@sentry:9999/1`) запускается вместе со стендом, если переменная `SENTRY_DSN` не переопределена. Если скопировать `.env.example` в `.env` и оставить `SENTRY_DSN=` пустым, отправка в Sentry отключается полностью (сервисы предупредят об этом при старте); чтобы отправлять события во внешний проект, укажите туда реальный DSN. После изменения `.env` (включая `SENTRY_DSN` или `BIND_HOST`, который по умолчанию равен `127.0.0.1` для админ-/инфра-портов) пересоберите или пересоздайте затронутые сервисы командой `docker compose up -d --build` (подробнее в [README фронтендов](../../frontends/README.md)). Не добавляйте секретные DSN в Git и не записывайте в логи персональные данные.

### 4.1. Запуск всех сервисов

```
docker compose up -d --build
```

При первом запуске Docker скачает образы и соберёт локальные сервисы. Это может занять несколько минут. `-d` запускает контейнеры в фоне; смотрите состояние через `docker compose ps`, а логи — через `docker compose logs -f`.

Проверить готовность стенда можно так:

* `docker compose ps` показывает состояние контейнеров; PostgreSQL, Kafka и API должны перейти в `healthy`/`running`.
* Портал доступен на http://localhost:8090, единый шлюз (API Gateway) — http://localhost:8087, Playground — http://localhost:8091.

### 4.2. Остановка стенда

Если стенд запущен в foreground (без флага `-d`), остановите Compose клавишами:

```
CTRL + C
```

Если стенд запущен в фоне (`-d`), выполните:

```
docker compose down
```

---

## 5. Повторный запуск

Если компьютер был перезагружён:

1. Убедитесь, что Docker Desktop запущен.
2. Перейдите в папку проекта:

```
cd qa_kit
```

3. Запустите контейнеры в фоне:

```
docker compose up -d
```

Флаг `--build` нужен только при изменении Dockerfile.

---

## 6. Полезные команды Docker

### 6.1. Просмотр запущенных контейнеров

```
docker ps
```

### 6.2. Логи конкретного сервиса

Например, REST API (имя контейнера `qa_api_rest`, имя сервиса Compose `api-rest`):

```
docker compose logs --tail 100 api-rest
docker logs qa_api_rest --tail 100
```

### 6.3. Перезапуск сервиса

```
docker restart qa_api_rest
```

### 6.4. Полная остановка

```
docker compose down
```

### 6.5. Удаление данных базы

```
docker compose down -v
```

> Это удалит том `postgres18_data`. Все данные базы будут потеряны.

---

## 7. Точки входа после запуска

### 7.1. Портал проекта, API Gateway и тренажёр заказов

```
http://localhost:8090
http://localhost:8087
http://localhost:8090/trainer.html
```

### 7.2. Песочница (Playground)

```
http://localhost:8091
```

Используется для интерактивных запросов и перехвата трафика (DevTools, Fiddler). Поддерживает REST, GraphQL, gRPC и WebSocket.

---

## 8. Дополнительные инструменты

### 8.1. DBeaver (PostgreSQL GUI)

```
https://dbeaver.io/download/
```

Создайте подключение PostgreSQL:

* Host: `127.0.0.1`
* Port: `15432`
* Database: `qa_kit`
* User: `qa`
* Password: `qa`

### 8.2. HTTP‑клиенты

* Postman
* Bruno
* Insomnia

---

## 9. Если что-то пошло не так

1. Убедитесь, что Docker Desktop запущен.
2. Проверьте, что вы в папке проекта:

```
pwd
```

3. Если нужно пересоздать и перезапустить контейнеры (тома при этом сохраняются):

```
docker compose down
docker compose up --build
```

4. Проверьте логи проблемного сервиса:

```
docker logs qa_api_rest --tail 200
docker logs qa_kafka --tail 200
docker logs qa_portal --tail 200
```

---