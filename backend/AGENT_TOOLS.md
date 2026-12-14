# Контракты инструментов агента

Открыть интерактивный Swagger: **http://127.0.0.1:8000/docs**, группа **agent tools**. Preview-маршруты только читают данные синтетической карточки. `card_id` задаёт компанию и срез, а модель получает только аргументы самой функции.

## `get_company_profile`

**Аргументы модели:** `{}`. **Preview:** `POST /api/v1/agent/tools/get_company_profile` с `{"card_id":"<UUID>"}`.

**Возвращает:** `company`, `source_client_id`, `profile`, массив `facts`, `verified_sources` с названием источника, локатором, фрагментом и датой, `information_gaps`, `contradictions`. Неподтверждённые сведения не попадают в `facts`.

```json
{"company":"Синтетическая компания 07","source_client_id":"DEMO-007","profile":{"segment":"средний","activity_type":"торговля"},"facts":[],"verified_sources":[],"information_gaps":["verified_client_facts_not_available"],"contradictions":[]}
```

## `get_product_catalog_and_states`

**Аргументы модели:** `{}`. **Preview:** `POST /api/v1/agent/tools/get_product_catalog_and_states` с `{"card_id":"<UUID>"}`.

**Возвращает:** `meaning` и массив `products` всего каталога. У каждого продукта есть `code`, `name`, `kind`, `category`, `description` и **отдельное** `client_state`. Каталог не является доказательством подключения.

```json
{"meaning":"Каталог банка. Только client_state=present означает записанное подключение у компании.","products":[{"code":"BANK-GUARANTEE","name":"БГ","kind":"bank","category":"Банковские","description":"Банковская гарантия для обеспечения обязательств.","client_state":"not_observed"}]}
```

## `compare_similar_companies`

**Аргументы модели:** `{"product_code":"BANK-GUARANTEE"}`. **Preview:** `POST /api/v1/agent/tools/compare_similar_companies` с `{"card_id":"<UUID>","product_code":"BANK-GUARANTEE"}`.

**Возвращает:** `product_code`, `comparable_count`, `present_count`, до пяти `examples` ID компаний. Сопоставимость определяется совпадением сегмента **или** вида деятельности в том же срезе. Ноль наблюдений не доказывает отсутствие потребности.

```json
{"product_code":"BANK-GUARANTEE","comparable_count":5,"present_count":2,"examples":["DEMO-003","DEMO-011"]}
```

## `search_public_product`

**Аргументы модели:** `{"product_code":"BANK-GUARANTEE"}`. **Preview:** `POST /api/v1/agent/tools/search_public_product` с `{"card_id":"<UUID>","product_code":"BANK-GUARANTEE"}`.

**Возвращает:** `product_code`, `status`, `results` (`title`, `url`, `snippet`), при необходимости `note` и `live_search_status`. Возможные статусы: `found`, `cached_official_source`, `no_official_results`, `search_unavailable`. Поиск ограничен официальным доменом `psbank.ru`; данные компании в запрос не уходят.

```json
{"product_code":"BANK-GUARANTEE","status":"cached_official_source","results":[{"title":"Банковские гарантии ПСБ","url":"https://www.psbank.ru/business/loans/guaranties","snippet":"Банк описывает гарантию как обеспечение обязательств по государственным и коммерческим контрактам."}],"note":"Ссылки проверены ранее; актуальность условий не подтверждена сервером.","live_search_status":"search_unavailable"}
```

Все точные входные и выходные JSON Schema доступны через `GET /api/v1/agent/tools` и OpenAPI `/openapi.json`. Примеры выше иллюстрируют форму ответа; числа и факты для выбранной карточки возвращаются из её реального среза.
