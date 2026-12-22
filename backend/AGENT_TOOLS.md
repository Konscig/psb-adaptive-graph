# Контракты инструментов агента

Открыть интерактивный Swagger: **http://127.0.0.1:8000/docs**, группа **agent tools**. Preview-маршруты только читают данные синтетической карточки. `card_id` задаёт компанию и срез, а модель получает только аргументы самой функции.

## `get_company_profile`

**Аргументы модели:** `{}`. **Preview:** `POST /api/v1/agent/tools/get_company_profile` с `{"card_id":"<UUID>"}`.

**Возвращает:** `company`, `source_client_id`, `profile`, массив `facts`, `manager_notes` (полные тексты заметок менеджера), `verified_sources` с названием источника, локатором, фрагментом и датой, `information_gaps`, `contradictions`, `recommendations` (рассчитанные темы по похожим компаниям с `similarity_percent`, `similar_group`, `shared_features`) и `recommendation_factors` (наблюдаемые параметры профиля, упоминания в заметке с точными фрагментами, список параметров, не наблюдаемых в срезе). Неподтверждённые сведения не попадают в `facts`.

```json
{"company":"Синтетическая компания 07","source_client_id":"DEMO-007","profile":{"segment":"средний","activity_type":"торговля"},"facts":[],"manager_notes":[],"verified_sources":[],"information_gaps":["verified_client_facts_not_available"],"contradictions":[],"recommendations":[]}
```

## `get_product_catalog_and_states`

**Аргументы модели:** `{}`. **Preview:** `POST /api/v1/agent/tools/get_product_catalog_and_states` с `{"card_id":"<UUID>"}`.

**Возвращает:** `meaning`, `catalog_size` и массив `products` всего каталога. У каждого продукта есть `code`, `name`, `kind`, `category`, `description`, **отдельное** `client_state`, `connected_at` и `disconnected_at`, если они записаны, а также `expert_family` — семейство экспертной матрицы (например, «ДМС», «Страхование», «Эквайринг») или `null`. Каталог не является доказательством подключения.

```json
{"meaning":"Каталог банка. Только client_state=present означает записанное подключение у компании.","catalog_size":42,"products":[{"code":"BANK-GUARANTEE","name":"БГ","kind":"bank","category":"Банковские","description":"Банковская гарантия для обеспечения обязательств.","client_state":"not_observed","connected_at":null,"disconnected_at":null}]}
```

## `compare_similar_companies`

**Аргументы модели:** `{"product_code":"BANK-GUARANTEE"}`. **Preview:** `POST /api/v1/agent/tools/compare_similar_companies` с `{"card_id":"<UUID>","product_code":"BANK-GUARANTEE"}`.

**Возвращает:** `product_code`, `comparable_count`, `present_count`, до пяти `examples` ID компаний, `state_counts` по всем состояниям, `observed_count`, `similar_groups` (группа, число сопоставимых и подключённых, `similarity_percent`, `shared_features`, примеры ID), `similarity_note` и пояснение `note`. Сопоставимость определяется совпадением сегмента **или** вида деятельности в том же срезе; сходство в процентах — эвристика по доступным параметрам профиля с весами экспертной матрицы, а не статистическая вероятность. `not_observed` и `unknown` не доказывают отсутствие потребности.

```json
{"product_code":"BANK-GUARANTEE","comparable_count":5,"present_count":2,"examples":["DEMO-003","DEMO-011"],"state_counts":{"present":2,"absent":1,"disconnected":0,"unknown":0,"not_observed":2},"observed_count":3,"note":"Учитываются записи текущего среза. not_observed и unknown не означают отсутствие продукта."}
```

## `search_public_product`

**Аргументы модели:** `{"product_code":"BANK-GUARANTEE"}`. **Preview:** `POST /api/v1/agent/tools/search_public_product` с `{"card_id":"<UUID>","product_code":"BANK-GUARANTEE"}`.

**Возвращает:** `product_code`, `status`, `results` (`title`, `url`, `snippet`), при необходимости `note` и `live_search_status`. Возможные статусы: `found`, `cached_official_source`, `no_official_results`, `search_unavailable`. Поиск ограничен официальным доменом `psbank.ru`; данные компании в запрос не уходят.

```json
{"product_code":"BANK-GUARANTEE","status":"cached_official_source","results":[{"title":"Банковские гарантии ПСБ","url":"https://www.psbank.ru/business/loans/guaranties","snippet":"Банк описывает гарантию как обеспечение обязательств по государственным и коммерческим контрактам."}],"note":"Ссылки проверены ранее; актуальность условий не подтверждена сервером.","live_search_status":"search_unavailable"}
```

Все точные входные и выходные JSON Schema доступны через `GET /api/v1/agent/tools` и OpenAPI `/openapi.json`. Примеры выше иллюстрируют форму ответа; числа и факты для выбранной карточки возвращаются из её реального среза.
