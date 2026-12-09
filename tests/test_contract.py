from datetime import date

import pytest

from core.models import ContractTerms
from intake.contract import parse_contract, split_input


@pytest.mark.parametrize(
    ("name", "deposit", "rent", "price", "landlord"),
    [
        ("S1", 200_000_000, 0, 200_000_000, "김가상"),
        ("S2", 150_000_000, 0, 150_000_000, "김가상"),
        ("S3", 200_000_000, 0, 200_000_000, "김가상"),
        ("S4", 200_000_000, 0, 200_000_000, None),
        ("S5", 200_000_000, 0, 200_000_000, "김가상"),
        ("S6", 150_000_000, 0, None, "김가상"),
        ("S7", 200_000_000, 0, 200_000_000, "박가상"),
        ("S8", 150_000_000, 0, None, "김가상"),
        ("S9", 150_000_000, 0, 150_000_000, "김가상"),
        ("S10", 200_000_000, 500_000, 200_000_000, "김가상"),
        ("S11", 150_000_000, 0, 150_000_000, "박가상"),
    ],
)
def test_parse_scenario_contract(load_input, name, deposit, rent, price, landlord):
    text = load_input(name)
    parts = split_input(text)
    assert isinstance(parts, tuple)
    contract, registry = parts
    numbered = list(enumerate(text.splitlines(), start=1))
    registry_header = text.splitlines().index("[등기부]")
    assert contract == numbered[1:registry_header]
    assert registry == numbered[registry_header + 1:]

    terms = parse_contract(contract)
    assert isinstance(terms, ContractTerms)
    assert terms.deposit == deposit
    assert terms.monthly_rent == rent
    assert terms.price_basis == ("공동주택가격" if price is not None else None)
    assert terms.price_amount == price
    assert terms.house_type == "다세대"
    assert terms.region == "서울 마포구"
    assert terms.landlord == landlord
    assert terms.landlord_masked is False
    assert terms.balance_date == date(2027, 1, 15)
    assert terms.field_lines == {line.split(":")[0]: number for number, line in contract}


def test_split_preserves_line_numbers_and_whitespace():
    parts = split_input("\r\n [계약 조건] \r\n\r\n 보증금: 2억 \r\n[등기부]\r\n 가상 등기부 ")
    assert parts == ([(3, ""), (4, " 보증금: 2억 ")], [(6, " 가상 등기부 ")])


@pytest.mark.parametrize(
    ("text", "line", "heading", "reason"),
    [
        ("[등기부]", 1, "[계약 조건]", "누락"),
        ("[계약 조건]", 1, "[등기부]", "누락"),
        ("[계약 조건]\n\n[계약 조건]\n[등기부]", 3, "[계약 조건]", "중복"),
        ("[계약 조건]\n[등기부]\n\n[등기부]", 4, "[등기부]", "중복"),
    ],
)
def test_split_reports_missing_or_duplicate_sections(text, line, heading, reason):
    errors = split_input(text)
    assert isinstance(errors, list)
    assert len(errors) == 1
    assert errors[0].line == line
    assert heading in errors[0].message
    assert reason in errors[0].message


@pytest.mark.parametrize("landlord", ["김OO", "김○○", "김**"])
def test_parse_optional_fields_and_masked_landlord(landlord):
    terms = parse_contract([(2, " "), (3, " 보증금 : 230,000,000 "), (4, f"임대인: {landlord}")])
    assert terms == ContractTerms(
        deposit=230_000_000, landlord=landlord, field_lines={"보증금": 3, "임대인": 4}
    )
    assert terms.landlord_masked is True


@pytest.mark.parametrize("basis", ["KB시세", "공동주택가격", "기준시가", "감정평가", "매매가"])
def test_parse_price_accepts_all_supported_bases(basis):
    terms = parse_contract([(2, "보증금: 0"), (3, f"주택가격: {basis} 2억 3천만")])
    assert isinstance(terms, ContractTerms)
    assert (terms.price_basis, terms.price_amount) == (basis, 230_000_000)


@pytest.mark.parametrize(
    ("invalid_line", "reason"),
    [
        ("보증금: 1억", "중복"),
        ("보증금: ", "값"),
        ("보증금: 가상", "금액"),
        ("월세: 가상", "금액"),
        ("잔금일: 20270115", "YYYY-MM-DD"),
        ("잔금일: 2027-1-15", "YYYY-MM-DD"),
        ("잔금일: 2027-02-29", "날짜"),
        ("주택 유형: 다가구", "주택 유형"),
        ("주택가격: 2억", "<근거> <금액>"),
        ("주택가격: 가상시세 2억", "근거"),
        ("주택가격: 감정평가 가상", "금액"),
        ("임대인: ", "임대인"),
        ("가상항목: 김가상", "알 수 없는 칸"),
        ("임대인 김가상", "칸 이름"),
    ],
)
def test_parse_reports_original_line_and_reason(invalid_line, reason):
    lines = [(11, invalid_line)]
    if not invalid_line.startswith("보증금:") or reason == "중복":
        lines.insert(0, (10, "보증금: 2억"))
    errors = parse_contract(lines)
    assert isinstance(errors, list)
    assert len(errors) == 1
    assert errors[0].line == 11
    assert reason in errors[0].message
    assert "김가상" not in errors[0].message


def test_parse_collects_independent_errors_including_missing_deposit():
    errors = parse_contract([(3, ""), (4, "월세: 가상"), (5, "잔금일: 가상")])
    assert isinstance(errors, list)
    assert {error.line for error in errors} == {2, 4, 5}
    assert any("보증금" in error.message and "필수" in error.message for error in errors)

    empty_errors = parse_contract([])
    assert isinstance(empty_errors, list)
    assert len(empty_errors) == 1
    assert empty_errors[0].line == 1
    assert "보증금" in empty_errors[0].message
