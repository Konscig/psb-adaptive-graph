"""Find clients independently of the model in explicitly labeled registers."""

from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass

from app.services.document_fragments import Fragment, client_ids
from app.services.import_parser import normalize_document_date

_ID_HEADER = {"id", "идентификатор", "идентификатор клиента"}
_NAME_HEADER = {"организация", "получатель услуг", "наименование организации"}
_ORG_FORMS = {"ооо", "ао", "пао", "ип", "ано", "фгуп", "нко"}


@dataclass(frozen=True)
class Entry:
    client_id: str | None
    identity: Fragment


def _tables_by_row(fragments: list[Fragment]):
    tables = defaultdict(lambda: defaultdict(dict))
    for fragment in fragments:
        if fragment.table:
            tables[fragment.table][fragment.row][fragment.column] = fragment
    return tables.values()


def register_entries(fragments: list[Fragment], id_headers: set[str], name_headers: set[str]) -> list[Entry]:
    entries = []
    for table in _tables_by_row(fragments):
        header = None
        previous = None
        for number, cells in sorted(table.items()):
            if previous is not None and number > previous + 1:
                header = None
            previous = number
            labels = {idx: " ".join(cell.text.casefold().replace("_", " ").split()) for idx, cell in cells.items()}
            identity_cols = [idx for idx, label in labels.items() if label in id_headers or label in _ID_HEADER]
            name_cols = [idx for idx, label in labels.items() if label in name_headers or label in _NAME_HEADER]
            if len(identity_cols) == len(name_cols) == 1 and identity_cols != name_cols:
                header = (identity_cols[0], name_cols[0])
                continue
            if identity_cols or name_cols:
                header = None
                continue
            if header is None:
                continue
            identity, name = (cells.get(index) for index in header)
            id_text = identity.text.strip().casefold() if identity else ""
            if identity and id_text in client_ids(id_text):
                entries.append(Entry(id_text, identity))
            elif name and name.text.casefold().split()[0] in _ORG_FORMS:
                entries.append(Entry(None, name))
    return entries


def register_dates(fragments: list[Fragment], aliases: set[str]) -> Iterator[tuple[Fragment, Fragment]]:
    for table in _tables_by_row(fragments):
        date_columns = {}
        previous = None
        for row, cells in sorted(table.items()):
            if previous is not None and row > previous + 1:
                date_columns.clear()
            previous = row
            for col, cell in sorted(cells.items()):
                label = " ".join(cell.text.casefold().replace("_", " ").split())
                if label in aliases:
                    adjacent = cells.get(col + 1)
                    if adjacent and normalize_document_date(adjacent.text):
                        yield adjacent, cell
                    else:
                        date_columns[col] = cell
                elif col in date_columns and normalize_document_date(cell.text):
                    yield cell, date_columns[col]
