# Контракт API: MVP анализа наполненности ДМС

Контракт следует уточнённой спецификации и проектному [API-инвентарю](../../../artifacts/api-inventory.md). Если старый инвентарь называет карточки рекомендациями, этот контракт использует нейтральные названия и описывает только свидетельства и состояние данных.

## Общие правила

- Base path: /api/v1; JSON в UTF-8; даты — ISO 8601, timestamps — UTC.
- Демонстрация обслуживает UI и API с одного origin на 127.0.0.1.
- Идентификаторы — UUID. Списки имеют pagination page/limit.
- Роль переключается только в UI и не является identity/access-control API.
- Synthetic snapshots допускают импорт, анализ, сравнение и экспорт. Public organizations доступны только для чтения.
- Все write-операции создают связанные события started и succeeded/failed с безопасными метаданными.
- Операции используют транзакции. Подтверждение import/revision должно быть идемпотентным: повтор одного request idempotency key не создаёт дубль.
- Успешный анализ сохраняет нормализованные filters и SHA-256 filters_hash, входные версии, версию правил и параметры.
- Неизвестный query/body field — ошибка валидации. Никакой endpoint не инициирует live-fetch внешних данных.
- Ошибка JSON: { "error": { "code": "VALIDATION_ERROR", "message": "…", "details": [] } }.

## Health и версия приложения

| Метод | Путь | Назначение |
|---|---|---|
| GET | /health | Проверка готовности API и БД; без бизнес-данных. |
| GET | /api/v1/meta | Версия API, pipeline/rules versions и статус доступности seed-пакетов. |

## Импорт и версии синтетических срезов

| Метод | Путь | Назначение |
|---|---|---|
| POST | /api/v1/imports/preview | Multipart CSV/XLSX; распознавание колонок, preview, ошибки и предупреждения. |
| GET | /api/v1/imports/preview/{preview_id} | Повторно прочитать preview до истечения 30 минут. |
| POST | /api/v1/snapshots | Подтвердить один preview; одна дата и один новый неизменяемый snapshot. |
| GET | /api/v1/snapshots | Список дат/версий, latest по каждой дате по умолчанию. |
| GET | /api/v1/snapshots/{snapshot_id} | Метаданные, facets и связанный import report. |
| POST | /api/v1/snapshots/{snapshot_id}/revisions | Применить массив изменений одним подтверждением и создать ровно один child version. |

Подтверждение загрузки содержит preview_id, column_mapping, snapshot_date и Idempotency-Key. Ошибки блокирующего уровня запрещают создание snapshot. Файл с несколькими датами не принимается.

Revision payload содержит changes[], expected_source_version и Idempotency-Key. Ответ содержит новый snapshot_id/version, parent_snapshot_id и карту изменённых сущностей. Исходная версия остаётся доступна.

Лимиты по умолчанию: 10 МБ и 50 000 строк; первые 500 issues и issues_total. Значения настраиваются под демо-набор. XLS и XLSM не поддерживаются.

## Покрытие, карточки и сравнения

| Метод | Путь | Назначение |
|---|---|---|
| GET | /api/v1/coverage/graph | Graph nodes/edges, агрегаты и легенда для synthetic snapshot; фильтры и группировка регион/сегмент/город/вид деятельности. |
| GET | /api/v1/clients | Поиск клиента в выбранном synthetic snapshot. |
| GET | /api/v1/clients/{client_id}/profiles/{snapshot_id} | Профиль, состояния продуктов, synthetic evidence. |
| POST | /api/v1/card-runs | Построить детерминированные карточки на snapshot + filters + rules_version. |
| GET | /api/v1/card-runs | История запусков карточек с версиями и фильтрами. |
| GET | /api/v1/cards | Карточки, отфильтрованные по snapshot, run и card_status. |
| GET | /api/v1/cards/{card_id} | Карточка, основания, пробелы и ссылки на факты. |
| POST | /api/v1/cards/{card_id}/feedback | Принять/отложить/отметить нерелевантной с обязательной причиной. |
| POST | /api/v1/comparisons | Сравнить две synthetic даты/версии и сохранить параметры/результат. |
| GET | /api/v1/comparisons/{run_id} | Прочитать сохранённое сравнение. |

Единый filters объект соответствует API-инвентарю: регион, сегмент, город, вид деятельности, активность, состояние ДМС, банковский продукт-контекст, диапазон численности и политика unknown attributes. Одинаковая канонизация применяется к графу, карточкам, анализу связки, сравнению и отчёту.

Graph response имеет nodes, edges, aggregates, legend, applied_filters, filters_hash, excluded_by_unknown и truncated. Для узлового состояния показывается present/absent/disconnected/unknown; связь uses_product создаётся только для present. Если видимых узлов больше 2 000, API возвращает агрегированные группы и truncated=true, сохраняя точные агрегаты и возможность поиска.

Card response разделяет card_status и product_state, перечисляет verified evidence, источники/точные фрагменты/даты, противоречия и information_gaps. Статус карточки не является оценкой вероятности покупки или пригодности. Public evidence в карточку не попадает.

Comparison response раздельно отражает изменение данных, состояние ДМС, unknown→known и вход/выход из фильтра. Фильтры применяются одинаково к обеим сторонам сравнения, а фактически применённые параметры возвращаются в ответе.

## Описательный анализ связки ДМС + НС

| Метод | Путь | Назначение |
|---|---|---|
| POST | /api/v1/bundle-analyses | Агрегат совместной встречаемости только для synthetic snapshot. |
| GET | /api/v1/bundle-analyses/{run_id} | Прочитать сохранённый расчёт и выбранный low_n. |

Запрос содержит snapshot_id, filters и целое low_n >= 1. UI по умолчанию предлагает 5, пользователь может изменить значение до запуска. Ответ содержит joint_count, known denominators for DMS and NS, unknown counts, shares, data_mode=synthetic, low_n, is_suppressed и reason. При joint_count < low_n скрывается только результат пары, с причиной. При достижении порога показывается агрегат, без текста «предложить», персонального кандидата или связи с карточкой клиента. Каждый расчёт сохраняет low_n и событие журнала.

## Публичные организации

| Метод | Путь | Назначение |
|---|---|---|
| GET | /api/v1/public-organizations | Read-only список seed организаций без статуса клиента Банка. |
| GET | /api/v1/public-organizations/{organization_id} | Публичные факты, источник, URL, фрагмент, даты, статус привязки и gaps. |

Факты verified выводятся в подтверждённый список, uncertain — в отдельном блоке с пояснением. Для public организация показывается как неизвестная по статусу клиента, ДМС и НС. Нет POST/PATCH/DELETE, AI, карточек, экспорта или live обновления в public режиме.

## Журнал событий и отчёты

| Метод | Путь | Назначение |
|---|---|---|
| GET | /api/v1/events | Пагинированный журнал с фильтрами по типу, результату, времени и связанному snapshot/run. |
| GET | /api/v1/events/{event_id} | Подробные метаданные события и ссылки на import report/run, без исходного содержимого. |
| POST | /api/v1/reports | Сформировать PDF/PPTX отчёт из synthetic запуска и выбранных полей. |
| GET | /api/v1/reports | История сохранённых отчётов. |
| GET | /api/v1/reports/{report_id} | Метаданные отчёта и параметры создания. |
| GET | /api/v1/reports/{report_id}/file | Скачать сохранённый отчёт. |
| POST | /api/v1/exports | Экспорт текущего synthetic графа в SVG/PNG/PDF/PPTX с выбранными полями и состоянием. |

Отчёт и графовый экспорт должны соответствовать snapshot/version, filters_hash, полям и видимому состоянию. Несоответствие фильтров исходного запуска возвращает 409 FILTERS_MISMATCH. Public organization ID не принимается ни в reports, ни в exports.

## Офлайн-команды, не HTTP API

- Подготовить и проверить synthetic package: детерминированный seed, версия генератора, два snapshot, контрольные кейсы, manifest.
- Проверить и загрузить public package: отдельный manifest и загрузчик, проверка источников/лицензионных условий и хешей.
- Выполнить AI extraction experiment: baseline, независимый synthetic eval, фиксированные версии runtime/model/prompt, метрики и отчёт. HTTP API обучения или загрузки модели нет.
