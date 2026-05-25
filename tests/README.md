# Тестовый слой проекта

В этой папке находится расширенный слой автоматизированного тестирования. Он дополняет существующий smoke-скрипт и Postman-коллекции.

## Группы тестов

- `e2e` - функциональные end-to-end сценарии через API и БД.
- `integration` - интеграционные проверки backend-модулей и контрактов API.
- `benchmark` - проверка метрик качества на синтетическом размеченном датасете.
- `db` - тесты, которые требуют `DATABASE_URL` и создают тестовые записи в PostgreSQL.

Smoke-проверка endpoint-ов остаётся отдельным быстрым сценарием:

```powershell
python scripts/smoke_api_endpoints.py
```

## Что покрывает e2e

E2E-тесты проверяют основной рабочий контур:

- создание обращения через `POST /ingest/message`;
- создание triage job после нового обращения;
- добавление сообщения клиента в существующий тикет;
- отображение асинхронных состояний карточки: `pending`, `stale_pending`, `stale_processing`, `ready`;
- сохранение structured-result анализа в `triage_runs`;
- наличие summary, top3 департаментов, confidence, questions, draft reply и KB refs;
- ручную корректировку маршрута специалистом через `PATCH /tickets/{ticket_id}/assign`;
- фиксацию routing feedback;
- изменение статуса тикета;
- обработку ошибки LLM: ошибка сохраняется в `raw_llm_output.error`, а карточка строится через retrieval fallback.

## Что покрывает integration

Интеграционные тесты проверяют:

- объединение retrieval-сигналов из профилей департаментов, похожих кейсов и KB;
- выбор релевантных KB-кандидатов;
- контракт `/tickets/{ticket_id}/agent-card` для ещё не обработанного triage;
- контракт `/stats/moderation` для dashboard-статистики.

## Что покрывает benchmark

Benchmark-слой использует датасеты:

```text
tests/fixtures/synthetic_triage_dataset.json
tests/fixtures/synthetic_triage_dataset_70.json
```

Он считает:

- `top1_accuracy` - совпал ли первый предложенный департамент с разметкой;
- `top3_recall` - попал ли правильный департамент в top3;
- `kb_hit_rate` - нашлась ли хотя бы одна ожидаемая KB-статья;
- `avg_confidence` - средняя уверенность retrieval;
- `needs_review_rate` - доля кейсов, которые система отправила на дополнительную проверку;
- `confusion_matrix` - матрица ошибок по департаментам.

Benchmark вызывает `TriageService.triage_preview`, поэтому он проверяет FAISS retrieval и confidence без вызова Gemini.

## Требования перед запуском

Для `e2e` и DB-интеграционных тестов нужны:

- настроенный `DATABASE_URL`;
- PostgreSQL с созданными таблицами;
- загруженные справочники департаментов и базы знаний;
- тестовый оператор.

Подготовка справочников:

```powershell
python scripts/seed_reference.py
```

Оператор по умолчанию:

```text
admin@example.com / admin123
```

При необходимости можно переопределить учётные данные:

```powershell
$env:TEST_OPERATOR_EMAIL="admin@example.com"
$env:TEST_OPERATOR_PASSWORD="admin123"
```

Для benchmark нужны собранные FAISS-индексы:

```powershell
python scripts/rebuild_indexes.py
```

Индексы должны находиться в:

```text
data/indexes/
```

## Запуск тестов

Все pytest-тесты:

```powershell
python -m pytest
```

Только e2e:

```powershell
python -m pytest -m e2e
```

Только integration:

```powershell
python -m pytest -m integration
```

Только benchmark-тесты метрик:

```powershell
python -m pytest -m benchmark
```

Только тесты, которым не нужна БД:

```powershell
python -m pytest -m "not db"
```

## Запуск синтетического benchmark

Обычный запуск:

```powershell
python scripts/benchmark_synthetic_triage.py
```

Запуск на расширенном датасете из 70 кейсов:

```powershell
python scripts/benchmark_synthetic_triage.py --dataset tests/fixtures/synthetic_triage_dataset_70.json
```

Запуск с quality gates и JSON-отчётом:

```powershell
python scripts/benchmark_synthetic_triage.py `
  --fail-under-top1 0.60 `
  --fail-under-top3 0.80 `
  --output benchmark_report.json
```

Если `top1_accuracy` или `top3_recall` окажутся ниже заданных порогов, скрипт завершится с ненулевым exit code.

## Важные замечания

- E2E и DB-тесты создают тестовые тикеты, сообщения, triage runs и routing feedback в текущей БД.
- Для изолированного CI лучше использовать отдельную тестовую PostgreSQL-базу.
- LLM в e2e не вызывается напрямую: сценарий ошибки LLM проверяется через monkeypatch и fake indexes.
- Benchmark тоже не вызывает Gemini, а оценивает retrieval-часть и качество маршрутизации по синтетической разметке.
