"""Split source material into bounded, independently attributable model requests."""

import json
import string
from collections import defaultdict
from itertools import groupby

from app.services.document_fragments import Fragment, client_ids
from app.services.document_llm_provider import fragment_tokens
from app.services.import_parser import UploadParseError
from app.settings import settings

_PUNCTUATION = string.punctuation.replace("-", "") + "«»"


def document_payloads(
    fragments: list[Fragment], fields: tuple[str, ...], max_requests: int,
) -> list[tuple[str, frozenset[str]]]:
    order = {fragment.locator: index for index, fragment in enumerate(fragments)}
    by_scope: dict[str, Fragment] = {}
    headers: dict[str, list[Fragment]] = {}
    sections: list[tuple[list[Fragment], list[Fragment]]] = []
    for _, group in groupby(fragments, key=lambda source: (source.table, source.row) if source.table else source.locator):
        atom = list(group)
        first = atom[0]
        for fragment in atom:
            if client_ids(fragment.text):
                by_scope.setdefault(fragment.scope, fragment)
        context = headers.get(first.table, []) if first.table else []
        if first.table and first.table not in headers and len(atom) >= 2 and not any(client_ids(item.text) for item in atom):
            headers[first.table] = atom
        sections.append((atom, context))

    def pack(items):
        ordered = sorted(items.values(), key=lambda fragment: order[fragment.locator])
        blocks = [{"locator": part.locator, "text": part.text, "scope": part.scope} for part in ordered]
        return json.dumps({"fields": fields, "fragments": blocks}, ensure_ascii=False, separators=(",", ":"))

    limit = settings.document_llm_max_fragment_tokens
    all_fragments = {fragment.locator: fragment for fragment in fragments}
    whole = pack(all_fragments)
    if max_requests > 0 and fragment_tokens(whole) <= limit:
        return [(whole, frozenset(all_fragments))]

    heading_aliases = defaultdict(list)
    for fragment in fragments:
        if fragment.heading and fragment.scope in by_scope:
            alias = fragment.text.split()[-1].strip(_PUNCTUATION)
            heading_aliases[alias].extend((fragment, by_scope[fragment.scope]))

    payloads = []
    current: dict[str, Fragment] = {}
    current_payload = ""
    for atom, headers_to_repeat in sections:
        scope = atom[0].scope
        owner = by_scope.get(scope)
        context = [*headers_to_repeat]
        if owner:
            context.append(owner)
        if atom[0].table:
            for fragment in atom:
                context.extend(heading_aliases.get(fragment.text.strip(_PUNCTUATION + " "), ()))
        additions = {fragment.locator: fragment for fragment in (*context, *atom)}
        trial = current | additions
        payload = pack(trial)
        if fragment_tokens(payload) > limit:
            if not current:
                raise _input_limit()
            payloads.append((current_payload, frozenset(current)))
            if len(payloads) >= max_requests:
                raise _input_limit()
            trial = additions
            payload = pack(trial)
            if fragment_tokens(payload) > limit:
                raise _input_limit()
        current, current_payload = trial, payload
    if current:
        payloads.append((current_payload, frozenset(current)))
    if len(payloads) > max_requests:
        raise _input_limit()
    return payloads


def _input_limit() -> UploadParseError:
    return UploadParseError("DOCUMENT_INPUT_LIMIT", "Документ не укладывается в лимит входных токенов или число запросов")
