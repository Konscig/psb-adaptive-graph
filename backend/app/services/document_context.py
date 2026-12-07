"""Verify the document geometry and literal evidence behind proposed links."""

import string
from collections import defaultdict
from dataclasses import dataclass
from hashlib import sha256
from typing import NotRequired, TypedDict

from app.services.document_fragments import Fragment, client_ids

_PUNCTUATION = (string.punctuation.replace("-", "").replace("_", "") + "«»„“—–")


class SourceExcerpt(TypedDict):
    locator: str
    quote: str
    excerpt_sha256: str
    page: NotRequired[int]
    bbox: NotRequired[list[float]]


@dataclass(frozen=True)
class EntityReference:
    client_id: str
    identity: Fragment
    definition: Fragment
    reference: Fragment
    header: Fragment

    def sources(self) -> list[SourceExcerpt]:
        return [source_excerpt(source) for source in dict.fromkeys(
            (self.identity, self.definition, self.reference, self.header),
        )]


@dataclass(frozen=True)
class SheetPolicy:
    excluded: dict[str, list[SourceExcerpt]]
    selected: dict[str, list[SourceExcerpt]]


def source_excerpt(fragment: Fragment, quote: str | None = None) -> SourceExcerpt:
    exact = fragment.text if quote is None else quote
    evidence: SourceExcerpt = {
        "locator": fragment.locator,
        "quote": exact,
        "excerpt_sha256": sha256(exact.encode("utf-8")).hexdigest(),
    }
    if fragment.page is not None and fragment.bbox is not None:
        evidence["page"] = fragment.page
        evidence["bbox"] = list(fragment.bbox)
    return evidence


def _words(text: str) -> set[str]:
    return {word.strip(_PUNCTUATION) for word in text.split()}


def find_entity_references(
    by_locator: dict[str, Fragment], ids_by_scope: dict[str, set[str]], proposals: list[dict[str, str]],
) -> dict[str, EntityReference]:
    definitions = defaultdict(set)
    identities: dict[tuple[str, str], Fragment] = {}
    headings = defaultdict(list)
    for fragment in by_locator.values():
        if fragment.table is not None or len(ids_by_scope[fragment.scope]) != 1:
            continue
        owner = next(iter(ids_by_scope[fragment.scope]))
        local = client_ids(fragment.text)
        if owner in local:
            identities.setdefault((fragment.scope, owner), fragment)
        if fragment.heading or owner in local:
            for label in _words(fragment.text):
                definitions[label].add(owner)
        if fragment.heading:
            headings[fragment.text.split()[-1].strip(_PUNCTUATION)].append(fragment)

    column_refs = defaultdict(list)
    column_headers = {}
    for fragment in by_locator.values():
        if not fragment.table or not (fragment.table.startswith("таблица:") or fragment.page is not None):
            continue
        column = (fragment.table, fragment.column)
        header = column_headers.setdefault(column, fragment)
        alias = fragment.text.strip(_PUNCTUATION + " ")
        if header is not fragment and len(headings[alias]) == 1 and len(definitions[alias]) == 1:
            owner = next(iter(definitions[alias]))
            column_refs[column].append({
                "id": owner, "definition": headings[alias][0].locator,
                "reference": fragment.locator, "header": header.locator, "alias": alias,
            })
    inferred = [entry for entries in column_refs.values() if len({entry["id"] for entry in entries}) > 1
                for entry in entries]

    candidates = defaultdict(list)
    for claim in (*proposals, *inferred):
        definition, reference, header = (by_locator.get(claim[key]) for key in ("definition", "reference", "header"))
        alias = claim["alias"]
        if not (definition and reference and header) or definition.table:
            continue
        if not reference.table or header.table != reference.table or header.column != reference.column or header.row >= reference.row:
            continue
        known = ids_by_scope[definition.scope]
        if ids_by_scope[reference.scope] or len(known) != 1:
            continue
        owner = next(iter(known))
        if claim["id"].casefold() not in {owner, alias.casefold()}:
            continue
        if not alias or len(alias) > 40 or alias not in _words(definition.text) or reference.text.strip(_PUNCTUATION + " ") != alias:
            continue
        identity = identities.get((definition.scope, owner))
        if identity and definitions[alias] == {owner}:
            candidates[reference.scope].append(EntityReference(owner, identity, definition, reference, header))
    return {
        scope: references[0] for scope, references in candidates.items()
        if len({(ref.client_id, ref.reference.locator) for ref in references}) == 1
    }


def find_sheet_policy(by_locator: dict[str, Fragment], proposals: list[dict[str, str]]) -> SheetPolicy:
    tables = {fragment.table for fragment in by_locator.values() if (fragment.table or "").startswith("лист:")}
    included = defaultdict(list)
    excluded = defaultdict(list)
    for claim in proposals:
        table = f"лист:{claim['sheet']}"
        origin = by_locator.get(claim["locator"])
        quote = claim["quote"]
        if table not in tables or not origin or not quote.strip() or quote not in origin.text:
            continue
        if claim["sheet"].casefold() not in quote.casefold():
            continue
        if claim["role"] == "include":
            included[table].append(source_excerpt(origin, quote))
        elif claim["role"] == "exclude" and origin.table != table:
            if _explicit_sheet_exclusion(origin.text, quote, claim["sheet"]):
                excluded[table].append(source_excerpt(origin, quote))

    operative = {sheet: evidence for sheet, evidence in included.items() if sheet not in excluded}
    retired = {sheet: evidence for sheet, evidence in excluded.items() if sheet not in included}
    external = {sheet: [source for source in evidence if by_locator[source["locator"]].table not in retired]
                for sheet, evidence in retired.items()}
    retired = {sheet: evidence for sheet, evidence in external.items() if evidence}
    return SheetPolicy(retired, operative if retired else {})


def _explicit_sheet_exclusion(text: str, quote: str, sheet: str) -> bool:
    if text.count(quote) != 1 or text.casefold().count(sheet.casefold()) != 1:
        return False
    before, _, after = text.partition(quote)
    if (before.rstrip() and not before.rstrip().endswith((".", "!", "?", ";"))) or (
        not quote.rstrip().endswith((".", "!", "?", ";")) and after.lstrip()
        and not after.lstrip().startswith((".", "!", "?", ";"))
    ):
        return False
    subject, _, predicate = " ".join(quote.casefold().split()).partition(sheet.casefold())
    if subject.strip(_PUNCTUATION + " ") not in {"лист", "вкладка", "sheet", "worksheet"}:
        return False
    predicate = predicate.strip(_PUNCTUATION + " ")
    # These direct predicates establish scope. Ambiguous instructions leave all rows in the register.
    if predicate in {"исключён", "исключен", "исключена", "is excluded"}:
        return True
    for verb in ("не входит в ", "не включается в ", "не включён в ", "не включен в ", "исключён из ",
                 "исключен из ", "is excluded from ", "is not included in "):
        if predicate.startswith(verb):
            return predicate.removeprefix(verb) in {
                "срез", "среза", "реестр", "реестра", "итоговый реестр", "итогового реестра",
                "портфель", "портфеля", "the snapshot", "the register", "the portfolio",
            }
    return False
