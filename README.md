# Анализ наполненности ДМС

Локальный демонстрационный MVP для анализа портфеля и покрытия банковских и небанковских продуктов (включая ДМС и НС) на синтетическом клиентском портфеле, с ИИ-агентом по данным компании. Отдельный режим показывает заранее подготовленные публичные факты об организациях с источниками, датами, точными фрагментами и неизвестными полями. Синтетический и публичный наборы не связываются.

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

## Импорт синтетических документов

Штатные CSV, TSV и XLSX с распознаваемыми колонками (включая русские заголовки) обрабатываются детерминированно. Несопоставленные колонки не пропадают молча: импорт показывает предупреждение `UNMAPPED_COLUMNS`, которое нужно явно принять. Для свободного XLSX доступен режим «Извлечь поля моделью». DOCX и PDF с текстовым слоем используют его автоматически. Для PDF сохраняются номер страницы и координаты свидетельства. Загрузка PDF со сканами или паролем завершается до вызова модели. Проверьте поля и цитаты в превью, затем подтвердите дату и сохраните срез. Если известен шаблон колонок, в XLSX доступно и ручное сопоставление.

Облачное извлечение выключено по умолчанию. Для тестового подключения к Cloud.ru Foundation Models задайте `APP_DOCUMENT_LLM_ENABLED=true`, `APP_DOCUMENT_LLM_APPROVED_SHA256` (SHA-256 разрешённых синтетических файлов) и `LLM_API_KEY` из Cloud.ru. Endpoint по умолчанию — `https://foundation-models.api.cloud.ru/v1/chat/completions`, модель — `GigaChat/GigaChat-4-708B-A41`; при необходимости их можно переопределить через `APP_DOCUMENT_LLM_ENDPOINT` и `APP_DOCUMENT_LLM_MODEL`. Получайте ключ в разделе Foundation Models и храните его только в локальном `.env` или окружении. Для каждого разрешённого файла хеш вычисляется по исходным байтам; изменённый файл нужно проверить и разрешить заново.

Для лимита в 2 000 токенов **системных инструкций** установите [токенизатор GigaChat 4](https://huggingface.co/ai-sage/GigaChat4-708B-A41B/resolve/4606462222c96128c055763cebb5285a99c8f0e2/tokenizer.json) и задайте путь к нему через `APP_DOCUMENT_LLM_TOKENIZER_FILE`. Compose по умолчанию ищет его в `data/tokenizers/gigachat4.json`. Текст и структура документа передаются отдельным сообщением. Для него действует самостоятельный бюджет `APP_DOCUMENT_LLM_MAX_FRAGMENT_TOKENS`, по умолчанию 6 000 токенов на запрос. Большой документ делится на запросы с сохранением локаторов. Если его нельзя уложить в заданное число запросов, сервер отклоняет файл до обращения к провайдеру.

### Проверочные документы

В репозитории сохранены шесть синтетических наборов. В каждом `inputs/` содержит исходные документы, `cases.json` — ожидаемые поля, даты и решение о подтверждении, `sha256.json` — хеши исходных файлов.

- [Базовые DOCX и XLSX](artifacts/document-import-live-2026-12-07/cases.json)
- [Юридические DOCX и XLSX](artifacts/document-import-legal-stress/cases.json)
- [Документы со ссылками на приложения](artifacts/document-import-iterations/branching/cases.json) и [длинные документы](artifacts/document-import-iterations/long-form/cases.json)
- [Базовые PDF](artifacts/document-import-pdf-cycle/initial/cases.json) и [PDF со сложной вёрсткой](artifacts/document-import-pdf-cycle/edge-cases/cases.json)

Для ручной проверки выберите роль «Администратор» и откройте «Подготовить срез». В превью [акта сверки](artifacts/document-import-pdf-cycle/initial/inputs/01-legal-memo.pdf) должны появиться клиент `DEMO-P201`, численность `126` и дата `2026-11-30`. [Контрольный скан](artifacts/document-import-pdf-cycle/initial/inputs/07-image-only-control.pdf) должен получить ошибку `PDF_TEXT_LAYER_REQUIRED`. Для обоих файлов настройте разрешённые SHA-256 из манифеста набора.

Для живого прогона через штатный API в SQLite задайте `LLM_API_KEY` в окружении или корневом `.env`. После скачивания токенизатора в `data/tokenizers/gigachat4.json` выполните из корня репозитория:

```sh
cd backend
uv run --locked --extra dev --no-editable python ../artifacts/document-import-live-2026-12-07/run.py \
  --dataset ../artifacts/document-import-pdf-cycle/initial \
  --tokenizer ../data/tokenizers/gigachat4.json \
  --report local-live-results.json
```

Скрипт сверит хеши до сетевых вызовов и запишет сравнение с ожидаемыми значениями в `local-live-results.json` внутри выбранного набора. Укажите другой каталог через `--dataset`, чтобы прогнать другой набор.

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
- ИИ-агент в карточке работает только при настроенном GigaChat (`APP_DOCUMENT_LLM_ENABLED=true` и `LLM_API_KEY`). Без ключа или сети карточка показывает ошибку и кнопку повторного запуска. Предложения агента — проверяемые темы для разговора, а не рекомендация продукта; каталог из 42 банковских и небанковских продуктов не означает подключение.
- Данные менеджера из заметок и документов сохраняются как проверяемые источники; банковский контекст из явных фраз заметки («ЗП в ПСБ», «лизинг в ПСБ», «базовое РКО») учитывается отдельно от незавершённых планов («переводят ЗП»).

## Документы

- [Быстрый запуск и приёмочные проходы](specs/001-dms-coverage-mvp/quickstart.md)
- [Фактические результаты проверок](specs/001-dms-coverage-mvp/acceptance-report.md)
- [Спецификация](specs/001-dms-coverage-mvp/spec.md)
- [Архитектурный план](specs/001-dms-coverage-mvp/plan.md)
- [Агент компаний: архитектура и контракты](backend/AGENT_README.md)

## Синтетические данные для демо

Инструкция: [data/fixtures/import/README.md](data/fixtures/import/README.md)

- `data/fixtures/import/` — срезы портфеля (CSV, TSV, XLSX)
- `data/fixtures/documents/` — документы менеджера (PDF, DOCX, XLSX)
- `data/fixtures/documents/sha256.json` — SHA-256 документов для `APP_DOCUMENT_LLM_APPROVED_SHA256`
