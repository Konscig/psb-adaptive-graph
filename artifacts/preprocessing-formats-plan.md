# План реализации: предобработка офисных форматов для импорта в БД

**Branch**: `plan/preprocessing-formats`
**Created**: 2026-12-04
**Status**: Draft
**Основание**: анализ `import_parser.py`, `import_preview_service.py`, `spec.md` (FR-003, FR-004), ответ пользователя — форматы бизнес-аналитика (PDF/скан, Excel произвольного layout, DOCX), встроенный pipeline, XLS/XLSM не включаем.

---

## 1. Проблема

Текущий импорт (`app/services/import_parser.py`) принимает только **CSV** (UTF-8, `,`/`;`) и **XLSX** (один активный лист, первая строка = заголовок, дальше = записи). Это покрывает один layout — плоскую таблицу с заголовком в первой строке.

Бизнес-аналитик реально приносит:
- **PDF** — текстовые выгрузки и сканы (отчёты, справки, выгрузки из учётных систем)
- **Excel произвольного оформления** — merged-заголовки, multi-row header, поля вразброс (label в B2, value в C2), вертикальные layout, блоки «клиент на N строк», таблицы не с A1, несколько листов
- **DOCX** — таблицы Word + поля в прозе («Клиент: ООО Ромашка») + свободный текст без структуры («Клиент DEMO-001, ДМС подключён с 10.01.2024, численность 125»)
- **PDF** — то же самое: таблицы, label:value, и неструктурированная проза
- **CSV в CP1251** — банковские выгрузки, не UTF-8
- **TSV** — tab-separated, не распознаётся

Ни один из этих форматов сейчас не принимается: `UNSUPPORTED_FILE_TYPE` или молчаливое искажение (merged cell → пустая колонка, CP1251 → `CSV_ENCODING_INVALID`, второй лист → игнорируется).

## 2. Целевые форматы и границы

| Формат | Статус | Зависимость | Сложность |
|---|---|---|---|
| XLSX (гибкий layout) | **обязательно** | openpyxl (уже есть) | средняя |
| CSV (расширенный: TSV, CP1251, кавычки) | **обязательно** | встроенный `csv` + опциональный `chardet` | низкая |
| DOCX (таблицы + проза) | **обязательно** | `python-docx` (новая) | средняя |
| PDF (текстовый) | **обязательно** | `pdfplumber` (новая) | высокая |
| PDF (скан / изображение) | **вне первого шага** | VLM через Ollama (qwen2.5-vl / llava) + `pymupdf` для рендера | очень высокая |
| XLS / XLSM | **не включаем** | FR-003 запрещает | — |
| ODS | **не включаем** | не «чем пользуется аналитик» в этом scope | — |
| Parquet / Avro / HTML / RTF | **не включаем** | вне scope | — |

PDF-скан — отдельный путь: VLM получает изображение страницы + промпт со схемой (`_ALIASES`), возвращает JSON. Не в первом шаге, но интерфейс (CIF) проектируется так, чтобы VLM-адаптер встал без изменений resolver'а.

## 3. Архитектура: трёхслойный pipeline

```
upload (bytes) ──► Adapter (формат → CIF, структура с origin) ──► [RAG/agent: {company → [doc_ids]}, {doc_id → snapshot_date}] ──► LLM structured-output extraction (schema: Excel-поля + routing + dual-context) ──► post-LLM gates (FR-025) ──► extraction_router (snapshot_date+source_doc_id → таблицы) ──► _validate_rows (без изменений) ──► ImportPreview
```

Layout Resolver удалён из плана. Его работу делает LLM (семантическое извлечение + routing), не regex/header-matching. Детерминированная часть — не «resolver-слой», а post-LLM gates (FR-023/025) + `_validate_rows` (существующий).

### 3.1 Слой 1 — Adapter (формат → CIF, структура для LLM-входа)

Каждый адаптер — чистая функция `bytes → CIFDocument`. Не знает о схеме **и не знает о Excel-полях** — только о структуре своего формата: таблицы (ячейки с row/col/bbox), merged-регионы, prose, free_fields (label:value — как структура, не как извлечение). CIF — **входное представление для LLM** (тот же CIF идёт в VLM-путь Фазы 4 без изменений схемы), не для resolver'а (resolver'а нет).

**Почему CIF остаётся при отказе от rule-слоя**: LLM не должен получать сырые bytes (нет origin → gate excerpt-first невыполним, FR-004 «ошибка с полем и строкой» невыполним). Адаптеры дают LLM ячейки+origin+prose; LLM отдаёт schema-conform JSON с `exact_excerpt` + `origin`; gate проверяет `excerpt in source` по origin. Без CIF-origin gate не верифицируем — это не rule-слой, это provenance-контракт для FR-025.

Новый файл: `app/services/cif.py`

```python
@dataclass(frozen=True)
class CellOrigin:
    source: str            # "xlsx:Лист1", "pdf:page3", "docx:table2", "csv:row5"
    row: int               # 0-based в пределах источника
    col: int               # 0-based
    bbox: tuple[float, ...] | None = None   # x0,y0,x1,y1 (PDF/scan)
    confidence: float = 1.0                 # 0..1, для OCR/VLM

@dataclass(frozen=True)
class CIFCell:
    value: str | None
    origin: CellOrigin

@dataclass(frozen=True)
class CIFTable:
    header_rows: list[list[CIFCell]]   # 0..N строк заголовка
    body_rows: list[list[CIFCell]]     # строки данных
    merged: list[tuple[int, int, int, int]]  # r0,c0,r1,c1
    origin: str

@dataclass(frozen=True)
class CIFFreeField:
    key: str
    value: str | None
    origin: CellOrigin

@dataclass
class CIFDocument:
    tables: list[CIFTable]
    free_fields: list[CIFFreeField]
    prose: list[str]
    warnings: list[str]
    source_format: str     # "xlsx", "csv", "pdf", "docx"
    source_filename: str
```

### 3.2 Слой 2 — LLM structured-output извлечение + routing (правило-слой убран)

`app/services/llm_extraction.py` (новое) + `app/services/extraction_schema.py` (новое). Multi-strategy resolver (columnar / vertical / block / prose-regex) **удалён** — заменён одним путём: LLM со structured-output (SO/SGR) извлекает поля прямо в схему Excel-полей + routing-метаданные. Никакого regex-извлечения, никакого header-matching как механизма извлечения.

**Выходная схема (JSON-schema, constrained)** — два блока:

1. **Record fields** = поля примера Excel (достаточны как цель): `source_client_id`, `inn`, `client_name`, `region`, `segment`, `city`, `activity_type`, `employee_count`, `dms_state`, `ns_state`, `dms_connected_at`, `dms_disconnected_at`, `ns_connected_at`, `ns_disconnected_at`, `note`, `snapshot_date`.
2. **Routing metadata** (обязательна — это «оба документа → следующий срез → конкретные таблицы»): `source_doc_id` (идентификатор документа-источника), `snapshot_date` (к какому срезу относится факт/запись — явно, не «предсказанная дата», а выбранная из контекста документа), `target_table` (одна из: `ClientSnapshotProfile`, `ClientProductState`, `EvidenceItem`, `PublicEvidenceItem` — enum, не свободный текст), `fact_kind` (для EvidenceItem-строк — словарь §4 из `ai-fact-extraction-attributes.md`; для Profile/ProductState-строк — NULL).

**Multi-doc / multi-snapshot**: agent/RAG-слой (вне первого шага, интерфейс готов) возвращает `{company → [doc_ids]}` и `{doc_id → snapshot_date}`. LLM получает отобранные документы по компании и эмитирует записи с `source_doc_id` + `snapshot_date` + `target_table` — executor раскладывает по таблицам. Группировка по срезу — на стороне LLM (контекст документа), не на стороне regex.

**Что остаётся детерминированным (НЕ rule-слой извлечения — post-LLM инварианты FR-025):**
- `exact_excerpt in source_note` дословно, иначе факт отброшен (не «улучшен»)
- `fact_value` выводится из `exact_excerpt` тем же правилом, что baseline; иначе NULL
- `fact_kind` — только whitelist §4; вне словаря → отброшено + warning
- `kind ∈ {dms_state, ns_state, inn, source_client_id, region, …}` в ИИ-выводе → отброшено (для prose-уровня; для structured-Excel-уровня `dms_state` — валидная колонка, см. dual-schema ниже)
- `link_status`/`link_basis` ИИ не заполняет — детерминированный слой поверх excerpt (ИНН в excerpt = verified)
- `origin` (row/col/doc) обязателен в каждой записи схемы — без него FR-004 «ошибка с полем и строкой» невыполним

**Dual-schema (критично, не противоречие):** схема Excel-полей валидна для **structured-upload** пути (админ загружает плоский Excel — `dms_state` там легитимная входная колонка, `_validate_rows` её проверяет). Для **prose-extraction** пути та же JSON-schema, НО `dms_state`/`ns_state` исключены из извлекаемых полей prose-уровня: «ДМС подключён» в прозе → `fact_kind=dms_presence_claim` (EvidenceItem), не `dms_state=present`. Иначе обход gate FR-013. Схема одна, контекст (structured vs prose) определяет, какие поля схемы LLM разрешено заполнять. Structured-output schema выражает это как `oneOf` / per-context `required` — не как отдельные схемы.

Слой 2 возвращает `list[dict]` в том же формате, что удалённый resolver → существующий `_validate_rows` не меняется.

### 3.3 Слой 3 — Валидация (без изменений)

`import_preview_service._validate_rows` остаётся как есть. Ключи строк те же (`source_client_id`, `inn`, `dms_state`, …). Это значит: **ни одна существующая проверка не ломается**, тесты `test_import_preview.py` проходят без изменений.

## 4. Адаптеры — детальный план

### 4.1 `xlsx_flexible` (поверх текущего `_parse_xlsx`)

**Что меняется**: вместо `workbook.active` + первая строка = заголовок:

1. Итерировать **все листы** (`workbook.worksheets`).
2. Для каждого листа — собрать **все непустые ячейки** с координатами (не только от A1).
3. Определить **регионы таблиц**: связные блоки непустых ячеек, разделённые ≥2 пустыми строками/колонками.
4. Для каждого региона — снять `merged_cells`: заполнить все ячейки диапазона значением верхней-левой.
5. Определить **границу header/body**: первая строка региона, где ≥1 ячейка матчится к `_ALIASES` — header; всё ниже — body. Если ни одна строка не матчится — весь регион body (для block-стратегии).
6. Вернуть `CIFDocument` с одной таблицей на регион.

**Безопасность**: те же лимиты (10 МБ, 50k строк, 2000 zip entries, запрет формул/макросов/external links) — применяются **до** разбора, в `parse_upload`.

**Файл**: `app/services/format_adapters.py` — `parse_xlsx_flexible(content: bytes) -> CIFDocument`.

### 4.2 `csv_flexible` (поверх текущего `_parse_csv`)

**Что меняется**:

1. **Encoding**: попробовать UTF-8 → UTF-8-sig → CP1251 → CP866. Без `chardet` — явный fallback. `chardet` — опционально, если захочется auto-detect.
2. **Delimiter**: `csv.Sniffer` с `",;\t"` (добавить таб). Если sniff не сработал — эвристика по первой строке.
3. **Кавычки**: `csv.reader` со `strict=True` остаётся, но перед этим — замена `"`-аномалий (двойные кавычки внутри поля без экранирования) через `io.StringIO` с `newline=""`.
4. **TSV**: расширение `.tsv` → принудительный таб.

**Файл**: `app/services/format_adapters.py` — `parse_csv_flexible(content: bytes, filename: str) -> CIFDocument`.

### 4.3 `docx` (новый)

**Зависимость**: `python-docx>=1.2,<2`.

**Логика**:
1. `document.tables` → каждая таблица → `CIFTable` (header = первая строка, body = остальные).
2. `document.paragraphs` → для каждого параграфа: regex `^(.+?):\s+(.+)$` → `CIFFreeField(key, value)`. Ключ матчится к `_ALIASES` через `_normalize_header`.
3. Параграфы без «:» → `prose` (не выбрасывается — Strategy 4 разберёт синтетические паттерны).
4. Параграфы с «label: value» → `free_fields` (Strategy 2).
5. `document.inline_shapes` / изображения → `warnings` (не обрабатываем в первом шаге; для DOCX-сканов — тот же путь, что PDF-scan, вне Фазы 0–3).

**Файл**: `app/services/format_adapters.py` — `parse_docx(content: bytes) -> CIFDocument`.

### 4.4 `pdf_text` (новый)

**Зависимость**: `pdfplumber>=0.11,<1`.

**Логика**:
1. `pdfplumber.open(stream)` → для каждой страницы:
   - `page.extract_tables()` → каждая таблица → `CIFTable` (первая строка = header если матчится к `_ALIASES`, иначе body).
   - `page.extract_text()` → `prose`.
2. Если `extract_tables()` пусто, но `extract_text()` непусто → весь текст как `prose` + попытка regex-разбора на free_fields.
3. `pdfplumber` не рендерит изображения — если страница не содержит extractable text (возвращает `None`/пусто) → `warnings.append("pdf_no_text_layer")` → **флаг для VLM-пути** (не в первом шаге).

**Безопасность**: лимит страниц (например, 200), лимит размера файла (10 МБ — уже есть), таймаут на open (pdfplumber может висеть на сломанных файлах).

**Файл**: `app/services/format_adapters.py` — `parse_pdf_text(content: bytes) -> CIFDocument`.

### 4.5 `pdf_scan_vlm` (вне первого шага, интерфейс готов)

**Не реализуем в первом шаге.** Но CIF проектируется так, чтобы адаптер встал:

```
PDF bytes → render page to PNG (pymupdf) → Ollama VLM (qwen2.5-vl:3b) → JSON → CIFDocument
```

Промпт VLM: «Извлеки из документа следующие поля: [список `_ALIASES`]. Верни JSON: `{"fields": {...}, "tables": [...]}`. Если поле не найдено — не выдумывай.»

VLM-адаптер возвращает `CIFDocument` с `confidence=0.7` на всех ячейках. Resolver применяет те же стратегии. Валидация — та же.

**Файл (позже)**: `app/services/pdf_scan_adapter.py`.

## 5. Интеграция в `import_parser.py`

Текущий `parse_upload(filename, content)` — единая точка входа. Расширяем:

```python
SUPPORTED_SUFFIXES = {"csv", "tsv", "xlsx", "docx", "pdf"}

def parse_upload(filename, content, ...) -> ParsedUpload:
    # existing: suffix check, size check, empty check
    # new: route by suffix
    if suffix in {"csv", "tsv"}:
        cif = parse_csv_flexible(content, filename)
    elif suffix == "xlsx":
        cif = parse_xlsx_flexible(content)
    elif suffix == "docx":
        cif = parse_docx(content)
    elif suffix == "pdf":
        cif = parse_pdf_text(content)
        if cif_has_no_text_layer(cif):
            # textless PDF → scan path (not in step 1)
            raise UploadParseError("PDF_NO_TEXT_LAYER", "PDF appears to be a scan; OCR/VLM path is not yet available")
    else:
        raise UploadParseError("UNSUPPORTED_FILE_TYPE", ...)
    
    rows, columns, issues = resolve_layout(cif)
    return ParsedUpload(columns=columns, rows=rows, row_numbers=..., delimiter=..., content_sha256=..., parser_issues=issues)
```

`resolve_layout(cif)` — вызывает Layout Resolver, возвращает `(rows, columns, parser_issues)`. `ParsedUpload` **не меняется** — downstream (`preview_import`, `_validate_rows`) работает как раньше.

## 6. Layout Resolver — детальный план

`app/services/layout_resolver.py`

```python
def resolve_layout(cif: CIFDocument) -> tuple[list[dict[str, str | None]], list[str], list[dict]]:
    # Strategy 1: Columnar — первая строка каждой таблицы = заголовок
    for table in cif.tables:
        if table.header_rows or table.body_rows:
            header = table.header_rows[0] if table.header_rows else table.body_rows[0]
            columns = [cell.value or "" for cell in header]
            if _has_known_column(columns):
                rows = [_row_to_dict(r, columns) for r in (table.body_rows if table.header_rows else table.body_rows[1:])]
                return rows, columns, []
    
    # Strategy 2: Vertical — free_fields + "label: value" в ячейках
    fields = {ff.key: ff.value for ff in cif.free_fields}
    for table in cif.tables:
        for row in table.body_rows:
            for cell in row:
                if cell.value and ":" in cell.value:
                    key, val = cell.value.split(":", 1)
                    fields[_normalize_header(key.strip())] = val.strip()
    if "source_client_id" in fields and "client_name" in fields:
        return [fields], list(fields.keys()), []
    
    # Strategy 3: Block — повторяющийся паттерн
    # (не в первом шаге)
    
    # Strategy 4: Prose pattern extraction — синтетические паттерны MVP
    # Не AI: regex по известным паттернам DEMO-*, состояний, дат, численности.
    # Только для data_mode=synthetic. Public-проза не извлекается — остаётся prose.
    prose_rows = _extract_synthetic_prose(cif.prose)
    if prose_rows:
        return prose_rows, list(prose_rows[0].keys()), []

    raise UploadParseError("LAYOUT_NOT_RECOGNIZED", "Could not determine table layout")
```

`_has_known_column` — ≥1 нормализованный заголовок матчится к `_ALIASES`. Это отсекает таблицы без знакомых колонок (например, пустые или нерелевантные листы).

## 7. Фазы реализации

### Фаза 1 — адаптеры-структура-экстракторы + LLM-extraction schema (1 файл, ~250 строк)
- `app/services/format_adapters.py` — `parse_xlsx_flexible`, `parse_csv_flexible`, `parse_docx`, `parse_pdf_text`. **Не делают layout-solving** — только структура с origin'ами: таблицы (ячейки row/col/bbox), merged-регионы, prose, free_fields. Никакого header-matching, regex, block-detection. `layout_resolver.py` **не создаётся** (resolver удалён из плана — §3.2).
- `app/services/extraction_schema.py` — JSON-schema (Excel-поля + routing: `source_doc_id`, `snapshot_date`, `target_table`, `fact_kind`) + dual-context (structured vs prose → какие поля схемы LLM разрешено заполнять; prose-путь исключает `dms_state`/`ns_state`/`inn`/`source_client_id`).
- `app/services/llm_extraction.py` — вызов LLM (Ollama, qwen3:4b как в `evaluate-ai`), structured output по schema, `temperature 0`, `seed`, версии (model/prompt) в `DataSnapshot.change_set_json` (FR-032).
- Тесты: `tests/unit/test_format_adapters.py` (структура с origin, не строки), `tests/unit/test_extraction_schema.py` (dual-context: prose не принимает `dms_state`, structured принимает), `tests/unit/test_llm_extraction.py` (mock LLM → schema-conformance; gate: excerpt не в источнике → отброшен; gate: `dms_state` в prose-выводе → отброшен; gate: kind вне словаря → отброшен).
- Существующие `tests/integration/test_import_preview.py` — **проходят без изменений** (structured CSV/XLSX путь остаётся детерминированным — развилка №1, нужен ответ пользователя).

### Фаза 2 — multi-doc/multi-snapshot routing + gates (1 файл, ~150 строк)
- `app/services/extraction_router.py` — принимает LLM-вывод (записи с `source_doc_id`/`snapshot_date`/`target_table`/`fact_kind`), группирует по `snapshot_date`+`source_doc_id`, раскладывает по таблицам (`ClientSnapshotProfile`, `ClientProductState`, `EvidenceItem`, `PublicEvidenceItem`). **Не извлекает** — только routing + gate-проверки (§5 из `ai-fact-extraction-attributes.md`).
- Gates как post-LLM инварианты: excerpt-first (`exact_excerpt in source` дословно, иначе отброшен + `unsupported_claim_count`), value-from-excerpt (иначе NULL), kind-whitelist (только §4), no-state/no-identity (prose-context: `dms_state`/`inn`/`source_client_id` в ИИ-выводе → отброшен), link-детерминированный слой (ИНН в excerpt → verified; ИИ не заполняет).
- Тесты: routing (2 документа одной компании → 2 `snapshot_date` → правильные `target_table`), gate (excerpt не дословно → отброшен), gate (`dms_state` в prose → отброшен), gate (kind вне словаря → отброшен), gate (value не выводится из excerpt → NULL, kind сохранён).

### Фаза 3 — интеграция + E2E
- `import_preview_service` принимает CIF + LLM-вывод (не только bytes). Structured CSV/XLSX идёт детерминированным путём (развилка №1), prose/PDF/DOCX/multi-doc — LLM-путём.
- E2E: DOCX с prose «Клиент DEMO-001, ДМС подключён с 10.01.2024, численность 125» → LLM → 1 запись `EvidenceItem` (`fact_kind=employee_count`, `exact_excerpt` дословно). DOCX с «вроде бы подключала» → `information_gap`/warning, не факт.
- E2E: 2 документа одной компании, оба «следующий срез» → LLM эмитирует 2 `snapshot_date` → `extraction_router` раскладывает в `ClientSnapshotProfile` разных срезов + `EvidenceItem` с `source_doc_id` каждого.
- `expected_cases` из `seed.json` (A/B/C/G/D/E) совпадают через LLM-путь.

### Фаза 4 (вне первого шага) — pdf_scan_vlm + RAG/retrieve
- `app/services/pdf_scan_adapter.py` — рендер страницы → VLM (qwen2.5-vl) → CIF → тот же LLM-extraction путь (не отдельный).
- `app/services/doc_retriever.py` — RAG/agent: `{company → [doc_ids]}`, `{doc_id → snapshot_date}`. LLM получает отобранные документы по компании, не весь корпус.
- Тест: синтетический PDF-скан (рендер таблицы в изображение) → VLM → CIF → LLM → запись в правильную таблицу.

## 8. Зависимости

| Пакет | Версия | Зачем | Когда |
|---|---|---|---|
| `python-docx` | `>=1.2,<2` | DOCX таблицы + параграфы | Фаза 2 |
| `pdfplumber` | `>=0.11,<1` | PDF text + table extraction | Фаза 2 |
| `chardet` | `>=5,<6` | auto-detect encoding (опционально) | Фаза 1 (опция) |
| `pymupdf` | `>=1.24,<2` | рендер PDF → PNG для VLM | Фаза 4 |
| `ollama` | уже есть (CLI `evaluate-ai`) | VLM вызов | Фаза 4 |

`openpyxl`, `csv`, `hashlib`, `io`, `zipfile` — уже есть.

## 9. Тест-стратегия

### Сохранить (не ломать)
- `tests/integration/test_import_preview.py` — все 8 тестов проходят без изменений. `ParsedUpload` не меняется.
- `tests/contract/test_import_api.py` — контракт API не меняется (расширяем suffixes, не ломаем старые).

### Новые unit-тесты
- `test_cif.py` — CIF dataclasses, сериализация, равенство (CIF = структура с origin для входа LLM, не для resolver'а)
- `test_format_adapters.py` — xlsx_flexible (merged cells, multi-sheet, offset → структура+origin, **не строки**), csv_flexible (CP1251, TSV, кавычки → структура), docx (таблица + prose + origin), pdf_text (таблица, no-text-layer → warning flag)
- `test_extraction_schema.py` — dual-context: prose-schema rejects `dms_state`/`ns_state`/`inn`/`source_client_id` as fillable; structured-schema accepts Excel-колонки including `dms_state`; routing fields required in both
- `test_llm_extraction.py` — mock LLM: schema-conformance; excerpt-not-in-source → discarded+unsupported_claim; `dms_state` in prose output → discarded; kind outside §4 whitelist → discarded; value-not-derivable → NULL+kind kept
- `test_extraction_router.py` — 2 docs same company → 2 snapshot_date → correct target_table; grouping by snapshot_date+source_doc_id; gate passthrough (router не извлекает)

### Новые integration-тесты
- `test_import_preview_flexible.py` — загрузка `.docx` (prose) → LLM → preview → confirm → `EvidenceItem` snapshot
- `test_import_preview_pdf.py` — загрузка `.pdf` (текстовый) → LLM → preview → confirm
- `test_multi_doc_multi_snapshot.py` — 2 документа одной компании, оба «следующий срез» → 2 snapshot, разложены по таблицам; `source_doc_id` каждой записи указывает на свой документ

### Контрольные случаи (из spec expected_cases + ai_experiments)
- Синтетический seed (12 клиентов, 2 среза) — структурированный Excel → детерминированный путь → `expected_cases` совпадают (A/B/C/G/D/E).
- `ai_experiments/datasets/v1/cases.jsonl` (employee_count, baseline 6/7) — LLM-путь: excerpt-first gate даёт unsupported=0; полнота ≥ baseline на v1 (тот же criterion protocol.md). Расширение словаря §4 → `synthetic-notes-v2`, не правка v1.
- Public package — **не** через новый pipeline (отдельный `public_seed_loader`, не трогаем)

## 10. Влияние на spec

FR-003 сейчас: «Принимаются XLSX и CSV; CSV MUST быть в UTF-8 и может использовать запятую или точку с запятой. Форматы XLS и XLSM в MVP не входят.»

**Предлагаемое изменение** (после реализации):
- «Принимаются XLSX, CSV, TSV, DOCX, PDF (текстовый слой). CSV/TSV — UTF-8, CP1251, CP866; разделитель — запятая, точка с запятой, таб. XLS и XLSM не входят. PDF без текстового слоя (скан) — вне MVP.»

FR-004 — не меняется (лимиты 10 МБ / 50k строк применяются на уровне адаптера до CIF).

Edge cases — добавить:
- «Файл с несколькими листами: система выбирает лист с наибольшим числом распознанных строк; остальные листы — в `warnings` предпросмотра.»
- «DOCX без таблиц, только prose с label: value — обрабатывается как vertical layout.»
- «PDF без текстового слоя — блокирующая ошибка `PDF_NO_TEXT_LAYER` до появления VLM-пути.»

## 11. Открытые вопросы (не блокируют Фазу 0–1)

1. **VLM-модель**: `qwen2.5-vl:3b` (3B, влезает в демо-машину) или `llava`? Нужен тест на реальном скане. Не блокирует — CIF готов принять любой.
2. **`chardet` vs явный fallback**: chardet точнее, но добавляет зависимость. Явный fallback (UTF-8 → CP1251 → CP866) покрывает 95% банковских выгрузок. Решение — Фаза 1.
3. **Лимит страниц PDF**: 200? 500? Без основания — помечаю как предлагаемое допущение. Решение — Фаза 2.
4. **Промпт VLM**: фиксированный (схема `_ALIASES`) или динамический (по `detected_columns` из CIF)? Фиксированный проще, динамический точнее. Решение — Фаза 4.
5. **Несколько таблиц в одном PDF**: resolver выбирает с наибольшим body. Если две таблицы с данными — склеивать или брать первую? Решение — Фаза 2 (после реальных примеров).

## 12. Что НЕ делаем

- Не делаем rule-слой извлечения: multi-strategy resolver (columnar/vertical/block), `_ALIASES` header-matching как механизм извлечения, regex-prose Strategy 4 — удалены (решение пользователя). Structured CSV/XLSX upload сохраняет детерминированный `_validate_rows` — это валидация, не извлечение.
- **Не убираем post-LLM gates** (FR-023/FR-025 — требование спеки, не наш дизайн): excerpt-first, value-from-excerpt, kind-whitelist, no-state/no-identity, link-детерминированный слой. Без них LLM даёт unsupported claims > 0. Это не rule-слой извлечения, а инварианты верификации поверх LLM-вывода.
- **Не отдаём идентичность/состояние LLM** даже при отказе от rule-extraction: `source_client_id`/`inn`/`link_status` — детерминированный слой (regex+checksum+правило ИНН-в-excerpt); `dms_state`/`ns_state`/`card_status` — вычисляемый card/bundle слой. LLM извлекает `*_presence_claim` (EvidenceItem), не состояние — иначе обход FR-013/FR-014.
- Не добавляем XLS/XLSM — FR-003.
- Не добавляем ODS/Parquet/HTML/RTF — вне scope.
- VLM-scan + RAG/retrieve — не в Фазах 0–3, CIF→LLM→router интерфейс готов.
- **Baseline `employee-count-rules-v1` не удаляем** — измерительная линейка FR-023 (protocol.md), не production rule-слой. «Drop rules» = из production-извлечения, не из эксперимента (развилка №1).
- Не меняем `ImportPreview`/`ImportReport` persistence.

## 13. Критерий завершения фаз

- **Фаза 0**: `test_cif.py` зелёный, CIF сериализуется в JSON и обратно без потерь.
- **Фаза 1**: `tests/integration/test_import_preview.py` — все 8 тестов зелёные. Новый `xlsx_flexible` загружает синтетический seed (12 клиентов) через XLSX с merged-заголовком → 12 строк в preview. Новый `csv_flexible` загружает CP1251 CSV → 12 строк.
- **Фаза 2**: docx с таблицей → 12 строк. pdf_text с таблицей → 12 строк. pdf без текстового слоя → `PDF_NO_TEXT_LAYER`.
- **Фаза 3**: E2E docx → snapshot в БД. E2E pdf → snapshot в БД. `expected_cases` из `seed.json` совпадают.
- **Фаза 4**: синтетический PDF-скан (рендер таблицы в PNG) → VLM → CIF → 12 строк. Не блокирует сдачу MVP.

## 14. Файлы к созданию/изменению

| Файл | Действие | Фаза |
|---|---|---|
| `app/services/cif.py` | создать | 0 |
| `app/services/format_adapters.py` | создать | 1 |
| `app/services/layout_resolver.py` | создать | 1 |
| `app/services/import_parser.py` | изменить (route by suffix) | 1 |
| `app/services/import_preview_service.py` | изменить (accept CIF) | 3 |
| `backend/pyproject.toml` | изменить (deps) | 2 |
| `tests/unit/test_cif.py` | создать | 0 |
| `tests/unit/test_format_adapters.py` | создать | 1 |
| `tests/unit/test_layout_resolver.py` | создать | 1 |
| `tests/integration/test_import_preview_flexible.py` | создать | 3 |
| `specs/001-dms-coverage-mvp/spec.md` | изменить (FR-003) | после Фазы 3 |
| `artifacts/preprocessing-formats-plan.md` | этот файл | — |
