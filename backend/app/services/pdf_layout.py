"""Geometry helpers for text columns and unruled PDF registers."""

from collections.abc import Callable
from dataclasses import dataclass
from statistics import median

Box = tuple[float, float, float, float]


@dataclass(frozen=True)
class Line:
    text: str
    box: Box
    size: float


def merge_words(words: list[Line]) -> Line:
    return Line(" ".join(word.text for word in words),
                (min(w.box[0] for w in words), min(w.box[1] for w in words),
                 max(w.box[2] for w in words), max(w.box[3] for w in words)),
                median(w.size for w in words))


def physical_lines(words: list[Line]) -> list[list[Line]]:
    lines: list[list[Line]] = []
    for word in sorted(words, key=lambda w: (w.box[1], w.box[0])):
        if not lines or word.box[1] - lines[-1][0].box[1] > 3:
            lines.append([])
        lines[-1].append(word)
    return [sorted(row, key=lambda word: word.box[0]) for row in lines]


def _word_gaps(line: list[Line]) -> list[tuple[float, float]]:
    return [(left.box[2], right.box[0]) for left, right in zip(line, line[1:])]


def _runs(line: list[Line], gap_size: float) -> list[Line]:
    groups = [[line[0]]]
    for left, right in zip(line, line[1:]):
        if right.box[0] - left.box[2] >= gap_size:
            groups.append([])
        groups[-1].append(right)
    return [merge_words(group) for group in groups]


def borderless_tables(
    lines: list[list[Line]], identify_header: Callable[[str], str | None], has_identity: Callable[[str], bool],
) -> tuple[list[list[list[Line | None]]], list[list[Line]]]:
    tables = []
    remaining = []
    start = 0
    while start < len(lines):
        line = lines[start]
        headers = _runs(line, 1.25 * median(word.size for word in line))
        fields = [identify_header(header.text) for header in headers]
        if fields.count("source_client_id") != 1 or fields.count("client_name") != 1:
            remaining.append(line)
            start += 1
            continue
        ids = fields.index("source_client_id")
        names = fields.index("client_name")
        rows: list[list[Line | None]] = [headers]
        next_line = start + 1
        has_record = False
        previous = headers[0]
        while next_line < len(lines):
            row = lines[next_line]
            if row[0].box[1] - previous.box[3] > 3 * headers[0].size:
                break
            bands: list[list[Line]] = [[] for _ in headers]
            for word in row:
                indexes = [i for i, header in enumerate(headers) if word.box[0] >= header.box[0] - 4]
                bands[max(indexes, default=0)].append(word)
            cells = [merge_words(band) if band else None for band in bands]
            identity, name = cells[ids], cells[names]
            identified = identity is not None and has_identity(identity.text)
            if not identified and not (has_record and name and sum(cell is not None for cell in cells) >= 2):
                break
            if identity and not identified:
                break
            rows.append(cells)
            has_record = has_record or identified
            previous = merge_words(row)
            next_line += 1
        if has_record:
            tables.append(rows)
            start = next_line
        else:
            remaining.append(line)
            start += 1
    return tables, remaining


def reading_zones(lines: list[list[Line]], page_box: Box) -> list[list[list[Line]]]:
    """Keep columns together when a common vertical gutter divides successive lines."""
    width = page_box[2] - page_box[0]
    inner_left = page_box[0] + width * 0.3
    inner_right = page_box[0] + width * 0.7
    middle = (page_box[0] + page_box[2]) / 2
    min_gap = max(20.0, width * 0.04)
    gaps_by_line = [[(left, right) for left, right in _word_gaps(line)
                     if right - left >= min_gap and left < inner_right and right > inner_left] for line in lines]
    options = {min(max(middle, left + 1), right - 1) for gaps in gaps_by_line for left, right in gaps}
    if not options:
        return _staggered_zones(lines, middle, min_gap)

    def split_here(i, pivot):
        return any(left < pivot < right for left, right in gaps_by_line[i])

    pivot = max(options, key=lambda pos: (sum(split_here(i, pos) for i in range(len(lines))), -abs(pos - middle)))
    supported = [index for index in range(len(lines)) if split_here(index, pivot)]
    if len(supported) < 3:
        return _staggered_zones(lines, middle, min_gap)

    zones = []
    offset = 0
    start = supported[0]
    last = start
    for candidate in [*supported[1:], len(lines)]:
        if candidate < len(lines) and all(_single_side(line, pivot) for line in lines[last + 1:candidate]):
            if lines[candidate][0].box[1] - lines[last][0].box[1] <= 80:
                last = candidate
                continue
        if sum(split_here(index, pivot) for index in range(start, last + 1)) >= 3:
            if offset < start:
                zones.append(lines[offset:start])
            paired_lines = lines[start:last + 1]
            zones.extend([
                [side for line in paired_lines if (side := [word for word in line if word.box[0] < pivot])],
                [side for line in paired_lines if (side := [word for word in line if word.box[0] >= pivot])],
            ])
            offset = last + 1
        start = last = candidate
    if offset < len(lines):
        zones.append(lines[offset:])
    return zones


def _single_side(line: list[Line], pivot: float) -> bool:
    return all(word.box[2] < pivot for word in line) or all(word.box[0] >= pivot for word in line)


def _staggered_zones(lines: list[list[Line]], middle: float, min_gap: float) -> list[list[list[Line]]]:
    """Split overlapping vertical lanes even when their baselines are offset."""
    zones = []
    pending = []
    parallel = []

    def flush():
        left = [line for side, line in parallel if side == 0]
        right = [line for side, line in parallel if side == 1]
        if len(left) >= 3 and len(right) >= 3:
            overlap = min(left[-1][0].box[1], right[-1][0].box[1]) - max(left[0][0].box[1], right[0][0].box[1])
            if overlap >= 2 * median([word.size for _, line in parallel for word in line]):
                if pending:
                    zones.append(pending[:])
                    pending.clear()
                zones.extend((left, right))
                parallel.clear()
                return
        pending.extend(line for _, line in parallel)
        parallel.clear()

    for line in lines:
        if line[-1].box[2] <= middle - min_gap / 4:
            side = 0
        elif line[0].box[0] >= middle + min_gap / 4:
            side = 1
        else:
            flush()
            pending.append(line)
            continue
        if parallel and line[0].box[1] - parallel[-1][1][0].box[1] > 4 * line[0].size:
            flush()
        parallel.append((side, line))
    flush()
    if pending:
        zones.append(pending)
    return zones
