from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator
from typing import TYPE_CHECKING, cast

from core.masking import mask
from render.sections import render_sections

if TYPE_CHECKING:
    from pipeline import Analysis


SECTIONS = ("requests", "verdict", "ledger", "read", "notice")
BUDGET = 3000
_CELL_ESCAPE = re.compile(r"\\\\|\\\||&(?:amp|lt|gt);")


def _response(section: str, page: int, md: str, next_page: int | None) -> dict:
    return {"section": section, "page": page, "md": md, "next_page": next_page}


def _fits(section: str, page: int, md: str) -> bool:
    # 마지막 쪽의 null과 다음 쪽 번호 중 직렬화했을 때 더 긴 쪽으로 예산을 잰다.
    next_page = page + 1 if page + 1 >= 1000 else None
    return len(json.dumps(
        _response(section, page, md, next_page), ensure_ascii=False, separators=(",", ":"),
    )) <= BUDGET


def _marked_row(cells: list[str], part: int, total: int) -> str:
    first, *rest = cells
    return "| " + " | ".join((f"{first} (이어짐 {part}/{total})", *rest)) + " |"


def _split_row(row: str, fits: Callable[[str], bool]) -> Iterator[str]:
    # 렌더러가 셀 안의 파이프를 이스케이프하므로 구분자만 그대로 남아 있다.
    pending = [row[2:-2].split(" | ")]
    fragments = []
    while pending:
        cells = pending.pop()
        # 각 조각에는 원본 문자가 남으므로 총 조각 수는 원본 행 길이를 넘지 않는다.
        if fits(_marked_row(cells, len(row), len(row))):
            fragments.append(cells)
            continue
        column = max(range(len(cells)), key=lambda index: len(cells[index]))
        cell = cells[column]
        midpoint = len(cell) // 2
        # 이어지는 쪽에서도 파이프와 HTML 문자 이스케이프가 온전해야 한다.
        for escaped in _CELL_ESCAPE.finditer(cell):
            if escaped.end() > midpoint:
                if escaped.start() < midpoint:
                    midpoint = escaped.end()
                break
        cells[column] = cell[:midpoint]
        tail = [""] * len(cells)
        tail[column] = cell[midpoint:]
        pending.extend((tail, cells))
    for part, cells in enumerate(fragments, start=1):
        yield _marked_row(cells, part, len(fragments))


def _paginate(section: str, md: str) -> Iterator[str]:
    page = 1
    current = ""
    for block in md.split("\n\n"):
        if not block.startswith("| "):
            combined = f"{current}\n\n{block}" if current else block
            if _fits(section, page, combined):
                current = combined
            else:
                yield current
                page += 1
                current = block
            continue

        header, separator, *rows = block.split("\n")
        table_header = f"{header}\n{separator}\n"
        at_table_start = True
        for row in rows:
            if _fits(section, page + 1, table_header + row):
                parts = (row,)
            else:
                # 원본 문자마다 쪽 하나를 써도 이 번호를 넘지 않는다.
                parts = _split_row(row, lambda part: _fits(section, len(md), table_header + part))
            for part in parts:
                if at_table_start:
                    combined = f"{current}\n\n{table_header}{part}" if current else table_header + part
                else:
                    combined = f"{current}\n{part}"
                if _fits(section, page, combined):
                    current = combined
                else:
                    yield current
                    page += 1
                    current = table_header + part
                at_table_start = False
    if current:
        yield current


def get_page(analysis: Analysis, section: str, page: int) -> dict:
    """이름을 가린 자세히 보기 절에서 요청한 쪽을 반환한다."""
    if section not in SECTIONS:
        return {"error": "unknown_section"}
    if page < 1:
        return {"error": "page_out_of_range"}

    sections = render_sections(
        analysis.terms, analysis.reg, analysis.findings, analysis.ledger, analysis.requests,
        analysis.adjustment, analysis.band,
    )
    md = cast(str, mask(sections[section], analysis.names))
    pages = _paginate(section, md)
    for number, content in enumerate(pages, start=1):
        if number == page:
            next_page = page + 1 if next(pages, None) is not None else None
            return _response(section, page, content, next_page)
    return {"error": "page_out_of_range"}
