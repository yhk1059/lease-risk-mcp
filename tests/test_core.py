from datetime import date

import pytest
from pydantic import ValidationError

from core.masking import CORPORATE_MARKERS, is_corporate, mask, mask_person
from core.models import (
    Agreement,
    ContractTerms,
    Finding,
    FormatError,
    LedgerLine,
    Registry,
    RegistryRow,
    RequestRow,
    Result,
    SectionState,
)
from core.money import format_korean, format_permille, format_won, parse_amount


@pytest.mark.parametrize(
    ("text", "won"),
    [
        ("2억", 200_000_000),
        ("2억 3천만", 230_000_000),
        ("1억5천", 150_000_000),
        ("1억 5천만", 150_000_000),
        ("6천만", 60_000_000),
        ("50만", 500_000),
        ("0", 0),
        ("230,000,000", 230_000_000),
        ("230000000", 230_000_000),
        ("금60,000,000원", 60_000_000),
        ("2억원", 200_000_000),
        ("\t2억\n 3천만", 230_000_000),
        ("2억 9,230만 7,692원", 292_307_692),
    ],
)
def test_parse_amount(text, won):
    assert parse_amount(text) == won


@pytest.mark.parametrize(
    "text",
    ["", "금원", "2.5억", "-1만", "1,00,000", "1억억", "1만2억", "1억5", "5천", "약2억"],
)
def test_parse_amount_rejects_unknown_format(text):
    with pytest.raises(ValueError):
        parse_amount(text)


@pytest.mark.parametrize(
    ("won", "label"),
    [
        (129_000_000, "1억 2,900만 원"),
        (292_307_692, "2억 9,230만 7,692원"),
        (200_000_000, "2억 원"),
        (500_000, "50만 원"),
        (7_692, "7,692원"),
        (0, "0원"),
        (-129_000_000, "-1억 2,900만 원"),
    ],
)
def test_format_korean(won, label):
    assert format_korean(won) == label
    if won >= 0:
        assert parse_amount(label) == won


def test_ledger_number_formats():
    assert format_won(129_000_000) == "129,000,000원"
    assert format_won(-7_692) == "-7,692원"
    assert format_permille(714) == "71.4%"
    assert format_permille(900) == "90%"
    assert format_permille(0) == "0%"


@pytest.mark.parametrize(
    ("name", "masked"),
    [(None, False), ("김가상", False), ("김OO", True), ("김○○", True), ("김*상", True)],
)
def test_contract_model(name, masked):
    terms = ContractTerms(deposit=200_000_000, landlord=name, field_lines={"보증금": 2})
    assert terms.landlord_masked is masked
    assert terms.monthly_rent == 0


def test_model_enum_values():
    assert {result.value for result in Result} == {"위험", "통과", "확인 필요", "판정 불가"}
    assert {state.value for state in SectionState} == {
        "확인 완료", "권리 없음 명시", "누락·해석 불가",
    }


def test_frozen_models():
    row = RegistryRow(
        section="을구", rank="3-1", purpose="근저당권설정", receipt_date=date(2020, 3, 25),
        amount=60_000_000, raw="가상은행 금60,000,000원", line_start=9, cancelled_by="4",
    )
    registry = Registry(
        sections={"표제부": "확인 완료", "갑구": "권리 없음 명시", "을구": "확인 완료"},
        rows=[row], unread_lines=[],
    )
    ledger = LedgerLine(
        ref="L1", item="참고 비율", formula="가상 산식", value=714, unit="천분율",
        input_refs=(), criteria_refs=(), source="가상 입력",
    )
    finding = Finding(
        id="H1", rule="H1", result="위험", title="가상 판정", ledger_refs=("L1",),
        ask_hints=(), criteria_refs=(),
    )
    request = RequestRow(
        id="R1", group="이 집의 등기부 때문에", when="계약 전", to="임대인",
        what="말소 계획", finding_ids=("H1",), ledger_refs=("L1",), source_lines=(row.raw,),
        basis_kind="당사자 합의", basis_ref="특약", check="말소 여부",
    )
    agreement = Agreement(
        id="A1", finding_ids=("H1",), condition_md="{L1} 확인", required_refs=("L1",),
        official_clause_id=None, official_clause_text=None, needs_official_check=True,
    )
    assert registry.rows[0].receipt_date == date(2020, 3, 25)
    assert isinstance(registry.sections["을구"], SectionState)
    assert isinstance(finding.result, Result)
    for model, field in [
        (FormatError(line=1, message="가상 오류"), "message"),
        (ContractTerms(deposit=0, field_lines={}), "deposit"),
        (row, "rank"),
        (registry, "owner"),
        (ledger, "value"),
        (finding, "result"),
        (request, "what"),
        (agreement, "condition_md"),
    ]:
        with pytest.raises(ValidationError, match="frozen_instance"):
            setattr(model, field, getattr(model, field))


@pytest.mark.parametrize("marker", CORPORATE_MARKERS)
def test_corporate_marker(marker):
    name = f"가상{marker}"
    assert is_corporate(name)
    assert mask_person(name) == name


def test_mask_person():
    assert not is_corporate("김가상")
    assert mask_person("김가상") == "김OO"
    assert mask_person("김가") == "김O"
    assert mask_person("") == ""


def test_mask_nested_response():
    error = FormatError(line=2, message="김가상 000000-1234567")
    response = {
        "김가상": [error, (3, "박가상 000000-1******", "가상은행"), None],
        "원문": "김가상과 김가, 김가상신탁 주식회사",
    }
    names = ["김가", "김가상", "박가상", "가상은행", "김가상신탁 주식회사", ""]
    expected = {
        "김가상": [
            {"line": 2, "message": "김OO 000000-*******"},
            (3, "박OO 000000-*******", "가상은행"), None,
        ],
        "원문": "김OO과 김O, 김가상신탁 주식회사",
    }
    assert mask(response, iter(names)) == expected
    assert mask(response, reversed(names)) == expected
    assert response["김가상"][0] is error
    assert error.message == "김가상 000000-1234567"


def test_mask_resident_numbers_without_names():
    assert mask("000000-******* / 000000-12**567", []) == "000000-******* / 000000-*******"
