"""Verify LLM candidates before passing canonical rows to import preview."""

import string
import time
from collections import defaultdict
from dataclasses import dataclass, replace
from hashlib import sha256

from app.services import document_llm_provider
from app.services.document_context import find_entity_references, find_sheet_policy, source_excerpt
from app.services.document_fragments import Fragment, client_ids, read_fragments
from app.services.document_llm_provider import request_document_fields
from app.services.document_payloads import document_payloads
from app.services.document_registry import register_dates, register_entries
from app.services.import_parser import ParsedUpload, UploadParseError, normalize_document_date
from app.services.import_preview_service import _ALIASES, _REQUIRED, _STATE_ALIASES, _issue, _normalize_header
from app.settings import settings

_FIELDS = frozenset(_ALIASES)
_LENGTHS = {"source_client_id": 80, "client_name": 240, "region": 120, "segment": 120,
            "city": 120, "activity_type": 200, "note": 4_000}
_PRODUCT = {"dms": {"дмс", "dms"}, "ns": {"нс", "ns"}}
_CANONICAL_STATES = set(_STATE_ALIASES.values())
_LEGAL_STATES = {
    **_STATE_ALIASES, "действует": "present", "отсутствует": "absent",
    "не действует": "absent", "подключены": "present", "не подключены": "absent",
}
_PUNCTUATION = string.punctuation + "«»„“—–−"
_BREAKS = (". ", "! ", "? ", "; ", "\n")
_SNAPSHOT_DATE_LABELS = frozenset(map(_normalize_header, (*_ALIASES["snapshot_date"], "дата отчётного среза", "as of date")))
_SNAPSHOT_DATE_PREFIXES = _SNAPSHOT_DATE_LABELS | {
    "срез на", "срез по состоянию на", "snapshot as of",
}


@dataclass(frozen=True)
class Candidate:
    field: str
    value: str | None
    locator: str
    quote: str
    label_locator: str | None = None
    normalized: str | None = None
    related_locators: tuple[str, ...] = ()


@dataclass(frozen=True)
class DocumentRows:
    parsed: ParsedUpload
    field_sources: list[dict[str, dict]]
    date_sources: list[dict[str, str]]
    provenance: dict[str, str | int]


def extract_document_rows(suffix: str, content: bytes) -> DocumentRows:
    digest = sha256(content).hexdigest()
    if not settings.document_llm_enabled:
        raise UploadParseError("DOCUMENT_LLM_DISABLED", "Извлечение моделью выключено на этом стенде")
    approved = set(settings.document_llm_approved_sha256.casefold().replace(",", " ").split())
    if digest not in approved:
        raise UploadParseError("DOCUMENT_NOT_APPROVED", "Файл отсутствует в утверждённом синтетическом демонаборе")
    fragments, formulas = read_fragments(
        suffix, content, max_rows=settings.max_upload_rows, max_chars=settings.document_llm_max_input_chars,
    )
    issues = []
    if formulas:
        issues.append(_issue("FORMULA_NOT_EVALUATED", "warning", None, "", "Формулы пропущены при извлечении"))
    if not fragments:
        issues.append(_issue("DOCUMENT_NO_ROWS", "error", None, "", "В документе нет текста или данных для импорта"))
        parsed = ParsedUpload([], [], [], None, digest, issues)
        return DocumentRows(parsed, [], [], {})

    requests = document_payloads(fragments, tuple(_ALIASES), settings.document_llm_max_requests)
    responses = []
    runs = []
    deadline_token = document_llm_provider.llm_deadline.set(
        time.monotonic() + settings.document_llm_total_timeout_seconds
    )
    try:
        for payload, allowed in requests:
            if document_llm_provider.deadline_exceeded():
                raise UploadParseError("DOCUMENT_LLM_UNAVAILABLE", "Модель извлечения недоступна. Повторите загрузку позже")
            result, provenance = request_document_fields(payload)
            responses.append((result, allowed))
            runs.append(provenance)
    finally:
        document_llm_provider.llm_deadline.reset(deadline_token)
    rows, sources, date_sources = _verify_response(responses, fragments, issues)
    provenance = {**runs[0], "requests": len(runs)}
    for name in ("prompt_tokens_reported", "prompt_tokens_estimate", "fragment_tokens_estimate"):
        counts = [run[name] for run in runs if name in run]
        if counts:
            provenance[name] = max(counts)
    columns = [field for field in _ALIASES if field in {"dms_state", "ns_state"} or any(field in row for row in rows)]
    parsed = ParsedUpload(columns, rows, list(range(1, len(rows) + 1)), None, digest, issues)
    return DocumentRows(parsed, sources, date_sources, provenance)


def _invalid_response() -> UploadParseError:
    return UploadParseError("DOCUMENT_LLM_INVALID_RESPONSE", "Модель вернула ответ, не соответствующий формату извлечения")


def _candidates(data, fields: frozenset[str]) -> list[Candidate]:
    if not isinstance(data, list):
        raise _invalid_response()
    result = []
    required = {"field", "value", "locator", "quote"}
    for item in data:
        if not isinstance(item, dict) or not required <= item.keys() <= required | {"label_locator", "normalized"}:
            raise _invalid_response()
        if (
            not all(isinstance(item[key], str) for key in ("field", "locator", "quote"))
            or item["field"] not in fields
            or (item.get("label_locator") is not None and not isinstance(item["label_locator"], str))
        ):
            raise _invalid_response()
        value = item["value"]
        if item["field"] == "employee_count" and type(value) is int:
            value = str(value)
        if value is not None and not isinstance(value, str):
            raise _invalid_response()
        if item.get("normalized") is not None and (
            not isinstance(item["normalized"], str) or item["normalized"] not in _CANONICAL_STATES
            or item["field"] not in {"dms_state", "ns_state"}
        ):
            raise _invalid_response()
        result.append(Candidate(**{**item, "value": value}))
    return result


def _proposals(result, key, fields, locators, allowed):
    proposed = result.get(key, [])
    if not isinstance(proposed, list):
        raise _invalid_response()
    accepted = []
    for entry in proposed:
        if not isinstance(entry, dict) or entry.keys() != fields or not all(isinstance(value, str) for value in entry.values()):
            raise _invalid_response()
        if all(entry[locator] in allowed for locator in locators):
            accepted.append(entry)
    return accepted


def _from_request(candidates, allowed, by_locator):
    accepted = []
    for candidate in candidates:
        if candidate.locator in allowed and (not candidate.label_locator or candidate.label_locator in allowed):
            accepted.append(candidate)
        elif candidate.value is None and not candidate.label_locator:
            references = tuple(dict.fromkeys(part.strip() for part in candidate.locator.split(",")))
            if len(references) < 2 or not set(references) <= allowed:
                continue
            sentences = [part.strip(" .") for part in candidate.quote.split(". ") if part.strip(" .")]
            if all(any(sentence in by_locator[reference].text for sentence in sentences) for reference in references):
                accepted.append(replace(candidate, locator=references[0], related_locators=references))
    return accepted


def _snapshot_candidates(data):
    if not isinstance(data, list):
        raise _invalid_response()
    grounded = []
    for item in data:
        if isinstance(item, str):
            continue  # Some responses repeat a grounded date from rows without a source.
        if isinstance(item, dict):
            if "date" in item and "value" not in item:
                item = {**item}
                item["value"] = item.pop("date")
            item = {"field": "snapshot_date", **item}
        grounded.append(item)
    return _candidates(grounded, frozenset({"snapshot_date"}))


def _combine_responses(responses, by_locator):
    rows = []
    dates = []
    links = []
    roles = []
    owners = defaultdict(set)
    for index, (result, allowed) in enumerate(responses):
        allowed_keys = {"rows", "snapshot_dates", "links", "sheet_roles"}
        if (not isinstance(result, dict) or not {"rows", "snapshot_dates"} <= result.keys() <= allowed_keys
                or not isinstance(result["rows"], list)):
            raise _invalid_response()
        found_links = _proposals(result, "links", {"id", "definition", "reference", "header", "alias"},
                                 ("definition", "reference"), allowed)
        for link in found_links:
            reference = by_locator[link["reference"]]
            if link["header"] not in allowed:
                headers = [by_locator[locator] for locator in allowed if by_locator[locator].table == reference.table
                           and by_locator[locator].column == reference.column and by_locator[locator].row < reference.row
                           and by_locator[locator].text == link["header"]]
                if len(headers) != 1:
                    continue
                link = {**link, "header": headers[0].locator}
            links.append(link)
        roles.extend(_proposals(result, "sheet_roles", {"sheet", "role", "locator", "quote"}, ("locator",), allowed))
        dates.extend(_from_request(_snapshot_candidates(result["snapshot_dates"]), allowed, by_locator))
        for item in result["rows"]:
            if not isinstance(item, dict) or item.keys() != {"fields"}:
                raise _invalid_response()
            facts = _from_request(_candidates(item["fields"], _FIELDS), allowed, by_locator)
            ids = {value.casefold() for candidate in facts if candidate.field == "source_client_id"
                   and (value := _verified_value(candidate, by_locator))}
            owner = next(iter(ids)) if len(ids) == 1 else None
            owners[owner].add(index)
            rows.append((owner, index, facts))

    merged = []
    by_owner = {}
    seen = set()
    duplicate = set()
    for owner, index, _ in rows:
        key = (owner, index)
        if key in seen:
            duplicate.add(owner)
        seen.add(key)
    for owner, _, facts in rows:
        if owner and owner not in duplicate and len(owners[owner]) > 1:
            if owner not in by_owner:
                by_owner[owner] = []
                merged.append(by_owner[owner])
            by_owner[owner].extend(facts)
        else:
            merged.append(facts)
    if len(merged) > settings.max_upload_rows:
        raise _invalid_response()
    return [list(dict.fromkeys(facts)) for facts in merged], list(dict.fromkeys(dates)), links, roles


def _verify_response(responses, fragments: list[Fragment], issues: list) -> tuple[list, list, list]:
    proposed_rows, date_candidates, links, roles = _combine_responses(
        responses, {fragment.locator: fragment for fragment in fragments},
    )
    policy = find_sheet_policy({fragment.locator: fragment for fragment in fragments}, roles)
    excluded_locators = {fragment.locator for fragment in fragments if fragment.table in policy.excluded}
    for sheet, evidence in policy.excluded.items():
        issue = _issue("DOCUMENT_SOURCE_EXCLUDED", "warning", None, sheet.removeprefix("лист:"),
                       "Указание в документе исключает лист из среза")
        issue["sources"] = [{"value": sheet.removeprefix("лист:"), **source} for source in evidence]
        issues.append(issue)
    fragments = [fragment for fragment in fragments if fragment.locator not in excluded_locators]
    by_locator = {fragment.locator: fragment for fragment in fragments}
    ids_by_scope = defaultdict(set)
    for fragment in fragments:
        ids_by_scope[fragment.scope].update(client_ids(fragment.text))
    scopes_by_id = defaultdict(set)
    for scope, ids in ids_by_scope.items():
        if len(ids) == 1:
            scopes_by_id[next(iter(ids))].add(scope)
    references = find_entity_references(by_locator, ids_by_scope, links)
    for scope, reference in references.items():
        scopes_by_id[reference.client_id].add(scope)

    alias_labels = {
        _normalize_header(alias)
        for aliases in _ALIASES.values() for alias in aliases
    } | {_normalize_header(label) for label in _SNAPSHOT_DATE_LABELS}
    fragments_by_table: dict[str, list[Fragment]] = defaultdict(list)
    for fragment in fragments:
        if fragment.table:
            fragments_by_table[fragment.table].append(fragment)

    date_candidates = [candidate for candidate in date_candidates if candidate.locator not in excluded_locators]
    date_candidates.extend(Candidate("snapshot_date", cell.text, cell.locator, cell.text, label.locator)
                           for cell, label in register_dates(fragments, _SNAPSHOT_DATE_LABELS))
    rows, sources = [], []
    for suggested in proposed_rows:
        applicable = [candidate for candidate in suggested if candidate.locator not in excluded_locators]
        if suggested and not applicable:
            continue
        number = len(rows) + 1
        candidates = []
        for candidate in applicable:
            if candidate.field == "snapshot_date":
                date_candidates.append(candidate)
            else:
                candidates.append(candidate)
        declared_inns = defaultdict(set)
        for candidate in candidates:
            if candidate.field == "inn" and (inn := _verified_value(candidate, by_locator)):
                declared_inns[by_locator[candidate.locator].scope].add(inn.casefold())
        anchors = {}
        for candidate in candidates:
            if candidate.field != "source_client_id":
                continue
            value = _verified_value(candidate, by_locator)
            if value:
                scope = by_locator[candidate.locator].scope
                if ids_by_scope[scope] - declared_inns[scope] == {value.casefold()}:
                    anchors[value] = scopes_by_id[value.casefold()] | {scope}
        if len(anchors) != 1:
            issues.append(_issue("DOCUMENT_CLIENT_UNVERIFIED", "error", number, "source_client_id",
                                 "В строке извлечения нет однозначной ссылки на ID клиента"))
        scopes = next(iter(anchors.values())) if len(anchors) == 1 else set()
        if len(anchors) == 1:
            id_labels = {_normalize_header(alias) for alias in _ALIASES["source_client_id"]} | {
                _normalize_header(label) for label in ("id", "идентификатор", "идентификатор клиента", "клиент")
            }
            for table_fragments in fragments_by_table.values():
                if len({fragment.column for fragment in table_fragments}) > 2:
                    continue
                if any(fragment.scope in references for fragment in table_fragments):
                    continue
                rows_by_row: dict[int, dict[int, str]] = defaultdict(dict)
                for fragment in table_fragments:
                    rows_by_row[fragment.row][fragment.column] = fragment.text
                identity_ids: set[str] = set()
                for cells in rows_by_row.values():
                    columns = sorted(cells)
                    if len(columns) == 2 and _normalize_header(cells[columns[0]]) in id_labels:
                        identity_ids.update(client_ids(cells[columns[1]]))
                if len(identity_ids) > 1:
                    continue
                authorized_row = any(fragment.scope in scopes for fragment in table_fragments)
                labeled_card = any(
                    fragment.column == 1 and _normalize_header(fragment.text) in alias_labels
                    for fragment in table_fragments
                )
                if authorized_row or labeled_card:
                    scopes = scopes | {fragment.scope for fragment in table_fragments}
        values, evidence, _ = _resolve(candidates, by_locator, issues, number, scopes, references, policy.selected)
        _check_disconnection(values, evidence, issues, number)
        rows.append(values)
        sources.append(evidence)
    if not rows:
        issues.append(_issue("DOCUMENT_NO_ROWS", "error", None, "", "В документе не найдено строк клиентов"))

    if len(rows) == 1:
        field_by_label = {
            _normalize_header(alias): field
            for field, aliases in _ALIASES.items() for alias in aliases
        }
        expected_fields: dict[str, str] = {}
        for table_fragments in fragments_by_table.values():
            if len({fragment.column for fragment in table_fragments}) > 2:
                continue
            if any(fragment.scope in references for fragment in table_fragments):
                continue
            for fragment in table_fragments:
                if fragment.column != 1:
                    continue
                field = field_by_label.get(_normalize_header(fragment.text))
                if not field or field in {"source_client_id", "client_name", "snapshot_date"}:
                    continue
                same_row_values = [
                    other for other in table_fragments
                    if other.row == fragment.row and other.column > fragment.column and other.text.strip()
                ]
                if same_row_values:
                    expected_fields.setdefault(field, fragment.text)
        for field, label in expected_fields.items():
            if field not in rows[0]:
                issues.append(_issue(
                    "DOCUMENT_FIELD_NOT_EXTRACTED", "warning", 1, field,
                    f"Поле «{label}» найдено в документе, но не извлечено моделью",
                ))

    _check_register_coverage(fragments, references, rows, issues)
    values, _, variants = _resolve(date_candidates, by_locator, issues, None, None, selected=policy.selected)
    snapshot_date = values.get("snapshot_date")
    if snapshot_date:
        for row in rows:
            row["snapshot_date"] = snapshot_date
    return rows, sources, list(variants.get("snapshot_date", {}).values())


def _check_register_coverage(fragments, references, rows, issues):
    extracted = {row["source_client_id"].casefold() for row in rows if row.get("source_client_id")}
    checked = set()
    id_headers = {_normalize_header(alias) for alias in _ALIASES["source_client_id"]}
    name_headers = {_normalize_header(alias) for alias in _ALIASES["client_name"]}
    for entry in register_entries(fragments, id_headers, name_headers):
        if entry.client_id is None:
            issue = _issue("DOCUMENT_REGISTER_ID_MISSING", "error", None, "source_client_id",
                           "В исходном реестре есть организация без подтверждённого ID")
        elif entry.client_id in extracted or entry.client_id in checked:
            continue
        else:
            checked.add(entry.client_id)
            issue = _issue("DOCUMENT_REGISTER_ROW_MISSING", "error", None, "source_client_id",
                           "Модель пропустила клиента, явно присутствующего в реестре")
        issue["sources"] = [{"value": entry.identity.text, **source_excerpt(entry.identity)}]
        issues.append(issue)
    for reference in references.values():
        if reference.client_id in extracted or reference.client_id in checked:
            continue
        checked.add(reference.client_id)
        issue = _issue("DOCUMENT_REGISTER_ROW_MISSING", "error", None, "source_client_id",
                       "Модель пропустила клиента, указанного в приложении через обозначение")
        issue["sources"] = [{"value": reference.client_id, **source} for source in reference.sources()]
        issues.append(issue)


def _check_disconnection(values, evidence, issues, number):
    for product in _PRODUCT:
        state_field, date_field = f"{product}_state", f"{product}_disconnected_at"
        state = values.get(state_field)
        if date_field not in values or state in {"absent", "disconnected"}:
            continue
        issue = _issue("DOCUMENT_FIELD_CONFLICT", "warning", number, date_field,
                       "Дата отключения требует подтверждения состояния продукта")
        fields = (state_field, date_field) if state == "present" else (date_field,)
        issue["sources"] = [{"value": values.pop(field), **evidence.pop(field)} for field in fields]
        issues.append(issue)


def _resolve(candidates, by_locator, issues, number, scopes, references=None, selected=None):
    verified = defaultdict(dict)
    unresolved = set()
    disagreements = defaultdict(set)
    for candidate in candidates:
        fragment = by_locator.get(candidate.locator)
        value = _verified_value(candidate, by_locator) if fragment and (scopes is None or fragment.scope in scopes) else None
        if value is None:
            unresolved.add(candidate.field)
            if candidate.related_locators and all(
                (related := by_locator.get(locator)) is not None and (scopes is None or related.scope in scopes)
                for locator in candidate.related_locators
            ):
                disagreements[candidate.field].update(candidate.related_locators)
        else:
            evidence = source_excerpt(fragment, candidate.quote)
            label = _header(candidate, fragment, by_locator)
            if label:
                evidence.update(label_locator=label.locator, label_text=label.text)
            if references and (reference := references.get(fragment.scope)):
                evidence["related_sources"] = reference.sources()
            if selected and fragment.table in selected:
                evidence.setdefault("related_sources", []).extend(selected[fragment.table])
            verified[candidate.field].setdefault(value, evidence)

    values, evidence = {}, {}
    for field in sorted(verified.keys() | unresolved):
        variants = verified[field]
        if len(variants) == 1 and (
            field not in unresolved or (field == "snapshot_date" and not disagreements[field])
        ):
            values[field], evidence[field] = next(iter(variants.items()))
        else:
            conflict = len(variants) > 1 or bool(disagreements[field])
            severity = "error" if field in _REQUIRED or (field == "snapshot_date" and conflict) else "warning"
            code = "DOCUMENT_FIELD_UNVERIFIED"
            if conflict:
                code = "MULTIPLE_SNAPSHOT_DATES" if field == "snapshot_date" else "DOCUMENT_FIELD_CONFLICT"
            issue = _issue(code, severity, number, field,
                           "В документе есть противоречащие значения" if conflict else "Значение требует уточнения по источнику")
            if conflict:
                issue["sources"] = [{"value": value, **source} for value, source in variants.items()]
                issue["sources"].extend({"value": field, **source_excerpt(by_locator[locator])}
                                        for locator in sorted(disagreements[field]))
            issues.append(issue)
    return values, evidence, verified


def _header(candidate: Candidate, fragment: Fragment, by_locator: dict[str, Fragment]) -> Fragment | None:
    if not fragment.table:
        return None
    if candidate.label_locator is None:
        matching = (_SNAPSHOT_DATE_LABELS if candidate.field == "snapshot_date"
                    else {_normalize_header(alias) for alias in _ALIASES[candidate.field]})
        candidates = [label for label in by_locator.values() if label.table == fragment.table
                      and label.column == fragment.column and label.row < fragment.row
                      and _normalize_header(label.text) in matching]
        return max(candidates, key=lambda source: source.row, default=None)
    label = by_locator.get(candidate.label_locator)
    if not label or label.table != fragment.table:
        return None
    if not (
        (label.column == fragment.column and 0 < fragment.row - label.row)
        or (label.row == fragment.row and label.column < fragment.column)
    ):
        return None
    if not any(char.isalpha() for char in label.text) or client_ids(label.text):
        return None
    return label


def _verified_value(candidate: Candidate, by_locator: dict[str, Fragment]) -> str | None:
    fragment = by_locator.get(candidate.locator)
    if (not fragment or not candidate.value or not candidate.quote.strip() or len(candidate.quote) > 4_000
            or candidate.quote not in fragment.text):
        return None
    value = candidate.value.strip()
    field = candidate.field
    canonical_state = field in {"dms_state", "ns_state"} and value in _CANONICAL_STATES
    if not value or len(value) > _LENGTHS.get(field, 200) or not (canonical_state or _has_exact_value(candidate.quote, value)):
        return None
    label_source = _header(candidate, fragment, by_locator)
    if fragment.table and candidate.label_locator is not None and label_source is None:
        return None
    label = label_source.text if label_source else ""
    if not label and fragment.text.count(candidate.quote) != 1:
        return None
    statement = _surrounding_statement(fragment.text, candidate.quote)
    context = label or statement
    if label:
        normalized_label = _normalize_header(label)
        known = {key for key, aliases in _ALIASES.items() if normalized_label in map(_normalize_header, aliases)}
        if known and field not in known:
            return None
    if field == "source_client_id":
        return value if value.startswith("DEMO-") and value.casefold() in client_ids(statement) else None
    if field == "inn":
        return value if _tokens(context) & {"инн", "inn"} else None
    if field == "employee_count":
        digits = value.split()
        if not digits or not all(part.isascii() and part.isdecimal() for part in digits):
            return None
        if len(digits) > 1 and (len(digits[0]) > 3 or any(len(part) != 3 for part in digits[1:])):
            return None
        number = int("".join(digits))
        return str(number) if number <= 2_147_483_647 and _has_whole_number(statement, value) else None
    if field == "snapshot_date":
        return normalize_document_date(value) if _is_snapshot_date(label, statement, value) else None
    if field.startswith(("dms_", "ns_")):
        product, suffix = field.split("_", 1)
        other = "ns" if product == "dms" else "dms"
        keywords = _tokens(context)
        if not _PRODUCT[product] & keywords or _PRODUCT[other] & keywords:
            return None
        if suffix == "state":
            return _direct_product_state(candidate, value, statement, label, product)
        return normalize_document_date(value)
    return value


def _is_snapshot_date(label: str, statement: str, value: str) -> bool:
    if label:
        return _normalize_header(label.strip(_PUNCTUATION + " ")) in _SNAPSHOT_DATE_LABELS
    prefix, _, suffix = statement.partition(value)
    normalized = _normalize_header(prefix.strip(_PUNCTUATION + " "))
    return normalized in _SNAPSHOT_DATE_PREFIXES and value not in suffix


def _tokens(text: str) -> set[str]:
    return {word.strip(_PUNCTUATION) for word in text.casefold().replace("_", " ").split()}


def _has_exact_value(quote: str, value: str) -> bool:
    position = quote.find(value)
    while position != -1:
        end = position + len(value)
        if (position == 0 or not quote[position - 1].isalnum()) and (end == len(quote) or not quote[end].isalnum()):
            return True
        position = quote.find(value, position + 1)
    return False


def _has_whole_number(statement: str, value: str) -> bool:
    position = statement.find(value)
    while position != -1:
        end = position + len(value)
        before, after = statement[:position], statement[end:]
        previous = before.rstrip().split()
        following = after.lstrip().split()
        adjacent_groups = (
            (before.endswith((" ", "\u00a0", "\u202f")) and len(value.split()[0]) == 3
             and previous and previous[-1].isdecimal())
            or (after.startswith((" ", "\u00a0", "\u202f")) and following
                and len(following[0]) == 3 and following[0].isdecimal())
        )
        fractional = (len(before) >= 2 and before[-1] in ".," and before[-2].isdecimal()
                      or len(after) >= 2 and after[0] in ".," and after[1].isdecimal())
        if (not adjacent_groups and not fractional and not before.endswith(("-", "−", "+"))
                and (not before or not before[-1].isalnum()) and (not after or not after[0].isalnum())):
            return True
        position = statement.find(value, position + 1)
    return False


def _surrounding_statement(text: str, quote: str) -> str:
    start = text.index(quote)
    end = start + len(quote)
    left = max((position + len(separator) for separator in _BREAKS
                if (position := text.rfind(separator, 0, start)) >= 0), default=0)
    right = min((position for separator in _BREAKS
                 if (position := text.find(separator, max(start, end - 1))) >= 0), default=len(text))
    return text[left:max(end, right)].strip()


def _direct_product_state(candidate, value, statement, label, product):
    raw = _normalize_header(value.strip(_PUNCTUATION))
    canonical = raw if raw in _CANONICAL_STATES else _LEGAL_STATES.get(raw)
    if canonical is None or (candidate.normalized is not None and canonical != candidate.normalized):
        return None
    checked = _normalize_header(statement).strip(".!; ")
    if label:
        if _LEGAL_STATES.get(checked) == canonical:
            return canonical
        first = checked.split(maxsplit=1)[0].strip(_PUNCTUATION) if checked else ""
        if canonical in {"absent", "disconnected"} and _LEGAL_STATES.get(first) == canonical:
            return canonical
        return None
    parts = checked.split(maxsplit=1)
    if len(parts) != 2 or parts[0].strip(_PUNCTUATION) not in _PRODUCT[product]:
        return None
    predicate = parts[1]
    direct, _, since = predicate.partition(" с ")
    if _LEGAL_STATES.get(direct) == canonical and (not since or normalize_document_date(since)):
        return canonical
    return None
