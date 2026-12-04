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
upload (bytes) ──► Adapter (на формат) ──► CIF ──► Layout Resolver ──► canonical rows ──► _validate_rows ──► ImportPreview
```

### 3.1 Слой 1 — Adapter (формат → CIF)

Каждый адаптер — чистая функция `bytes → CIFDocument`. Не знает о схеме, только о структуре своего формата. Выдаёт **CIF** — нормализованное промежуточное представление.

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

### 3.2 Слой 2 — Layout Resolver (CIF → canonical rows)

`app/services/layout_resolver.py`. Не знает о форматах, только о CIF и `_ALIASES`. Четыре стратегии, по очереди:

1. **Columnar** (текущее поведение) — первая строка `body_rows` каждой таблицы = заголовок, остальные = записи. Матчинг заголовка через существующий `_normalize_header` + `_ALIASES`.
2. **Vertical / label-value** — сканирует `free_fields` + все ячейки таблиц на паттерн «Метка: значение». Матчит ключ к `_ALIASES`. Если найдены `source_client_id` и `client_name` — строит одну строку. Покрывает Excel с полями вразброс и DOCX label:value.
3. **Block** — детектит повторяющийся паттерн из N строк (например, 6 строк на клиента). Группирует в блоки, каждый блок → одна запись. Для PDF-таблиц без заголовка и вертикальных Excel-блоков.
4. **Prose pattern extraction** (новый) — сканирует `prose` на известные **синтетические паттерны** MVP. Не NLP, не AI — regex по точным паттернам синтетического формата: `DEMO-\d{3}` → `source_client_id`, «подключён»/«есть» → `present`, «отключен» → `disconnected`, «не обнаружен» → `absent`, «неизвестно» → `unknown`, ISO-даты и «с \d{2}\.\d{2}\.\d{4}» → даты, «численность — \d+» → `employee_count`. Только для `data_mode=synthetic`. Для public/prose — не применяется (см. §12).

Стратегии 1–3 возвращают `list[dict[str, str | None]]` — те же ключи, что `_ALIASES`. Стратегия 4 возвращает тот же формат, но с `warnings` о непокрытом тексте (что не распознано — не выбрасывается, а помечается). Дальше — существующий `_validate_rows` без изменений.

**Граница AI**: стратегия 4 покрывает уровень B (синтетическая проза, известные паттерны). Уровень C (свободная проза реального аналитика — «вроде бы подключала, но точно не помню») — это US-008 AI-эксперимент, не предобработка. CIF спроектирован так, что AI-извлечённые факты (с `evidence_kind`, `exact_excerpt`, `source_observation_id`) ложатся в тот же resolver как `CIFTable`/`CIFFreeField` — но это отдельная фаза, не блокирующая 0–3.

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

### Фаза 0 — CIF-контракт (1 файл, ~80 строк)
- `app/services/cif.py` — dataclasses + сериализация
- Тест: `tests/unit/test_cif.py` — создание, равенство, сериализация

### Фаза 1 — xlsx_flexible + csv_flexible + prose extraction (1 файл, ~250 строк)
- `app/services/format_adapters.py` — `parse_xlsx_flexible`, `parse_csv_flexible`
- `app/services/layout_resolver.py` — columnar + vertical + **prose pattern extraction (Strategy 4)**
- Интеграция в `parse_upload` — route by suffix
- Тесты: `tests/unit/test_format_adapters.py`, `tests/unit/test_layout_resolver.py`
- Существующие `tests/integration/test_import_preview.py` — **должны пройти без изменений**
- Prose-тест: DOCX с «Клиент DEMO-001, ДМС подключён с 10.01.2024» → 1 строка в preview. DOCX с «вроде бы подключала» → `warnings`, не строка.

### Фаза 2 — docx + pdf_text (1 файл, ~150 строк)
- `parse_docx`, `parse_pdf_text` в `format_adapters.py`
- Зависимости в `pyproject.toml`: `python-docx`, `pdfplumber`
- Тесты: docx с таблицей + prose, pdf с таблицей, pdf без текстового слоя

### Фаза 3 — интеграция + end-to-end
- `import_preview_service` принимает CIF (не только bytes)
- E2E: загрузка `.docx` → preview → confirm → snapshot в БД
- E2E: загрузка `.pdf` (текстовый) → preview → confirm

### Фаза 4 (вне первого шага) — pdf_scan_vlm
- `app/services/pdf_scan_adapter.py`
- Рендер страницы → VLM через Ollama → CIF
- Промпт со схемой `_ALIASES`
- Тест: синтетический PDF-скан (рендер таблицы в изображение) → VLM → CIF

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
- `test_cif.py` — CIF dataclasses, сериализация, равенство
- `test_format_adapters.py` — xlsx_flexible (merged cells, multi-sheet, offset), csv_flexible (CP1251, TSV, кавычки), docx (таблица + prose), pdf_text (таблица, no-text-layer)
- `test_layout_resolver.py` — columnar (плоская таблица), vertical (label-value вразброс), block (повторяющийся паттерн), mixed (несколько таблиц → выбирает с наибольшим body)

### Новые integration-тесты
- `test_import_preview_flexible.py` — загрузка `.docx` → preview → confirm → snapshot
- `test_import_preview_pdf.py` — загрузка `.pdf` (текстовый) → preview → confirm

### Контрольные случаи (из spec expected_cases)
- Синтетический seed (12 клиентов, 2 среза) — загрузить через новый pipeline, сверить с `expected_cases` из `seed.json`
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

- Не трогаем `public_seed_loader.py` — отдельный путь для публичных данных, не через новый pipeline.
- Не трогаем `_validate_rows` — валидация корректна, проблема только на входе.
- Не меняем `ParsedUpload` — downstream не ломается.
- Не добавляем XLS/XLSM — FR-003.
- Не добавляем ODS/Parquet/HTML/RTF — вне scope «чем пользуется аналитик».
- VLM-scan — не в первом шаге, интерфейс готов.
- **Не извлекаем факты из свободной прозы реального аналитика (уровень C) в предобработке.** Это US-008 AI-эксперимент. Предобработка покрывает только уровень B — синтетические паттерны (Strategy 4). Проза, не матчнувшаяся к паттернам, остаётся в `warnings` предпросмотра как «нераспознанный текст», не выбрасывается.
- Не меняем `ImportPreview` / `ImportReport` persistence.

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
