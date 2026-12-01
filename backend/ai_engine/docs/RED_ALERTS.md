# Запись RED-алерта в PostgreSQL

В прежнем сценарии с отдельной Redis-сессией backend вызывает этот внутренний маршрут после того, как сессия вернула `SYMPTOM_RED`. Тело содержит UUID события пропуска. UUID сессии передаётся в URL. Backend связывает их со своим событием и проверяет доступ. Сырые сообщения, имена и телефоны в таблицу не передаются.

Перед первым сохранением API читает фактическое решение из Redis. Выполнение возвращает запись PostgreSQL со статусом `pending`. Ключ события и ключ сессии уникальны. Повтор с той же парой возвращает исходную запись, даже после истечения Redis-сессии. Несовпадение UUID возвращает 409. Если RED ещё не записан, backend должен вызвать операцию до истечения Redis-сессии и повторять временные ошибки с теми же UUID.

Подключите PostgreSQL на тестовом стенде и примените миграцию к выделенной базе с согласованной схемой:

```bash
python3 -m pip install -r requirements-api.txt
for migration in sql/[0-9]*.sql; do
  psql "$CARDIOFLOW_ALERTS_PG_DSN" -v ON_ERROR_STOP=1 -f "$migration" || break
done
```

Затем запустите внутренний API с `CARDIOFLOW_ALERTS_PG_DSN`, `CARDIOFLOW_ADHERENCE_REDIS_URL` и `CARDIOFLOW_API_TOKEN` в окружении. Получите решение `SYMPTOM_RED` по [инструкции для Redis-сессии](ADHERENCE_REDIS.md) и выполните:

```bash
curl --fail-with-body -sS -X POST "http://127.0.0.1:8010/internal/v1/adherence/sessions/$SESSION_ID/red-alert" \
  -H "Authorization: Bearer $CARDIOFLOW_API_TOKEN" \
  -H 'Content-Type: application/json' \
  --data "$(printf '{"synthetic":true,"event_id":"%s"}' "$EVENT_ID")"
```

Для тестов используйте отдельную базу PostgreSQL и отдельный Redis. Тест создаёт и удаляет только свою временную схему PostgreSQL и свой ключ Redis.

```bash
PYTHONPATH=src python3 -m pytest -q tests/test_red_alert_postgres.py
```

Добавьте `CARDIOFLOW_TEST_PG_DSN` и `CARDIOFLOW_TEST_REDIS_URL` в окружение тестов, чтобы прошли интеграционные сценарии. Маршрутизация к конкретному врачу и интеграция с интерфейсом сайта остаются отдельными задачами.


## SSE и подтверждение обработки

Backend подписывается на внутренний поток через `GET /internal/v1/escalations/stream` с токеном сервиса. Браузер врача обращается к своему backend. Он проверяет доступ врача, связывает идентификатор события с пациентом и передаёт только доступные этому врачу алерты.

```bash
curl --no-buffer --fail-with-body -sS http://127.0.0.1:8010/internal/v1/escalations/stream \
  -H "Authorization: Bearer $CARDIOFLOW_API_TOKEN"
```

Каждый кадр `event: red-alert` содержит `id: <event_id>` и JSON записи PostgreSQL. Поток отдаёт ожидающие алерты, проверяет появление новых раз в секунду и закрывается примерно через минуту или после 500 событий. При ошибке БД после открытия возможен кадр `stream-unavailable` с последующим закрытием. Backend переподключается и удаляет дубли по `event_id`.

После сохранения алерта во входящих уведомлениях авторизованного врача backend вызывает:

```bash
curl --fail-with-body -sS -X POST "http://127.0.0.1:8010/internal/v1/escalations/$EVENT_ID/delivery-ack" \
  -H "Authorization: Bearer $CARDIOFLOW_API_TOKEN" \
  -H 'Content-Type: application/json' \
  --data '{"synthetic":true}'
```

Только после этого PostgreSQL меняет статус на `delivered`. Здесь он означает подтверждение обработки backend. Метка прочтения врачом в этот контракт не входит. При разрыве соединения неподтверждённые события повторяются, даже если клиент передал `Last-Event-ID`. Повторное подтверждение безопасно.

Чтобы прогнать реальный HTTP-тест, задайте `CARDIOFLOW_TEST_SSE=1` вместе с `CARDIOFLOW_TEST_PG_DSN`. Тест использует временный сервер Uvicorn на локальном порту.

[Демо входящих врача](DOCTOR_INBOX_DEMO.md) воспроизводит сохранение уведомления и ACK из отдельного тестового backend-клиента.


В [сценарии с журналом напоминаний](ADHERENCE_REDIS.md) алерт о жалобе создаётся в транзакции записи реплики. У алертов [из правил АД](PRESSURE_RULES.md) вместо UUID сессии заполнено поле `pressure_trigger`. Для маршрутизации используйте `event_id`.
