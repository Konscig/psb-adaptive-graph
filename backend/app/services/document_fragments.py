"""Read source text with stable locations for document import."""

import zipfile
from dataclasses import dataclass
from io import BytesIO
from itertools import groupby

from lxml import etree
from openpyxl import load_workbook

from app.services.import_parser import UploadParseError, _cell_value, validate_office_archive

_WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_W = f"{{{_WORD_NS}}}"
_ID_LABELS = {
    "id", "id клиента", "код клиента", "идентификатор", "идентификатор клиента",
    "клиент", "source client id", "client id",
}


@dataclass(frozen=True)
class Fragment:
    locator: str
    text: str
    scope: str
    table: str | None = None
    row: int = 0
    column: int = 0
    heading: bool = False
    page: int | None = None
    bbox: tuple[float, float, float, float] | None = None


def client_ids(text: str) -> set[str]:
    ids = set()
    def id_character(location):
        char = location[1]
        return char.isascii() and (char.isalnum() or char in "._-")

    for matches, group in groupby(enumerate(text), key=id_character):
        if not matches:
            continue
        parts = list(group)
        value = "".join(char for _, char in parts).rstrip("._-").casefold()
        if not value.startswith("demo-") or len(value) <= 5 or not value[5].isalnum():
            continue
        prefix = text[:parts[0][0]].rstrip(" \t\r\n:№=—-").casefold().split()
        if not prefix or prefix[-1] not in {"инн", "inn"}:
            ids.add(value)
    return ids


def read_fragments(
    suffix: str, content: bytes, *, max_rows: int, max_chars: int,
) -> tuple[list[Fragment], bool]:
    kind = suffix.upper()
    if suffix in {"docx", "xlsx"}:
        main_part = "word/document.xml" if suffix == "docx" else "xl/workbook.xml"
        validate_office_archive(content, kind=kind, main_part=main_part)
    fragments: list[Fragment] = []
    length = 0

    def add(fragment: Fragment) -> None:
        nonlocal length
        if not fragment.text.strip():
            return
        length += len(fragment.text) + len(fragment.locator) + len(fragment.scope)
        if length > max_chars:
            raise UploadParseError("DOCUMENT_INPUT_LIMIT", "Документ превышает лимит входа модели")
        fragments.append(fragment)

    try:
        formulas = False
        if suffix == "xlsx":
            formulas = _read_workbook(content, add, max_rows)
        elif suffix == "docx":
            _read_word(content, add, max_rows)
        elif suffix == "pdf":
            from app.services.document_pdf import read_pdf

            read_pdf(content, add, max_rows)
        else:
            raise UploadParseError("UNSUPPORTED_FILE_TYPE", "Неизвестный формат документа")
    except UploadParseError:
        raise
    except Exception as exc:
        raise UploadParseError(f"{kind}_INVALID", f"Не удалось прочитать документ {kind}") from exc
    return fragments, formulas


def _read_workbook(content: bytes, add, max_rows: int) -> bool:
    workbook = load_workbook(BytesIO(content), read_only=True, data_only=False, keep_links=False)
    formulas = False
    count = 0
    try:
        for sheet in workbook.worksheets:
            if sheet.sheet_state != "visible":
                continue
            table = f"лист:{sheet.title}"
            # Some producers declare a smaller used range than the actual cells.
            if (sheet.max_column or 0) > 1_000:
                raise UploadParseError("XLSX_COLUMN_LIMIT", "В листе слишком много столбцов")
            sheet.reset_dimensions()
            section = None
            for number, cells in enumerate(sheet.iter_rows(), start=1):
                if number > max_rows:
                    raise UploadParseError("ROW_LIMIT_EXCEEDED", "В листе слишком много строк")
                values = [cell for cell in cells if cell.value is not None]
                if not values:
                    section = None
                    continue
                count += 1
                if count > max_rows:
                    raise UploadParseError("ROW_LIMIT_EXCEEDED", "В книге слишком много строк")
                row_scope = f"{table}/строка:{number}"
                vertical = (
                    len(values) == 2 and isinstance(values[0].value, str)
                    and " ".join(values[0].value.casefold().replace("_", " ").split()) in _ID_LABELS
                    and client_ids(str(values[1].value))
                )
                if vertical:
                    section = (row_scope, tuple(cell.column for cell in values))
                elif section and tuple(cell.column for cell in values) != section[1]:
                    section = None
                for cell in values:
                    if cell.column > 1_000:
                        raise UploadParseError("XLSX_COLUMN_LIMIT", "В листе слишком много столбцов")
                    if cell.data_type == "f":
                        formulas = True
                        continue
                    value = _cell_value(cell.value, cell.data_type)
                    if value:
                        add(Fragment(f"{table}!{cell.coordinate}", value, section[0] if section else row_scope,
                                     table, number, cell.column))
    finally:
        workbook.close()
    return formulas


def _word_text(element) -> str:
    parts = []
    for node in element.iter():
        if node.tag == f"{_W}t":
            parts.append(node.text or "")
        elif node.tag in {f"{_W}br", f"{_W}cr", f"{_W}tab"}:
            parts.append("\t" if node.tag.endswith("}tab") else "\n")
    return "".join(parts)


def _read_word(content: bytes, add, max_rows: int) -> None:
    with zipfile.ZipFile(BytesIO(content)) as archive:
        parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
        root = etree.fromstring(archive.read("word/document.xml"), parser)
    if root.tag != f"{_W}document" or root.getroottree().docinfo.doctype:
        raise UploadParseError("DOCX_INVALID", "Некорректный основной раздел DOCX")
    body = root.find(f"{_W}body")
    if body is None:
        raise UploadParseError("DOCX_INVALID", "В DOCX отсутствует основной раздел")
    section = "текст:1"
    active_ids: set[str] = set()
    paragraph, table_number, count = 0, 0, 0
    for element in body:
        count += 1
        if count > max_rows:
            raise UploadParseError("ROW_LIMIT_EXCEEDED", "В DOCX слишком много абзацев или строк")
        if element.tag == f"{_W}p":
            paragraph += 1
            text = _word_text(element)
            ids = client_ids(text)
            style = element.find(f"{_W}pPr/{_W}pStyle")
            is_title = style is not None and style.get(f"{_W}val") in {"Title", "Heading1"}
            if is_title or (active_ids and ids and ids != active_ids):
                section = f"текст:{paragraph}"
                active_ids = ids
            elif ids:
                active_ids = ids
            add(Fragment(f"абзац:{paragraph}", text, section, heading=is_title))
        elif element.tag == f"{_W}tbl":
            table_number += 1
            table = f"таблица:{table_number}"
            table_rows: list[tuple[int, list[tuple[int, str]]]] = []
            vertical_ids: set[str] = set()
            for row, tr in enumerate(element.findall(f"{_W}tr"), start=1):
                count += 1
                if count > max_rows:
                    raise UploadParseError("ROW_LIMIT_EXCEEDED", "В DOCX слишком много абзацев или строк")
                leading = tr.find(f"{_W}trPr/{_W}gridBefore")
                col = 1 if leading is None else 1 + int(leading.get(f"{_W}val", "0"))
                cells: list[tuple[int, str]] = []
                for cell in tr.findall(f"{_W}tc"):
                    text = "\n".join(_word_text(p) for p in cell.findall(f"{_W}p"))
                    cells.append((col, text))
                    span = cell.find(f"{_W}tcPr/{_W}gridSpan")
                    col += 1 if span is None else max(1, int(span.get(f"{_W}val", "1")))
                table_rows.append((row, cells))
                if len(cells) == 2:
                    label = " ".join(cells[0][1].casefold().replace("_", " ").split())
                    if label in _ID_LABELS:
                        vertical_ids.update(client_ids(cells[1][1]))
            card_scope = f"{table}/карточка:{next(iter(vertical_ids))}" if len(vertical_ids) == 1 else None
            for row, cells in table_rows:
                locator = f"{table}/строка:{row}"
                scope = card_scope or locator
                for col, text in cells:
                    add(Fragment(f"{locator}/ячейка:{col}", text, scope, table, row, col))
