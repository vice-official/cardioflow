# Сводка из TimescaleDB

API `POST /internal/v1/doctor-summaries/from-db` принимает UUID синтетического пациента и дату окончания окна. Сервис читает дневные записи из hypertable `daily_stats`. Одна SQL-выборка считает агрегаты за 14 дней. Те же формулы и проверки используются в локальном SQLite. Выбранные агрегаты проходят Pydantic и попадают в текущий генератор сводки. UUID передаётся в БД как параметр. В запрос модели попадают только рассчитанные метрики.

Подготовьте отдельную синтетическую базу PostgreSQL с установленным расширением TimescaleDB. Для включения расширения, создания таблицы и загрузки примера задайте отдельный CARDIOFLOW_SUMMARY_ADMIN_DSN с правами миграции. Строке подключения API достаточно прав чтения таблицы и доступа к её схеме. В строке подключения для сервиса можно указать согласованный `search_path`. Схема должна содержать таблицу, а путь поиска должен включать схему расширения.

```bash
psql "$CARDIOFLOW_SUMMARY_ADMIN_DSN" -v ON_ERROR_STOP=1 -c 'CREATE EXTENSION IF NOT EXISTS timescaledb'
psql "$CARDIOFLOW_SUMMARY_ADMIN_DSN" -v ON_ERROR_STOP=1 \
  -f sql/timescale/001_create_daily_stats.sql \
  -f sql/timescale/002_seed_synthetic_daily_stats.sql
```

Укажите `CARDIOFLOW_SUMMARY_PG_DSN` в окружении API и запустите его по [общей инструкции](SUMMARY_API.md). В режиме `template` ключ OpenAI не нужен. Запрос из другого терминала с тем же токеном backend:

```bash
curl --fail-with-body -sS http://127.0.0.1:8010/internal/v1/doctor-summaries/from-db \
  -H "Authorization: Bearer $CARDIOFLOW_API_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"synthetic":true,"patient_id":"00000000-0000-4000-8000-000000000001","end_exclusive":"2026-11-30"}'
```

Ожидаются четыре пункта с результатами 96,43% замеров, 2 пропуска, динамика +4 утром и −2 вечером, 1 алерт. Синтетические строки помечаются при загрузке. Эта пометка описывает происхождение, а за сам источник отвечает backend. При нехватке дней, отсутствии запланированных замеров или невозможности сравнить две недели маршрут возвращает 422. При недоступной БД возвращается 503.

Для интеграционных тестов задайте `CARDIOFLOW_TEST_TIMESCALE_DSN` на отдельную базу с включённым расширением и выполните:

```bash
PYTHONPATH=src python3 -m pytest -q tests/test_summary_timescale.py
```

Интеграционный тест пройден на PostgreSQL 16.13 с TimescaleDB 2.32.1. Загрузка из исходной системы и замер с живой LLM остаются открытыми. На тестовом маршруте `mode` явно указывает, сработал шаблон или провайдер.


## Сквозной замер

Клиент замера использует HTTP и Pydantic. Драйвер PostgreSQL нужен серверу. В первом терминале с настроенными `CARDIOFLOW_SUMMARY_PG_DSN` и `CARDIOFLOW_API_TOKEN` установите зависимости и запустите API в шаблонном режиме:

```bash
python3 -m pip install -r requirements-api.txt
CARDIOFLOW_SUMMARY_MODE=template PYTHONPATH=src python3 -m uvicorn \
  cardioflow.summary_api:app_from_env --factory --host 127.0.0.1 --port 8010
```

Оставьте сервер запущенным и выполните замер во втором терминале с тем же `CARDIOFLOW_API_TOKEN`:

```bash
PYTHONPATH=src python3 -m cardioflow.summary_benchmark --mode template --requests 5
```

Команда измеряет время от отправки запроса до получения полного ответа. Это включает HTTP, чтение TimescaleDB, генерацию и серверную проверку. В отчёте — число успешных запросов, p50, p95 и максимум. Процентили считаются методом ближайшего ранга по валидным ответам. Успех замера требует, чтобы каждый запланированный запрос вернул четыре непустых пункта быстрее 1500 мс. Быстрые ошибки в метрики успешных ответов не входят.

Для проверки с моделью запустите сервер с `CARDIOFLOW_SUMMARY_MODE=openai`, настроенными `OPENAI_API_KEY` и `CARDIOFLOW_SUMMARY_MODEL`. Затем выполните:

```bash
PYTHONPATH=src python3 -m cardioflow.summary_benchmark --mode openai --requests 5
```

Каждый успешный запуск запроса в режиме OpenAI обращается к провайдеру. Запрос содержит `expected_mode`. Если ожидание расходится с настройкой сервера, API возвращает 409 до чтения БД и вызова модели. Результат режима `template` служит локальной отправной точкой. Критерий ТЗ требует измерения с живой моделью.
