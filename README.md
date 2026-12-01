# CardioFlow — Интегрированная платформа мониторинга пациентов с гипертонией

Единый релизный архив, объединяющий веб-приложение (`frontend/doctor-dashboard`, `frontend/patient-pwa`, `backend`) и AI-модуль (`backend/ai_engine` из `CardioFlow-AI`).

## Что интегрировано
1. **AI-агент приверженности (`backend/app/modules/ai_adapter.py`)** — работает поверх графа состояний **LangGraph** (`cardioflow.adherence_workflow.AdherenceWorkflow`), локального int8-классификатора (`LocalInt8Classifier`) и фильтра клинической безопасности (`clinical_output_policy.protect_adherence_output`). Поддерживает переключение на OpenAI через `AI_AGENT_MODE=openai` и `OPENAI_API_KEY` в `.env`.
2. **Детерминированный движок правил АД (`backend/app/modules/rules_engine.py`)** — использует `cardioflow.pressure_rules.evaluate_pressure` для выявления пороговых превышений (`red`) и устойчивого тренда роста систолического АД (`yellow`).
3. **Клиническая сводка врача (`doctor_summary`)** — формирует верифицированные 14-дневные сводки по показателям пациента.
4. **Внутренние AI-контракты (`/internal/v1/...`)** — подключены в Swagger (`/docs`) для тестирования и интеграции.
5. **Исправлены фронтенд-баги** — экранирован JSX-символ в `TriagePage.tsx` и добавлен автоматический сброс просроченного токена `401` в `patient-pwa`.

## Быстрый старт (Docker)
```powershell
cd .\cardioflow\
docker compose up --build -d
```

## Адреса сервисов и демо-доступ
- **Кабинет врача:** http://localhost:3000 (`doctor@cardioflow.ru` / `doctor123`)
- **Дневник пациента (PWA):** http://localhost:3001 (инвайт-код: `CF-2026-DEMO`, телефон: `+79991234567`)
- **Swagger API (включая `/internal/v1/*`):** http://localhost:8000/docs

## Запуск тестов AI-движка внутри контейнера
```powershell
docker compose exec backend pytest /app/ai_engine/tests -q
```
