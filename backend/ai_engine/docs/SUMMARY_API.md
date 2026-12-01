# HTTP API сводки для backend

Сайт вызывает свой backend. Backend проверяет доступ врача, рассчитывает или загружает агрегаты и вызывает внутренний endpoint `POST /internal/v1/doctor-summaries`. Браузер получает от backend только нужные поля для карточки врача. Токен внутреннего API хранится на стороне backend и сервиса.

## Режимы

- `template` — локальный шаблон для отладки интеграции. Работает без API-ключа провайдера.
- `openai` — генерация через уже реализованный адаптер OpenAI с проверкой фактов. Требует установленного SDK, переменных `OPENAI_API_KEY` и `CARDIOFLOW_SUMMARY_MODEL`. Ошибка или неверный ответ модели возвращает HTTP 502.

Оба режима предназначены для синтетических агрегатов. Поле `synthetic: true` — декларация вызывающей стороны. Backend должен контролировать происхождение данных. Сервис не получает идентификаторы пациентов и сырые события.

## Локальный запуск

В первом терминале из корня проекта:

```bash
python3 -m pip install -r requirements-api.txt
export CARDIOFLOW_API_TOKEN="$(python3 -c 'from secrets import token_urlsafe; print(token_urlsafe(32))')"
export CARDIOFLOW_SUMMARY_MODE=template
PYTHONPATH=src python3 -m uvicorn cardioflow.summary_api:app_from_env --factory --host 127.0.0.1 --port 8010
```

Для запроса из другого терминала задайте в нём тот же `CARDIOFLOW_API_TOKEN`. Ниже готовый синтетический пример.

```bash
curl --fail-with-body -sS http://127.0.0.1:8010/internal/v1/doctor-summaries \
  -H "Authorization: Bearer $CARDIOFLOW_API_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"synthetic":true,"metrics":{"days":14,"measurement_adherence_pct":87.5,"missed_doses":2,"morning_systolic_change":3.5,"evening_systolic_change":-1.5,"alert_count":0}}'
```

Можно открыть `http://127.0.0.1:8010/docs` и использовать кнопку Authorize с тем же токеном. Успешный ответ содержит `mode` и массив `bullets` из четырёх строк. При неверном токене с корректным телом вернётся HTTP 401, при неверной структуре запроса — HTTP 422.

Для локальных тестов установите также `pytest` и `httpx`, затем запустите:

```bash
PYTHONPATH=src python3 -m pytest -q tests/test_summary_api.py
```

Выбор endpoint и полей — предложение для согласования с разработчиком backend. Подключение сайта, целевой БД и живой модели проверяются отдельно.

Маршрут [сводки из TimescaleDB](SUMMARY_TIMESCALE.md) делает расчёт из дневных записей внутри AI-сервиса. Маршрут с готовыми агрегатами по-прежнему доступен.
