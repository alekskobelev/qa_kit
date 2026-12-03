# Руководство по запуску стенда QA Kit

Это руководство описывает требования, запуск стенда, подключение к PostgreSQL и безопасный перенос данных с PostgreSQL 16 на PostgreSQL 18.

---

## 1. Что вам понадобится

Для запуска проекта необходимо:

1. Windows, macOS или Linux.
2. Git.
3. Docker Desktop (Windows/macOS) либо Docker Engine с Docker Compose plugin (Linux).
4. Интернет при первом запуске для загрузки образов.

Сервисы запускаются в контейнерах. Установленный на компьютере Python не требуется; Python-сервисы используют runtime 3.12 внутри Docker. Для SOAP используется Spyne 2.14.0; перед её импортом приложение регистрирует недостающие `six.moves`-совместимые модули из стандартной библиотеки.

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

Sentry для локального запуска необязателен. Чтобы отправлять исключения и логи уровня `ERROR` Python-сервисов в существующий проект Sentry, скопируйте `.env.example` в `.env` и задайте `SENTRY_DSN`. При пустом DSN отправка отключена, о чём сервисы предупреждают при запуске. Сам сервер Sentry в Compose не запускается. После изменения DSN пересоздайте Python-сервисы по команде из [руководства по фронтендам](/frontends/README.html). Не добавляйте DSN в Git и не записывайте в логи секреты или персональные данные.

### 4.1. Запуск всех сервисов

Для существующего стенда на PostgreSQL 16 сначала выполните процедуру обновления в разделе 4.3. Она сохраняет старый том и переносит данные в отдельный том PostgreSQL 18.

```
docker compose up -d --build
```

При первом запуске Docker скачает образы и соберёт локальные сервисы. Это может занять несколько минут. `-d` запускает контейнеры в фоне; смотрите состояние через `docker compose ps`, а логи — через `docker compose logs -f`.

Стенд готов, когда вы увидите сообщения вроде:

* `docker compose ps` показывает состояние контейнеров; PostgreSQL, Kafka и API должны перейти в `healthy`/`running`.
* Портал доступен на http://localhost:8090, Playground — http://localhost:8091.

### 4.2. Остановка стенда

При запуске в foreground остановите Compose:

```
CTRL + C
```

или выполните:

```
docker compose down
```

### 4.3. Обновление PostgreSQL 16 → 18

Для нового запуска используется PostgreSQL 18. У PostgreSQL 18 изменился каталог данных, поэтому старый том нельзя подключать как новый кластер. Существующий том `postgres_data` сохраняется как источник для миграции, новый кластер использует `postgres18_data`.

Если у вас уже есть данные в PostgreSQL 16, выполните миграцию из корня проекта в PowerShell. Команды не удаляют старый том:

```powershell
# Остановить контейнеры, но не удалять тома
docker compose down

# Запустить старый кластер из существующего тома на порту 15433
docker compose --profile pg16-migration up -d postgres16-migration
docker compose up -d postgres

# Дождаться healthy для обоих кластеров
docker compose --profile pg16-migration ps
docker compose ps postgres

# Подготовить каталог резервных копий
New-Item -ItemType Directory -Force .\backups

# Сохранить резервную копию в custom формате
cmd /c "docker compose --profile pg16-migration exec -T postgres16-migration pg_dump -U qa -d qa_kit -Fc > backups\qa_kit-pg16.dump"

# Перенести данные в новый кластер PostgreSQL 18.
# --clean применяется только к новой базе qa_kit в postgres18.
cmd /c "docker compose exec -T postgres pg_restore -U qa -d qa_kit --clean --if-exists --no-owner --no-acl < backups\qa_kit-pg16.dump"

# Проверить версию и количество заказов
docker compose exec -T postgres psql -U qa -d qa_kit -c "SELECT version();"
docker compose exec -T postgres psql -U qa -d qa_kit -c "SELECT count(*) AS orders_count FROM orders;"
```

Сверьте число заказов и другие нужные данные со старым кластером:

```powershell
docker compose --profile pg16-migration exec -T postgres16-migration psql -U qa -d qa_kit -c "SELECT count(*) AS orders_count FROM orders;"
```

После успешной проверки удалите только контейнеры, сохранив оба тома, и запустите весь стенд:

```powershell
docker compose --profile pg16-migration down
docker compose up -d --build
```

Не удаляйте `postgres_data` и файл `backups\qa_kit-pg16.dump`, пока не подтвердите, что мигрированные данные в PostgreSQL 18 полны. Чтобы подключить DBeaver к новому кластеру, используйте `127.0.0.1:15432`; старый кластер во время переноса доступен на `127.0.0.1:15433`.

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

Например, REST API:

```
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

> Это удалит тома `postgres_data` и `postgres18_data`. Все данные обеих версий будут потеряны.

---

## 7. Точки входа после запуска

### 7.1. Портал проекта (главный экран)

```
http://localhost:8090
```

### 7.2. Песочница (Playground)

```
http://localhost:8091
```

Используется для перехвата трафика (DevTools, Fiddler). Поддерживает REST, WebSocket и GraphQL.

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

Для временного подключения к старой базе PostgreSQL 16 во время миграции используйте порт `15433`. Не переключайте приложения на него для обычной работы: основной кластер проекта — PostgreSQL 18.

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