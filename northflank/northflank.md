# Deploy on Northflank (Free Tier): bots + admin + Postgres + Cron

В этом репозитории два сервиса и один CronJob:
- `bots` — один контейнер с **двумя Telegram-ботами** (QA и Support) в режиме polling
- `admin` — простая админка (FastAPI) с API-key защитой
- `kb-rebuild` (CronJob) — периодический пересбор KB индекса в Postgres

## 1) Что где лежит
- Dockerfile для ботов: `services/bots/Dockerfile`
- Dockerfile для админки: `services/admin/Dockerfile`
- KB: `data/qa_kb.md`
- Скрипт пересборки: `python -m diaverse_mvp.scripts.rebuild_kb`

## 2) Рекомендуемая схема ресурсов в Free tier
- 2 services: `bots`, `admin`
- 1 database addon: Postgres
- 1 cron job: `kb-rebuild`

## 3) Деплой через UI (самый простой путь)
1. Создай проект.
2. Добавь Addon → PostgreSQL.
3. Создай Secret group и **линкуй** Postgres connection string в переменную `DATABASE_URL`.
   - Если Northflank даёт ключ `POSTGRES_URI`, добавь alias `DATABASE_URL`.
   - Код также умеет читать `POSTGRES_URI` / `EXTERNAL_POSTGRES_URI`, но `DATABASE_URL` удобнее и стандартнее.
4. Service #1: `bots`
   - Source: Git repo
   - Build: Dockerfile → `services/bots/Dockerfile`
   - Command: default (как в Dockerfile)
   - Env vars (через Secret group):
     - `DATABASE_URL`
     - `TELEGRAM_QA_BOT_TOKEN`
     - `TELEGRAM_SUPPORT_BOT_TOKEN`
     - (опционально) `TELEGRAM_ALLOWED_CHAT_IDS`
5. Service #2: `admin`
   - Build: Dockerfile → `services/admin/Dockerfile`
   - Port: 8000 (HTTP, public)
   - Env vars:
     - `DATABASE_URL`
     - `ADMIN_API_KEY`
6. Cron job: `kb-rebuild`
   - Source: тот же repo
   - Dockerfile: можно взять `services/bots/Dockerfile`
   - Command override: `python -m diaverse_mvp.scripts.rebuild_kb`
   - Schedule: например, `0 3 * * *` (каждый день в 03:00)
   - Env vars:
     - `DATABASE_URL`
     - `KB_SOURCE_PATH=/app/data/qa_kb.md`

## 4) Важно про Telegram в группах (почему команды “не отвечают”)
Частая причина: включён **Privacy Mode** у бота. Тогда бот видит только команды и ответы, но не весь поток.
В группах:
- попробуй писать команду как `/qa@YourBotUsername вопрос`
- или отключи Privacy Mode в BotFather (если нужно, чтобы бот видел больше сообщений)

## 5) Безопасность MVP (минимум)
- Токены Telegram и `ADMIN_API_KEY` храни **только** в Northflank secrets (не в репозитории).
- Admin API всегда держи за `x-api-key` и по возможности добавь ограничения доступа (IP policies / auth), если доступно.
- Для ботов можно включить allow-list чатов через `TELEGRAM_ALLOWED_CHAT_IDS`.

## 6) Модерация warn/mute
Модерация работает в Support-боте. Чтобы мьют сработал:
- добавь Support-бота в группу как администратора
- включи права **Restrict members** (ограничение участников)

ENV переменные:
- `MODERATION_ENABLED=1`
- `MOD_MUTE_AFTER=3`
- `MOD_MUTE_MINUTES=10`
- `MOD_BANNED_WORDS` (список через запятую)

## 7) Использование админки
- Открой публичный домен сервиса `admin`
- UI: `/ui` (вставь `ADMIN_API_KEY` и пользуйся)
- Swagger: `/docs`

Эндпоинты модерации (требуют `x-api-key`):
- `GET /mod/user?chat_id=...&user_id=...`
- `GET /mod/recent?limit=...`
- `POST /mod/reset` JSON: `{ "chat_id": 123, "user_id": 456 }`

## 8) Панель кнопок в группе (SOS / GAID)
В Support-боте есть команда `/panel` (только для админов чата).
1) Добавь Support-бота админом (минимум: Pin messages; для mute ещё Restrict members).
2) В группе напиши: `/panel`
3) Бот отправит сообщение с кнопками **🆘 SOS** и **📖 GAID** и попробует закрепить его.
   Если не смог — закрепи сообщение вручную.

Примечание: если панель уже закреплена, повторный `/panel` сначала попробует **обновить закреплённое** сообщение,
чтобы не плодить новые. Если редактирование невозможно — бот создаст новую панель и закрепит её.
