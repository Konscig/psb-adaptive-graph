# Карта атрибутов для ИИ-извлечения фактов (уровень C — свободная проза)

**Branch**: `plan/preprocessing-formats`
**Created**: 2026-12-04
**Status**: Draft — атрибутный слой, архитектура обработки текста — следующий шаг
**Основание**: `specs/001-dms-coverage-mvp/data-model.md`, `spec.md` (FR-003, FR-013, FR-014, FR-023, FR-025, FR-028), `ai_experiments/protocol.md`, `ai_experiments/datasets/v1/cases.jsonl`, `backend/app/services/synthetic_seed.py` (`_add_case_evidence`), `artifacts/preprocessing-formats-plan.md` (уровни A/B/C)

---

## 1. Scope

Уровень C по классификации плана форматов: свободная проза без структуры «label: value» и без таблицы. Пример из `cases.jsonl`:

> «Синтетическая запись DEMO-106 сообщает, что команда насчитывает девятнадцать человек.»

Regex-baseline (`employee-count-rules-v1`) не извлекает числительное «девятнадцать» → полнота 6/7. ИИ должен покрыть именно этот разрыв. **Но** FR-025 ограничивает гипотезу извлечением фактов из синтетических заметок, а не прямым заполнением `dms_state` или `card_status`. Это задаёт главный принцип карты.

## 2. Главный принцип (архитектурное ограничение, не пожелание)

**ИИ извлекает факты (evidence), а не идентичность и не состояние.**

Три слоя, и ИИ живёт только в среднем:

| Слой | Что делает | Кто | Почему ИИ исключён |
|---|---|---|---|
| Идентичность и привязка | `source_client_id`, `inn`, `link_status` | Детерминированный regex + checksum + правило «INN в excerpt = verified» | FR-003: внутренний Client ID — основной ключ привязки. FR-013: факт без подтверждённой привязки НЕ включается в карточку. Если ИИ угадает `source_client_id` неверно — факт привяжется не к тому клиенту. Это нарушение FR-013, не «шум». |
| Факты (evidence) | `fact_kind`, `exact_excerpt`, `fact_value`, `as_of_date`, `locator` | **ИИ (уровень C)** + regex (уровень A/B) | Единственный слой, где ИИ добавляет ценность: числительные, диапазоны, относительные даты, имплицированные утверждения. |
| Состояние и статус | `dms_state`, `ns_state`, `card_status`, `joint_count` | Вычисляется card/bundle service из **verified** фактов | FR-014: card_status вычисляется из подтверждённых сведений, не назначается. FR-018: joint_count — агрегат. Если ИИ напрямую ставит `dms_state=present`, он обходит gate FR-013 (факт без verified-ссылки не используется). |

Следствие для карты: атрибуты «состояния» и «идентичности» в колонке «извлекать» **не появляются вообще**. Они либо детерминированные, либо вычисляемые. ИИ-словарь = только fact-атрибуты.

**Метод (по решению пользователя, 2026-12-04): rule-слой извлечения убран.** Никакого regex-извлечения фактов, header-matching'а как механизма, multi-strategy resolver'а. Извлечение = LLM со structured-output (SO/SGR): JSON-schema = Excel-поля (достаточны как цель, §3.1) + routing-metapola (§3.1a: `source_doc_id`, `snapshot_date`, `target_table`, `origin`) + dual-context (structured vs prose → какие поля схемы fillable; prose исключает `dms_state`/`ns_state`/`inn`/`source_client_id`). Multi-doc/multi-snapshot routing делает LLM (семантика «этот документ → компания X → следующий срез → таблица Y»), gate верифицирует неконформное. RAG/agent (Фаза 4) отбирает `{company → [doc_ids]}`, `{doc_id → snapshot_date}` — LLM получает отобранные документы, не весь корпус. **Baseline `employee-count-rules-v1` не удаляется** — это yardstick FR-023 (protocol.md), не production rule-слой. «Drop rules» = из production-извлечения, не из эксперимента.

## 3. Полная карта атрибутов

### 3.1 Извлекать (ИИ, уровень C)

| Атрибут | Тип | Пример в прозе | Ценность ИИ над regex | Жёсткое ограничение |
|---|---|---|---|---|
| `fact_kind` | enum | «численность», «штат», «ДМС подключён», «другой страховщик» | Классифицирует утверждение, даже когда формулировка не матчится к `_PATTERNS` | Должен матчиться к словарю §4. Неизвестный kind → не факт, а `information_gap` (не выдумывать) |
| `exact_excerpt` | verbatim string | «команда насчитывает девятнадцать человек» | Возвращает точный фрагмент источника, не пересказ. Это FR-025: факт без проверяемой ссылки не включается | **Первичный выход ИИ.** `fact_value` должен выводиться из excerpt, не наоборот. Если excerpt не найден в исходном тексте дословно — факт отбрасывается, не «улучшается» |
| `fact_value` | нормализованное | `19` из «девятнадцать»; `present` из «ДМС подключён с…» | Числительные→цифры, «подключён/есть/отключен»→enum. Regex не умеет «девятнадцать» | Должно быть выводимо из `exact_excerpt` тем же правилом, что baseline (иначе unsupported claim = нарушение FR-023). Если из excerpt нельзя вывести значение детерминированно — kind остаётся, value = NULL, не галлюцинируется |
| `as_of_date` | date | «на конец 2025», «в прошлом году», «с 10.01.2024» | Относительные/имплицированные даты. ISO-даты — regex | При невозможности — NULL, не «сегодня». NULL-date факт допустим (FR-013 показывает дату факта «если известна») |
| `locator` | string | «case synthetic-note-006», «строка 4, символ 32» | Для одно- note контекста — `case_id` (детерминировано). Для multi-doc — page/offset | В MVP одно-note → `case_id`. Не атрибут извлечения, а контекст. Помечено «ИИ» только для multi-doc будущего |

### 3.1a Routing metadata (обязательно в LLM-выводе — «оба документа → следующий срез → конкретные таблицы»)

Не поля факта, а поля записи. LLM эмитирует их вместе с record fields (§3.1); gate верифицирует (не regex, не header-match — rule-extraction убран по решению пользователя). Без них «часть фактов в этом документе, часть в том, оба → следующий срез → конкретные таблицы» невыразимо.

| Поле | Тип | Значение | Gate (post-LLM, верификация, не извлечение) |
|---|---|---|---|
| `source_doc_id` | string | Идентификатор документа-источника — из CIF `origin.source`, не свободный текст | Должен матчиться к `origin.source` одного из переданных документов; иначе отброшен (не выдуман) |
| `snapshot_date` | date | К какому срезу относится запись/факт — «следующий срез» из **контекста документа**, не «сегодня» | ISO-date, выводимая из контекста документа; если не выводится → NULL + `information_gap`, не предсказание. FR-010: отсутствие = gap. (В structured-upload пути `snapshot_date` — детерминированное поле файла, не routing — см. §3.4.) |
| `target_table` | enum | `ClientSnapshotProfile` \| `ClientProductState` \| `EvidenceItem` \| `PublicEvidenceItem` | whitelist; вне enum → отброшен. Определяет, в какую таблицу executor кладёт запись (FR-013: факт без verified-привязки → только в EvidenceItem/PublicEvidenceItem, не в Profile-слой) |
| `fact_kind` (для EvidenceItem-строк) | enum §4 | см. §4 | whitelist §4 |
| `origin` | string | row/col/bbox из CIF (не LLM-сочинённый) | копируется из CIF, gate сверяет с CIF. Без origin FR-004 «ошибка с полем и строкой» невыполним |

Routing делает LLM (семантика: «этот документ про компанию X, этот факт — следующий срез, эта запись — в ClientProductState»). Gate только отбрасывает неконформное. Это единственное место, где «drop rule layer» применяется к routing'у — regex-routing'а нет.

### 3.2 Не извлекать (детерминированный слой — НЕ ИИ)

| Атрибут | Почему не ИИ | Метод |
|---|---|---|
| `source_client_id` | FR-003: ключ привязки. ИИ-ошибка = факт не тому клиенту = прямое нарушение FR-013 | regex `DEMO-\d{3}` (уже в `_validate_rows` как `CLIENT_ID_NOT_SYNTHETIC`) |
| `inn` | 10 цифр + контрольная сумма. Галлюцинированная цифра = неверный ИНН = неверная verified-привязка | regex + `_inn_control_digit` (уже в `synthetic_seed.py`) |
| `link_status` | FR-002/FR-034: verified = точный ИНН-match, uncertain = совпадение только по названию. Это правило, не суждение. ИИ, назначающий `verified`, фабрикует подтверждение | детерминированно из `link_basis` + наличия ИНН в excerpt (уже в `public_seed_loader._reject_cross_mode_keys` и validate) |
| `link_basis` | Строка-объяснение, производна от `link_status`. ИИ может черновать текст, но не решать статус | шаблон от детерминированного слоя; ИИ-текст — только как черновик для человека, не в БД |

### 3.3 Не извлекать (вычисляемый слой — НЕ ИИ)

| Атрибут | Почему не ИИ | Метод |
|---|---|---|
| `dms_state` / `ns_state` | FR-010/FR-014: состояние — из подтверждённого подключения, не из утверждения в прозе. «ДМС подключён» в заметке — это **факт-клейм** (`dms_presence_claim`), а не `dms_state=present`. Иначе обход gate FR-013 | card service агрегирует verified `EvidenceItem` → state. ИИ-extract даёт `fact_kind=dms_presence_claim`, не `dms_state` |
| `card_status` (consider/caution/insufficient_data) | FR-014: статус соответствует подтверждённым сведениям, вычисляется. ИИ, назначающий `consider`, = предсказание пригодности — прямо запрещено FR-014/FR-015 | `card_service` из verified фактов + конфликтов + пробелов |
| `joint_count`, `low_n`, `is_suppressed` | FR-018: агрегат по известным состояниям | `bundle_analysis_service` |
| `information_gaps` | Пробел = отсутствие сведения, не «факт со значением NULL». ИИ не должен «закрывать» пробел выдуманным значением | card service из отсутствующих expected fact_kind'ов. `check_dms_presence` — gap-идентификатор (§4 не-в-словаре): отсутствие `dms_presence_claim` → этот gap, не fact |

### 3.4 Не извлекать (вне словаря заметок — структурные поля среза)

| Атрибут | Почему |
|---|---|
| `client_name`, `region`, `segment`, `city`, `activity_type`, `is_holding`, `is_active` | Поля профиля из snapshot, не из заметок. В прозе уровня C встречаются как контекст («клиент из Уральского региона»), но не как факт для карточки. FR-013: «данные о деятельности… используются только при наличии подтверждённого источника» — а источник для профиля = snapshot, не заметка. |
| `bank_product_context` | Контекст отображения, не факт. Не извлекается из заметок в MVP. |
| `snapshot_date` | Из файла/среза — в **structured-upload** пути (детерминированное поле файла, не извлекается). В **prose/multi-doc** пути становится routing-метаполем `snapshot_date` (§3.1a): LLM эмитирует для группировки по срезу, gate верифицирует «выводимо из контекста документа, иначе NULL+gap». Не «предсказание даты». |
| `observed_at` | Системное время получения, не текст заметки. |
| `package_id`, `generator_version`, `seed` | Воспроизводимость пакета, не содержание заметки. |

## 4. Словарь fact_kind — извлекать vs опустить

### В словаре (ИИ может вернуть)

| fact_kind | Откуда известно, что нужен | Пример excerpt | Нормализация value |
|---|---|---|---|
| `employee_count` | Эксперимент `cases.jsonl` (7 кейсов, baseline 6/7); seed card A/B/C | «численность — 125 сотрудников», «девятнадцать человек» | int из excerpt (level-C синтетическая заметка) |
| `official_employee_count` | seed card A `information_gaps: ["official_employee_count"]` — «официальная» = official source | «по данным ФНС численность 120» | **НЕ level-C LLM-словарь.** FR-034/035: официальная численность = публичный факт ФНС (численность/доходы/МСП), ручной сбор, путь `public_seed_loader` → `PublicEvidenceItem` (level A structured XML/JSON). FR-013: численность — только при подтверждённом источнике; источник для official = ФНС, не prose. В level-C словаре остаётся `employee_count` (синтетическая заметка); `official_employee_count` извлекается детерминированным public-путём, не LLM. |
| `other_insurer_dms` | seed card A `information_gaps: ["other_insurer_dms"]` — конкурентный ДМС | «ДМС оформлен в АльфаСтраховании» | string из excerpt (gate value-from-excerpt), **canonicalized against maintained insurer registry**: registry append-only, LLM-discovered; новое валидное название → append; повторное → resolve к существующей записи (dedupe). НЕ enum upfront, НЕ свободный текст в БД. Registry — normalizer-таблица, не LLM-вывод. |
| `dms_presence_claim` | prose «ДМС подключён с 10.01.2024» — утверждение, не состояние | «ДМС подключён с 10.01.2024» | `present` (как клейм, не как `dms_state`) |
| `ns_presence_claim` | аналогично для НС (только парный анализ) | «НС действует» | `present` |

### Не в словаре (ИИ не должен возвращать — отбрасывается, не маппится)

| Что | Почему опущено |
|---|---|
| `dms_state` / `ns_state` как fact_kind | Это вычисляемый слой (§3.3). Если ИИ вернёт `kind: dms_state` — отбрасываем, не маппим. Правильный вывод — `dms_presence_claim`. |
| `check_dms_presence` как fact_kind | **НЕ fact_kind — gap-идентификатор.** FR-010 (отсутствие записи = unknown/gap, не подтверждённое отсутствие) + FR-013 (карточка «пробелы и вопросы для проверки») + seed card B (`information_gaps: ["check_dms_presence"]`, не `expected_facts`). Отсутствие `dms_presence_claim` в прозе → `information_gap = check_dms_presence`, не извлекаемый факт. LLM, эмитирующий `check_dms_presence` как факт, закрывает пробел, который FR-010 требует оставить gap'ом → gate §5-6 отбрасывает. В whitelist словаря не входит. |
| `inn`, `client_name` как fact_kind | Идентичность (§3.2). Regex-слой. |
| `region`, `segment`, `activity_type` | Профиль (§3.4). Не факт из заметки. |
| Любой kind вне таблицы §4 | FR-023: unsupported claims = 0. Неизвестный kind = unsupported claim → отбрасывается на выходе ИИ, не проходит в `EvidenceItem`. Лучше потерять факт (полнота -1), чем вставить неподтверждённый (нарушение FR-023). |

## 5. Жёсткий gate на выходе ИИ (post-LLM, до CIF/EvidenceItem) — единственный retained rule-слой

Не архитектура (она позже), а инварианты, которые карта диктует и которые архитектура обязана реализовать. Это **не rule-слой извлечения** (regex/header-match убран по решению пользователя) — это post-LLM верификация, мандат FR-023/FR-025. Без неё LLM по умолчанию даёт unsupported claims > 0. Gate не извлекает; он отбрасывает неконформный LLM-вывод.

1. **Excerpt-first.** LLM возвращает `exact_excerpt` + `origin` (из CIF, gate сверяет) → система проверяет `excerpt in source_note` дословно по origin. Нет дословного вхождения → факт отброшен, `unsupported_claim_count += 1`. Никакого «улучшения» excerpt'а.
2. **Value-from-excerpt.** `fact_value` должно быть выводимо из `exact_excerpt` детерминированным нормализатором (для `employee_count` — baseline `_PATTERNS` как *верификатор*, не как извлечение; baseline остаётся yardstick'ом FR-023). Если нормализатор не выводит value из excerpt → `value = NULL`, kind сохраняется. LLM не «нормализует» свободно. (Baseline `employee-count-rules-v1` не удаляется — это измерительная линейка, не production rule-слой.)
3. **Kind-whitelist.** Только §4-словарь. Вне словаря → отброшено, warning.
4. **No-state, no-identity (prose-context).** LLM-вывод с `kind ∈ {dms_state, ns_state, inn, source_client_id, region, …}` в prose-пути → отброшено, warning. (В structured-upload пути `dms_state` — легитимная входная колонка Excel — dual-context §3.1a: схема одна, контекст решает, какие поля fillable.) FR-013/FR-014.
5. **Link не назначается LLM.** `link_status`/`link_basis` — детерминированный слой поверх excerpt (ИНН в excerpt → verified). LLM их не заполняет.
6. **Пробелы не закрываются выдумкой.** expected `fact_kind` не найден в прозе → `information_gap` (виден в карточке), не NULL-value факт. FR-010: отсутствие = gap, не ноль. Конкретно: отсутствие `dms_presence_claim` → gap `check_dms_presence` (§4 не-в-словаре); LLM не эмитирует `check_dms_presence` как факт — иначе закрывает пробел, который FR-010 требует оставить gap'ом.
7. **Routing-gate (новое, §3.1a).** `source_doc_id` должен матчиться к CIF `origin.source` переданного документа (не выдуман); `snapshot_date` — ISO, выводим из контекста документа, иначе NULL+gap (не предсказание); `target_table` — enum-whitelist, иначе отброшен. `origin` копируется из CIF, gate сверяет.

## 6. Что «опустить» означает практически

«Опустить» не значит «потерять данные». Это значит «другой слой, не ИИ»:

- **Идентичность** → regex-слой (уже есть в `_validate_rows`, `synthetic_seed`). Не трогаем.
- **Состояние** → card/bundle сервис (уже есть). Не трогаем.
- **Профиль** → snapshot profile (уже есть). Не трогаем.
- **Пробелы** → `information_gaps` (уже есть в seed expected_cases). ИИ их не «заполняет», а максимум *обнаруживает* как «факт не найден» (что уже делает baseline через пустой список).

Единственное, что ИИ добавляет к существующему: **числительные/имплицированные значения в `employee_count` и новые fact_kind'ы (`other_insurer_dms`, `dms_presence_claim`/`ns_presence_claim`) из свободной прозы.** `official_employee_count` — НЕ level-C (детерминированный public/ФНС путь, §4). `check_dms_presence` — НЕ fact_kind (gap-идентификатор, §4 не-в-словаре). Всё остальное — существующие слои.

## 7. Границы эксперимента (из protocol.md — не расширяем без заказчика)

- Текущий dataset `synthetic-notes-v1` — только `employee_count`. Расширение словаря до §4 — **новый dataset version** (`synthetic-notes-v2`), не правка v1.
- Criterion FR-023: полнота > baseline, attribution ≥ baseline, unsupported = 0. Расширение словаря повышает потолок полноты (больше expected facts), но baseline должен быть пересчитан на v2.
- Public-организации, банковские данные, отметки менеджера — **исключены** из AI-extraction (FR-025). Уровень C в этом проекте = синтетические заметки, не реальная проза аналитика. Реальная проза — вне MVP.

## 8. Открытые вопросы (для фазы архитектуры, не блокируют карту)

Решённые (2026-12-04, spec-grounded — не противоречат изначальным спецификациям):

1. **`official_employee_count`** — РЕШЕНО: **не level-C.** FR-034/035 (официальная численность = публичный факт ФНС, ручной сбор, `public_seed_loader` → `PublicEvidenceItem`) + FR-013 (численность только при подтверждённом источнике; источник для official = ФНС, не prose) + seed card A gap. → детерминированный public/ФНС путь (уровень A, существующий `public_seed_loader`), выпадает из LLM level-C словаря. В level-C остаётся `employee_count` (синтетическая заметка). Не противоречит FR-002/034 (режимы synthetic/public раздельны — official-численность идёт public-путём, не смешивается).
2. **`other_insurer_dms` — string + maintained registry (решение пользователя).** LLM извлекает название из excerpt (gate value-from-excerpt → дословно в источнике, не выдумано); canonicalizer сверяет с append-only registry (LLM-discovered); новое валидное → append; повторное → resolve к существующей записи (dedupe/canonicalize). Не enum upfront (нет источника списка), не свободный текст в БД (registry — normalizer-таблица, не LLM-вывод). FR-023 не нарушается: value выводится из excerpt, не фабрикуется.
3. **`check_dms_presence` — РЕШЕНО: не fact_kind, gap-идентификатор.** FR-010 (отсутствие записи = unknown/gap, не подтверждённое отсутствие) + FR-013 (карточка «пробелы и вопросы для проверки») + seed card B `information_gaps: ["check_dms_presence"]` (не `expected_facts`) + FR-025 gate §5-6. LLM не эмитирует его как факт; отсутствие `dms_presence_claim` в прозе → `information_gap = check_dms_presence`. Не противоречит FR-010/013/025.

Открытые (блокируют архитектуру, не карту):

4. **`dms_presence_claim` vs `dms_state`:** подтвердить, что клейм — отдельный kind, а не состояние. Архитектура обязана хранить клейм и состояние раздельно (FR-013/FR-014). Не блокирует карту.
5. **Value-from-excerpt для не-числовых kinds:** для `other_insurer_dms` value = название из excerpt. Как проверить дословно, если название в excerpt с кавычками/сокращением → нормализатор к registry (решение п.2 частично закрывает: canonicalizer сопоставляет excerpt-name → registry entry; точное вхождение excerpt в source всё равно gate'ится дословно, canonicalize — только после gate). Фаза архитектуры.

## 9. Файлы

| Файл | Действие |
|---|---|
| `artifacts/ai-fact-extraction-attributes.md` | этот файл |
| `artifacts/preprocessing-formats-plan.md` | §3.2 LLM-extraction + §3.1a routing schema ссылаются на этот словарь (kind-whitelist = §4; routing whitelist = §3.1a). Strategy 4 удалён (LLM заменил regex-prose). |
| `ai_experiments/datasets/v1/cases.jsonl` | не трогаем (v1 = employee_count only) |
| `ai_experiments/protocol.md` | не трогаем; расширение словаря → v2 dataset + protocol amendment, отдельный шаг |

## 10. Критерий готовности карты (для перехода к архитектуре)

- Каждый атрибут из data-model.md отнесён ровно к одной из четырёх колонок (извлекать / детерминированный / вычисляемый / вне словаря) — нет некатегоризированных.
- §4-словарь покрывает все `expected_facts` + `information_gaps` из `seed.json` expected_cases (A, B, C, G) — нет «висячих» gaps без kind. `check_dms_presence` покрыт как gap-идентификатор (§4 не-в-словаре), `official_employee_count` — как public/ФНС путь (вне level-C словаря).
- §8 Q1/Q2/Q3 закрыты spec-grounded решениями (не противоречат FR-002/010/013/014/023/025/034/035); Q4/Q5 открыты для архитектуры.
- Пункты §5 (gates) сформулированы как инварианты, не как пожелания — архитектура обязана их реализовать, не «учесть».
- §8.3 (`check_dms_presence` — факт или gap) — решение зафиксировано до архитектуры, т.к. меняет словарь.
