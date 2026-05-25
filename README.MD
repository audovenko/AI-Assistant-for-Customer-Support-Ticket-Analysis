# Support AI Assistant

ИИ-ассистент для анализа и маршрутизации обращений в службе поддержки клиентов.

Система принимает обращения клиентов, сохраняет их как тикеты, запускает асинхронный triage, формирует карточку обращения для модератора, помогает выбрать маршрут, отправить ответ клиенту и при необходимости передать обращение в профильный департамент по email.

## Состав проекта

- `app/` - FastAPI backend, модели, схемы, репозитории, triage, FAISS indexing, SMTP escalation.
- `moderator_client/` - основная клиентская часть модератора на Gradio.
- `user_bot/` - пользовательский Telegram-бот.
- `moderator_bot/` - legacy-артефакт предыдущего этапа. Не является целевой клиентской частью и сейчас не развивается.
- `common/` - общие клиенты и утилиты для ботов.
- `scripts/` - seed, rebuild indexes и smoke-тесты endpoint-ов.
- `postman/` - Postman collections для ручной и CI-подобной проверки API.
- `sql/` - SQL-схемы.
- `data/indexes/` - FAISS-индексы и metadata.

## Требования

- Python 3.12+
- PostgreSQL
- Доступ к модели embeddings, используемой `sentence-transformers`
- Опционально: Gemini API key для LLM-части triage
- Опционально: SMTP-настройки для реальной email-эскалации

## Установка

Создайте и активируйте виртуальное окружение:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

Установите зависимости:

```powershell
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Если PowerShell запрещает запуск activation script, можно выполнить:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

## Переменные окружения

Создайте `.env` в корне проекта. Минимальный пример:

```env
DATABASE_URL=postgresql+psycopg://support_user:support_password@localhost:5432/support_ai
JWT_SECRET=replace-with-a-long-random-secret

GEMINI_API_KEY=
GEMINI_API_KEY_FALLBACK=
GEMINI_URL=https://generativelanguage.googleapis.com/v1beta/openai/
GEMINI_MODEL=gemini-2.5-flash
GEMINI_FALLBACK_MODELS=gemini-2.5-flash-lite,gemini-2.0-flash
GIGACHAT_API_KEY=
GIGACHAT_MODEL=GigaChat-2
GIGACHAT_VERIFY_SSL=false
LLM_FAILOVER_LOG_ENABLED=true

EMBEDDING_MODEL=ai-forever/sbert_large_nlu_ru
SBERT_DEVICE=cpu

BACKEND_BASE_URL=http://127.0.0.1:8000
SUPPORT_BACKEND_URL=http://127.0.0.1:8000

USER_BOT_TOKEN=
USER_BOT_OUTBOX_POLL_SECONDS=3

EMAIL_DELIVERY_ENABLED=false
EMAIL_DELIVERY_MODE=smtp
SMTP_HOST=
SMTP_PORT=465
SMTP_USERNAME=
SMTP_PASSWORD=
SMTP_FROM_EMAIL=support-ai@example.local
SMTP_FROM_NAME=Support AI
SMTP_USE_SSL=true
SMTP_USE_STARTTLS=false
DEPT_EMAIL_MAP={}
DEPT_EMAIL_DEFAULT=
```

Для демонстрации без реального SMTP оставьте `EMAIL_DELIVERY_ENABLED=false`. В этом режиме backend всё равно сохраняет попытки email-доставки со статусом `skipped`.

Пример SMTP-настроек для Mail.ru:

```env
EMAIL_DELIVERY_ENABLED=true
EMAIL_DELIVERY_MODE=smtp
SMTP_HOST=smtp.mail.ru
SMTP_PORT=465
SMTP_USERNAME=router22888@mail.ru
SMTP_PASSWORD=<пароль или пароль приложения>
SMTP_FROM_EMAIL=router22888@mail.ru
SMTP_USE_SSL=true
SMTP_USE_STARTTLS=false
```

Адрес профильного департамента можно хранить прямо в записи департамента. Для seed-файла `departments.json` поддерживается поле:

```json
{
  "dept_id": "D02",
  "name": "Оплата и биллинг",
  "escalation_email": "billing@example.com"
}
```

При email-эскалации адрес выбирается в таком порядке: `departments.escalation_email`, затем `DEPT_EMAIL_MAP`, затем `DEPT_EMAIL_DEFAULT`.

Важно: задайте длинный `JWT_SECRET`, особенно вне локальной демонстрации.

## Подготовка базы данных

Создайте PostgreSQL-базу и пользователя любым удобным способом. Пример через `psql`:

```sql
CREATE DATABASE support_ai;
CREATE USER support_user WITH PASSWORD 'support_password';
GRANT ALL PRIVILEGES ON DATABASE support_ai TO support_user;
```

Backend создаёт таблицы через SQLAlchemy при старте, но справочники нужно посеять отдельно:

```powershell
python scripts/seed_reference.py
```

Скрипт создаёт:

- департаменты из `departments.json`;
- KB articles из `kb_expanded_v1.json`;
- администратора по умолчанию: `admin@example.com / admin123`.

## Индексы FAISS

После seed-данных соберите FAISS-индексы:

```powershell
python scripts/rebuild_indexes.py
```

Индексы сохраняются в `data/indexes/`.

Для регулярной перестройки можно запустить worker:

```powershell
python -m app.run_index_worker
```

## Запуск backend

```powershell
uvicorn app.api:app --reload --port 8000
```

Документация API после запуска:

- Swagger UI: `http://127.0.0.1:8000/docs`
- OpenAPI JSON: `http://127.0.0.1:8000/openapi.json`

## Запуск triage worker

Triage выполняется асинхронно через `triage_jobs`. После создания или обновления тикета карточка анализа может появиться не сразу.

В отдельном терминале:

```powershell
python -m app.run_triage_worker
```

## Запуск Gradio-интерфейса модератора

Gradio UI является основной клиентской частью модератора:

```powershell
python -m moderator_client
```

По умолчанию интерфейс откроется на:

```text
http://127.0.0.1:7860
```

Backend URL по умолчанию:

```text
http://127.0.0.1:8000
```

Переопределить адрес backend можно через:

```env
SUPPORT_BACKEND_URL=http://127.0.0.1:8000
```

Возможности Gradio UI:

- вход оператора через backend auth;
- очередь тикетов;
- фильтры по статусу, департаменту, новым тикетам и `needs_review`;
- карточка triage;
- история сообщений;
- ручной assign;
- отправка уточняющего вопроса или ответа клиенту;
- изменение статуса;
- email-эскалация только с явно выбранным `dept_id`;
- просмотр истории email-доставок.

## Пользовательский Telegram-бот

Пользовательский контур можно запускать как Telegram-бот:

```powershell
python -m user_bot.bot
```

Нужны переменные:

```env
USER_BOT_TOKEN=...
BACKEND_BASE_URL=http://127.0.0.1:8000
```

Модераторский Telegram-бот остаётся в репозитории как legacy и не является текущей целевой клиентской частью.

## Основные API endpoint-ы

Авторизация:

- `POST /auth/login`
- `GET /auth/me`

Справочники:

- `GET /departments`

Тикеты:

- `GET /tickets`
- `GET /tickets/{ticket_id}/messages`
- `GET /tickets/{ticket_id}/agent-card`

Статистика модерации:

- `GET /stats/moderation`

Действия модератора:

- `POST /tickets/{ticket_id}/messages`
- `PATCH /tickets/{ticket_id}/status`
- `PATCH /tickets/{ticket_id}/assign`
- `POST /tickets/{ticket_id}/escalate`
- `GET /tickets/{ticket_id}/email-deliveries`

Служебные endpoint-ы:

- `GET /triage-jobs/{job_id}`
- `POST /index-jobs/rebuild`
- `GET /index-jobs/latest`
- `POST /indexes/reload`

## Email-эскалация

Routing decision pipeline для email-эскалации пока намеренно не подключён.

Поэтому клиентская часть не должна автоматически брать `top1` из triage как финальное решение. Модератор должен явно выбрать или ввести `dept_id`, и именно этот `dept_id` передаётся в:

```text
POST /tickets/{ticket_id}/escalate
```

Если `dept_id` не передан, backend сохраняет delivery attempt со статусом `skipped`.

Если `dept_id` передан, backend проверяет, что такой департамент есть в БД. Получатель письма берётся из `departments.escalation_email`, а если он не заполнен, используется fallback из `DEPT_EMAIL_MAP` или `DEPT_EMAIL_DEFAULT`.

Пример fallback-карты:

```env
DEPT_EMAIL_MAP={"D01":"auth-support@example.com","D02":"billing@example.com"}
DEPT_EMAIL_DEFAULT=support-routing@example.com
```

Каждая попытка доставки сохраняется в `email_deliveries` со статусом `pending`, `sent`, `failed` или `skipped`; историю можно смотреть через `GET /tickets/{ticket_id}/email-deliveries` и в Gradio-карточке тикета.

## Тестирование endpoint-ов

Smoke-тесты backend endpoint-ов:

```powershell
python scripts/smoke_api_endpoints.py
```

Скрипт проверяет positive и negative сценарии:

- login, me, departments;
- создание тестового тикета;
- очередь, сообщения, agent-card;
- assign, operator message, status, escalation, email deliveries;
- неверный пароль;
- отсутствие и невалидность токена;
- невалидный UUID;
- несуществующий тикет;
- неверный status;
- неверный `author_type`;
- пустой content;
- некорректный `quality_score`;
- escalation без `dept_id` со статусом `skipped`.

## Postman

В папке `postman/` лежат готовые коллекции:

- `postman/support_ai_backend.postman_collection.json` - happy-path и contract checks.
- `postman/support_ai_backend_negative.postman_collection.json` - negative/error-path checks.
- `postman/support_ai_local.postman_environment.json` - локальное окружение.

Порядок работы:

1. Запустите backend.
2. Импортируйте environment `Support AI Local`.
3. Импортируйте нужную collection.
4. Проверьте переменные `base_url`, `operator_email`, `operator_password`.
5. Запустите коллекцию через Postman Collection Runner.

## Рекомендуемый порядок запуска для демо

```powershell
python scripts/seed_reference.py
python scripts/rebuild_indexes.py
uvicorn app.api:app --reload --port 8000
```

В отдельных терминалах:

```powershell
python -m app.run_triage_worker
python -m app.run_index_worker
python -m moderator_client
```

После этого откройте Gradio UI и войдите под:

```text
admin@example.com / admin123
```

## Automated Test Layer

In addition to the smoke script and Postman collections, the project now has a pytest layer in `tests/`:

- `tests/e2e/` - functional flows: ticket creation, adding messages, async triage job state, structured triage persistence, manual route correction, LLM error fallback.
- `tests/integration/` - backend integration checks for retrieval, KB candidate selection, async agent-card state, and moderation dashboard contract.
- `tests/benchmark/` - metric tests for the synthetic benchmark logic.
- `tests/fixtures/synthetic_triage_dataset.json` - labeled synthetic dataset for routing quality checks.

Run all pytest tests:

```powershell
python -m pytest
```

Run by layer:

```powershell
python -m pytest -m e2e
python -m pytest -m integration
python -m pytest -m benchmark
```

E2E and DB integration tests require `DATABASE_URL`, seeded reference data, and a test operator:

```powershell
python scripts/seed_reference.py
```

The synthetic benchmark evaluates FAISS retrieval quality without calling Gemini:

```powershell
python scripts/benchmark_synthetic_triage.py
```

Run the same benchmark explicitly in fast retrieval-only mode:

```powershell
python scripts/benchmark_synthetic_triage.py `
  --dataset tests/fixtures/synthetic_triage_dataset_70.json `
  --mode retrieval_only `
  --output benchmark_report.json
```

Run the full triage pipeline benchmark with ticket/message persistence and LLM failover:

```powershell
python scripts/benchmark_synthetic_triage.py `
  --dataset tests/fixtures/synthetic_triage_dataset_70.json `
  --mode full_pipeline `
  --limit 10 `
  --sleep-seconds 3 `
  --out results/triage_full_pipeline_test
```

Full pipeline artifacts:

```text
results/triage_full_pipeline_test/summary.json
results/triage_full_pipeline_test/cases.jsonl
results/triage_full_pipeline_test/cases.csv
results/triage_full_pipeline_test/confusion_matrix.csv
results/triage_full_pipeline_test/errors.jsonl
```

Use `--resume` to skip case ids already present in `cases.jsonl`.

With quality gates:

```powershell
python scripts/benchmark_synthetic_triage.py --fail-under-top1 0.60 --fail-under-top3 0.80 --output benchmark_report.json
```

## Примечания

- Triage асинхронный, поэтому карточка обращения может быть пустой сразу после создания тикета. Используйте кнопку обновления в UI.
- Ручной assign фиксирует маршрут и защищает его от автоматической перезаписи новым triage.
- Для реальной email-доставки настройте SMTP и `departments.escalation_email`; `DEPT_EMAIL_MAP` можно оставить как fallback.
- Для production-сценариев замените дефолтного администратора и задайте сильный `JWT_SECRET`.
