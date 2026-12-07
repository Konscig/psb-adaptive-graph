"""Read visible text and ruled tables from a PDF, retaining page coordinates."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from io import BytesIO
from itertools import groupby
from statistics import median

import pdfplumber
from pdfminer.pdfdocument import PDFPasswordIncorrect
from pdfplumber.page import Page
from pdfplumber.utils.exceptions import PdfminerException

from app.services.document_fragments import Fragment, client_ids
from app.services.import_parser import UploadParseError
from app.services.pdf_layout import Box, Line, borderless_tables, merge_words, physical_lines, reading_zones

_MAX_PAGES = 80
_MAX_PAGE_CHARACTERS = 80_000
_MAX_PAGE_GRAPHICS = 8_000
_MAX_PAGE_IMAGES = 128


@dataclass(frozen=True)
class RegisterTail:
    table: str
    last_row: int
    columns: tuple[tuple[float, float], ...]
    id_column: int
    name_column: int


def read_pdf(content: bytes, add: Callable[[Fragment], None], max_rows: int) -> None:
    if not content.startswith(b"%PDF-"):
        raise UploadParseError("PDF_SIGNATURE_INVALID", "Содержимое файла не соответствует формату PDF")
    try:
        with pdfplumber.open(BytesIO(content), unicode_norm="NFC") as pdf:
            if pdf.doc.encryption:
                raise _encrypted_pdf()
            if len(pdf.pages) > _MAX_PAGES:
                raise UploadParseError("PDF_PAGE_LIMIT", "В PDF слишком много страниц")
            _read_pages(pdf.pages, add, max_rows)
    except PDFPasswordIncorrect as exc:
        raise _encrypted_pdf() from exc
    except PdfminerException as exc:
        if exc.args and isinstance(exc.args[0], PDFPasswordIncorrect):
            raise _encrypted_pdf() from exc
        raise


def _encrypted_pdf() -> UploadParseError:
    return UploadParseError("PDF_ENCRYPTED", "Защищённые PDF не поддерживаются")


def _read_pages(pages: list[Page], add: Callable[[Fragment], None], max_rows: int) -> None:
    from app.services.import_preview_service import _ALIASES, _normalize_header

    labels = {_normalize_header(alias): field for field, aliases in _ALIASES.items() for alias in aliases}
    owner: set[str] = set()
    scope = "pdf:текст:1"
    count = 0
    previous_table = None
    for original in pages:
        page = _visible_area(original).dedupe_chars()
        heading = None
        try:
            visible_chars = page.chars
            if len(visible_chars) > _MAX_PAGE_CHARACTERS or (
                len(page.lines) + len(page.rects) + len(page.curves) > _MAX_PAGE_GRAPHICS
                or len(page.images) > _MAX_PAGE_IMAGES
            ):
                raise UploadParseError("PDF_COMPLEXITY_LIMIT", "Страница PDF превышает лимит сложности разбора")
            if _raster_only(page, visible_chars):
                raise UploadParseError(
                    "PDF_TEXT_LAYER_REQUIRED", f"Страница {page.page_number} не содержит пригодного текстового слоя",
                )
            items, previous_table = _register_continuations(
                _page_fragments(page), previous_table, lambda text: labels.get(_normalize_header(text)),
            )
            for item in items:
                count += 1
                if count > max_rows:
                    raise UploadParseError("ROW_LIMIT_EXCEEDED", "В PDF слишком много текстовых фрагментов и ячеек")
                if item.table:
                    if heading:
                        add(replace(heading, scope=scope))
                        heading = None
                    add(item)
                    continue
                ids = client_ids(item.text)
                if item.heading and not ids:
                    if heading:
                        add(replace(heading, scope=scope))
                    heading = item
                    continue
                if ids and ids != owner:
                    scope = heading.locator if heading else item.locator
                if ids:
                    owner = ids
                if heading:
                    add(replace(heading, scope=scope))
                    heading = None
                add(replace(item, scope=scope))
            if heading:
                add(replace(heading, scope=scope))
        finally:
            page.close()
            original.close()
    if not count:
        raise UploadParseError("PDF_TEXT_LAYER_REQUIRED", "В PDF не найден пригодный текстовый слой")


def _box(obj) -> Box:
    return (obj["x0"], obj["top"], obj["x1"], obj["bottom"])


def _visible_area(page: Page) -> Page:
    crop = page.cropbox
    current = page.bbox
    visible = (max(crop[0], current[0]), max(crop[1], current[1]),
               min(crop[2], current[2]), min(crop[3], current[3]))
    return page if visible == current else page.crop(visible)


def _within(char, bbox: Box) -> bool:
    x0, y0, x1, y1 = bbox
    return x0 <= (char["x0"] + char["x1"]) / 2 < x1 and y0 <= (char["top"] + char["bottom"]) / 2 < y1


def _raster_only(page: Page, chars) -> bool:
    bounds = []
    for image in page.images:
        box = _box(image)
        visible = (max(box[0], page.bbox[0]), max(box[1], page.bbox[1]),
                   min(box[2], page.bbox[2]), min(box[3], page.bbox[3]))
        if visible[0] < visible[2] and visible[1] < visible[3]:
            bounds.append(visible)
    if _image_coverage(bounds) < page.width * page.height * 0.55:
        return False
    meaningful = [char for char in chars if char.get("text", "").isalnum()]
    return len(meaningful) < 60 and not any(_within(char, box) for char in meaningful for box in bounds)


def _image_coverage(boxes: list[Box]) -> float:
    borders = sorted({x for box in boxes for x in (box[0], box[2])})
    area = 0.0
    for left, right in zip(borders, borders[1:]):
        segments = sorted((top, bottom) for x0, top, x1, bottom in boxes if x0 <= left and x1 >= right)
        if not segments:
            continue
        top, bottom = segments[0]
        length = 0.0
        for next_top, next_bottom in segments[1:]:
            if next_top > bottom:
                length += bottom - top
                top = next_top
            bottom = max(bottom, next_bottom)
        area += (right - left) * (length + bottom - top)
    return area


def _register_continuations(
    items: list[Fragment], prior: RegisterTail | None, identify: Callable[[str], str | None],
) -> tuple[list[Fragment], RegisterTail | None]:
    result = []
    tail = None
    table_number = 0
    for table, batch in groupby(items, key=lambda item: item.table):
        group = list(batch)
        if table is None:
            result.extend(group)
            continue
        table_number += 1
        first = sorted((cell for cell in group if cell.row == group[0].row), key=lambda cell: cell.column)
        columns = tuple((cell.bbox[0], cell.bbox[2]) for cell in first if cell.bbox is not None)
        labels = [identify(cell.text) for cell in first]
        if labels.count("source_client_id") == labels.count("client_name") == 1:
            tail = RegisterTail(table, group[-1].row, columns,
                                labels.index("source_client_id"), labels.index("client_name"))
        elif table_number == 1 and prior and _continues_register(first, columns, prior, labels):
            group = [replace(cell, table=prior.table, row=cell.row + prior.last_row,
                             scope=f"{prior.table}/строка:{cell.row + prior.last_row}") for cell in group]
            tail = replace(prior, last_row=group[-1].row)
        else:
            tail = None
        result.extend(group)
    return result, tail


def _continues_register(first, columns, prior, labels) -> bool:
    if any(labels) or len(columns) != len(prior.columns):
        return False
    if [cell.column for cell in first] != list(range(1, len(columns) + 1)):
        return False
    if any(abs(actual - expected) > 3 for pair, previous in zip(columns, prior.columns, strict=True)
           for actual, expected in zip(pair, previous, strict=True)):
        return False
    identifier, name = first[prior.id_column].text, first[prior.name_column].text
    return identifier.casefold() in client_ids(identifier) and any(char.isalpha() for char in name)


def _page_fragments(page: Page) -> list[Fragment]:
    from app.services.import_preview_service import _ALIASES, _normalize_header

    ruled = []
    layout = []
    for table in sorted(page.find_tables(), key=lambda item: (item.bbox[1], item.bbox[0])):
        values = table.extract()
        nonempty = sum(sum(bool((cell or "").strip()) for cell in row) >= 2 for row in values)
        if nonempty < 2 and not (len(values) == 1 and len(values[0]) >= 3
                                and any(client_ids(cell or "") for cell in values[0])):
            continue
        ruled.append(table.bbox)
        rows = [[Line(" ".join(text.split()), box, 0) if box and text and text.strip() else None
                 for text, box in zip(values_row, geometry.cells, strict=True)]
                for values_row, geometry in zip(values, table.rows, strict=True)]
        layout.append((table.bbox[1], rows))
    prose_page = page.filter(lambda obj: obj["object_type"] == "char" and not any(
        _within(obj, box) for box in ruled
    ))
    words = [Line(word["text"], _box(word), median(char["size"] for char in word["chars"]))
             for word in prose_page.extract_words(return_chars=True) if word["chars"]]
    aliases = {_normalize_header(alias): field for field, names in _ALIASES.items() for alias in names}
    unruled, prose = borderless_tables(physical_lines(words), lambda value: aliases.get(_normalize_header(value)),
                                      lambda value: value.casefold() in client_ids(value))
    layout.extend((min(col.box[1] for col in table[0] if col), table) for table in unruled)
    fragments = []
    offset = 0
    paragraph_number = 0
    normal = median(word.size for word in words) if words else 10
    for index, (top, table) in enumerate(sorted(layout, key=lambda item: item[0]), start=1):
        end = offset
        while end < len(prose) and prose[end][0].box[1] < top:
            end += 1
        paragraphs = _prose_fragments(page, prose[offset:end], normal, paragraph_number)
        fragments.extend(paragraphs)
        fragments.extend(_table_fragments(page, index, table))
        paragraph_number += len(paragraphs)
        offset = end
    fragments.extend(_prose_fragments(page, prose[offset:], normal, paragraph_number))
    return fragments


def _table_fragments(page: Page, number: int, table: list[list[Line | None]]) -> list[Fragment]:
    name = f"страница:{page.page_number}/таблица:{number}"
    return [Fragment(f"{name}/строка:{r}/ячейка:{c}", cell.text, f"{name}/строка:{r}", name, r, c,
                     page=page.page_number, bbox=_rounded(cell.box))
            for r, row in enumerate(table, start=1)
            for c, cell in enumerate(row, start=1) if cell is not None]


def _prose_fragments(page: Page, physical: list[list[Line]], normal: float, offset: int) -> list[Fragment]:
    prefix = f"страница:{page.page_number}"
    fragments = []
    for zone in reading_zones(physical, page.bbox):
        for block in _paragraphs([merge_words(row) for row in zone], normal):
            locator = f"{prefix}/абзац:{offset + len(fragments) + 1}"
            paragraph = merge_words(block)
            heading = len(block) == 1 and block[0].size >= normal * 1.25
            fragments.append(Fragment(locator, paragraph.text, locator, heading=heading, page=page.page_number,
                                      bbox=_rounded(paragraph.box)))
    return fragments


def _paragraphs(lines: list[Line], typical: float):
    block = []
    for line in lines:
        if block:
            previous = block[-1]
            if (line.box[1] - previous.box[3] > typical * 0.72
                    or abs(line.size - previous.size) >= typical * 0.2
                    or abs(line.box[0] - previous.box[0]) > typical * 1.5):
                yield block
                block = []
        block.append(line)
    if block:
        yield block


def _rounded(box: Box) -> Box:
    x0, y0, x1, y1 = box
    return (round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2))
