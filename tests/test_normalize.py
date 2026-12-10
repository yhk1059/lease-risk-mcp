from hashlib import sha256

import pytest

from core.normalize import RULES_VERSION, analysis_id, normalize
from intake.contract import parse_contract, split_input


@pytest.mark.parametrize(
    ("prefix", "blank_prefix", "bom", "newline"),
    [
        ("", "", "\ufeff", "\n"),
        ("", "", "", "\r\n"),
        ("자세히\n", "\n", "", "\n"),
        (" \n\n\t 자세히  \n", " \n\n\n", "\ufeff", "\r\n"),
        ("자세히\n", "\n", "", "\r"),
    ],
)
def test_split_s11_preserves_original_line_numbers(load_input, prefix, blank_prefix, bom, newline):
    text = load_input("S11")
    original = split_input(text)
    assert isinstance(original, tuple)
    offset = blank_prefix.count("\n")
    expected = tuple([(number + offset, raw) for number, raw in section] for section in original)

    assert split_input(bom + (prefix + text).replace("\n", newline)) == expected


def test_normalize_blanks_the_detail_line_and_preserves_other_characters():
    text = "\ufeff \r\n\r\t 자세히  \r\n[계약 조건]  \r보증금: 2억 \n\ufeff"
    assert normalize(text) == (" \n\n\n[계약 조건]  \n보증금: 2억 \n\ufeff", True)


def test_detail_marker_after_content_is_preserved():
    text = "[계약 조건]\n자세히\n보증금: 2억  "
    assert normalize(text) == (text, False)


def test_missing_deposit_reports_contract_header_in_original_message():
    text = "자세히\n\n[계약 조건]\n월세: 0\n[등기부]\n가상 등기부"
    sections = split_input(text)
    assert isinstance(sections, tuple)
    errors = parse_contract(sections[0])
    assert isinstance(errors, list)
    assert [(error.line, error.message) for error in errors] == [
        (3, "보증금은 필수 칸입니다."),
    ]


def test_analysis_id_is_stable_and_ignores_only_the_detail_marker(load_input):
    text = load_input("S11")
    assert RULES_VERSION == "1.1.2"
    expected = sha256((text + RULES_VERSION).encode("utf-8")).hexdigest()[:16]
    assert [analysis_id(text) for _ in range(3)] == [expected] * 3
    assert len(expected) == 16
    assert analysis_id("자세히\n" + text) == expected
    assert analysis_id("\ufeff" + ("자세히\n" + text).replace("\n", "\r\n")) == expected
    assert analysis_id(" \n\t자세히 \n" + text) == analysis_id(" \n" + text)
    assert analysis_id("\n" + text) != expected

    changed = text.replace("보증금: 1억5천", "보증금: 1억6천", 1)
    assert changed != text
    assert analysis_id(changed) != expected
