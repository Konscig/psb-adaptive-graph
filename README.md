# Анализ наполненности ДМС

Локальный демонстрационный MVP для анализа покрытия ДМС на синтетическом клиентском портфеле. Отдельный режим показывает заранее подготовленные публичные факты об организациях с источниками, датами, точными фрагментами и неизвестными полями. Синтетический и публичный наборы не связываются.

Спецификация, план и контрольные материалы находятся в [`specs/001-dms-coverage-mvp/`](specs/001-dms-coverage-mvp/). Исходное scope-решение зафиксировано в [`artifacts/validation-report.md`](artifacts/validation-report.md). Офлайн-эксперимент с ИИ завершился без кандидата и не включает ИИ в карточки.

## Быстрый запуск через Docker Compose

Требуется Docker Engine с поддержкой Compose. Все пользовательские HTTP-порты привязаны к loopback.

```sh
docker compose up --build -d
docker compose exec api python -m app.cli validate-package --path /app/data
docker compose exec api python -m app.cli load-demo-package --path /app/data
curl --fail http://127.0.0.1:8000/health
```

Откройте <http://127.0.0.1:8000>. Переключатель «Синтетический портфель / Публичные факты» меняет отдельные экраны. Public-экран читает только локальный seed; автоматического получения или обновления данных нет.

Для остановки:

```sh
docker compose down
```

`docker compose down -v` удаляет demo-хранилище и базу вместе с данными.

## Локальные команды разработчика

Backend использует Python 3.13, FastAPI и PostgreSQL 18; frontend — Node.js 24, React и Vite.

```sh
cd backend
uv sync --extra dev
./.venv/bin/python -m app.cli validate-package --path ../data
./.venv/bin/python -m app.cli validate-public-package --path ../data
./.venv/bin/python -m app.cli profile-performance --sizes 1000,10000,100000 --seed 20261130
./.venv/bin/pytest tests
cd ../frontend
npm ci
npm test
npm run build
npm run e2e
```

`profile-performance` генерирует воспроизводимые синтетические строки в памяти и замеряет покрытие, поиск подготовленных строк, построение графа и ограничение графового ответа. Это не замер PostgreSQL, браузера или сквозного HTTP-запроса; он не задаёт порогов времени. Для LCP нужно отдельно измерять браузерную сборку на согласованном демонстрационном компьютере.

Перед запуском Playwright установите Chromium командой `npx playwright install chromium`, если его ещё нет в окружении.

## Границы демонстрации

- В клиентском портфеле и отчётах используются только синтетические данные.
- Public-режим — read-only экран локального набора. В нём нет карточек, обратной связи, экспорта и live-получения источников.
- Переключатель демонстрационной роли управляет только интерфейсом и не является аутентификацией или контролем доступа.
- Неизвестное состояние ДМС/НС или клиента Банка не интерпретируется как отсутствие.
- ИИ остаётся выключенным: сохранён отчёт о неубедительном офлайн-эксперименте без результата модели-кандидата.

## Документы

- [Быстрый запуск и приёмочные проходы](specs/001-dms-coverage-mvp/quickstart.md)
- [Фактические результаты проверок](specs/001-dms-coverage-mvp/acceptance-report.md)
- [Спецификация](specs/001-dms-coverage-mvp/spec.md)
- [Архитектурный план](specs/001-dms-coverage-mvp/plan.md)

## Синтетические данные для демо

Инструкция: [data/fixtures/import/README.md](data/fixtures/import/README.md)

- `data/fixtures/import/` — срезы портфеля (CSV, TSV, XLSX)
- `data/fixtures/documents/` — документы менеджера (PDF, DOCX, XLSX)
