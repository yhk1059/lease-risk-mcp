import json
import re

import pytest

from core.masking import mask
from pipeline import Analysis, analyze
from render.pages import BUDGET, SECTIONS, get_page
from render.sections import render_sections


def _analyze(text):
    result = analyze(text)
    assert isinstance(result, Analysis)
    return result


def _expected(analysis, section):
    sections = render_sections(
        analysis.terms, analysis.reg, analysis.findings, analysis.ledger, analysis.requests,
        analysis.adjustment, analysis.band,
    )
    return mask(sections[section], analysis.names)


def _pages(analysis, section):
    pages = []
    page = 1
    while page is not None:
        result = get_page(analysis, section, page)
        assert set(result) == {"section", "page", "md", "next_page"}
        assert result["section"] == section
        assert result["page"] == page
        assert result["md"]
        assert len(json.dumps(result, ensure_ascii=False, separators=(",", ":"))) <= BUDGET
        assert result["next_page"] in (None, page + 1)
        for block in result["md"].split("\n\n"):
            if block.startswith("| "):
                header, separator, *rows = block.split("\n")
                assert len(header.split(" | ")) == len(separator.split(" | "))
                assert set(separator[2:-2].split(" | ")) == {"---"}
                assert rows
                assert all(len(row.split(" | ")) == len(header.split(" | ")) for row in rows)
        pages.append(result["md"])
        page = result["next_page"]
    return pages


def _join_pages(pages):
    blocks = []
    for page in pages:
        first, *rest = page.split("\n\n")
        if blocks and first.startswith("| ") and blocks[-1].startswith("| "):
            header, separator, *rows = first.split("\n")
            if blocks[-1].split("\n")[:2] == [header, separator]:
                blocks[-1] += "\n" + "\n".join(rows)
            else:
                blocks.append(first)
        else:
            blocks.append(first)
        blocks.extend(rest)

    merged = "\n\n".join(blocks).split("\n")

    def fragment(line):
        assert line.startswith("| ") and line.endswith(" |")
        first, *rest = line[2:-2].split(" | ")
        match = re.fullmatch(r"(.*) \(이어짐 (\d+)/(\d+)\)", first)
        assert match
        return [match[1], *rest], int(match[2]), int(match[3])

    lines = iter(merged)
    result = []
    for line in lines:
        if " (이어짐 " not in line:
            result.append(line)
            continue
        cells, part, total = fragment(line)
        assert part == 1 and total > 1
        for expected in range(2, total + 1):
            more, part, count = fragment(next(lines))
            assert (part, count) == (expected, total)
            cells = [left + right for left, right in zip(cells, more, strict=True)]
        result.append("| " + " | ".join(cells) + " |")
    return "\n".join(result)


@pytest.mark.parametrize("scenario", [f"S{i}" for i in range(1, 12)])
@pytest.mark.parametrize("section", ("requests", "verdict", "ledger", "read", "notice"))
def test_scenario_pages_preserve_the_section(load_input, scenario, section):
    analysis = _analyze(load_input(scenario))
    assert _join_pages(_pages(analysis, section)) == _expected(analysis, section)


def _large_input(base, variant):
    head, tail = base.split("【 을 구 】", maxsplit=1)
    title, body = tail.split("\n", maxsplit=1)
    if variant in ("50", "400"):
        rows = "".join(
            f"{i} 근저당권설정 2021년5월10일 제20001호 "
            "채권최고액 금100,000원 근저당권자 가상은행\n"
            for i in range(2, int(variant) + 2)
        )
        body = body.replace("-- 이 하 여 백 --", rows + "-- 이 하 여 백 --", 1)
    elif variant == "unread":
        body = "".join(f"가상 미인식 항목 {i}\n" for i in range(400)) + body
    else:
        long_line = '가상 미인식 | "근거" \\ <표시> ' + "가" * 3000
        long_line += '가' * (3100 - len(long_line))
        body = long_line + "\n" + body
    return head + "【 을 구 】" + title + "\n" + body


@pytest.mark.parametrize("variant", ("50", "400", "unread", "long_line"))
def test_large_pages_keep_every_cell(load_input, variant):
    analysis = _analyze(_large_input(load_input("S11"), variant))
    results = {section: _pages(analysis, section) for section in SECTIONS}
    for section, pages in results.items():
        assert _join_pages(pages) == _expected(analysis, section)
    assert len(results["read"]) > 1
    if variant != "unread":
        assert any("(이어짐 1/" in md for pages in results.values() for md in pages)


def test_pagination_is_repeatable(load_input):
    text = _large_input(load_input("S11"), "50")
    first, second, third = [_pages(_analyze(text), "requests") for _ in range(3)]
    assert first == second == third


def test_unread_names_are_masked_before_splitting(load_input):
    text = load_input("S11").replace(
        "【 을 구 】 (소유권 이외의 권리에 관한 사항)\n",
        "【 을 구 】 (소유권 이외의 권리에 관한 사항)\n"
        "가상 미인식 소유자 최가상 000000-1234567 " + "가" * 3100 + "\n",
    )
    analysis = _analyze(text)
    assert "최가상" in analysis.names
    pages = _pages(analysis, "read")
    assert all("최가상" not in md and "1234567" not in md for md in pages)
    assert "최OO 000000-*******" in _join_pages(pages)


def test_continuations_preserve_markdown_pipe_escapes(load_input):
    text = load_input("S11").replace(
        "【 을 구 】 (소유권 이외의 권리에 관한 사항)\n",
        "【 을 구 】 (소유권 이외의 권리에 관한 사항)\n"
        "미인식 " + "가|" * 1100 + "가나다\n",
    )
    analysis = _analyze(text)
    pages = _pages(analysis, "read")
    rows = (row for md in pages for row in md.split("\n") if "(이어짐 " in row)
    for row in rows:
        for cell in row[2:-2].split(" | "):
            assert not re.search(r"(?<!\\)(?:\\\\)*\|", cell)
    assert _join_pages(pages) == _expected(analysis, "read")


def test_invalid_page_and_section(load_input):
    analysis = _analyze(load_input("S11"))
    assert SECTIONS == ("requests", "verdict", "ledger", "read", "notice")
    assert BUDGET == 3000
    assert get_page(analysis, "missing", 1) == {"error": "unknown_section"}
    assert get_page(analysis, "read", 0) == {"error": "page_out_of_range"}
    last_page = len(_pages(analysis, "read"))
    assert get_page(analysis, "read", last_page + 1) == {"error": "page_out_of_range"}
