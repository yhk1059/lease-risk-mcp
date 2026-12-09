from datetime import date

import pytest

from core.models import ContractTerms, FormatError, SectionState
from intake.contract import parse_contract, split_input
from intake.registry import fill_from_registry, parse_registry


@pytest.fixture
def registry_lines(load_input):
    def read(name):
        parts = split_input(load_input(name))
        assert isinstance(parts, tuple)
        return parts[1]

    return read


def test_reads_explicitly_empty_section_and_header_fields(registry_lines):
    reg = parse_registry(registry_lines("S1"))
    assert reg.sections == {
        "표제부": SectionState.COMPLETE,
        "갑구": SectionState.COMPLETE,
        "을구": SectionState.EXPLICITLY_EMPTY,
    }
    assert reg.address == "서울특별시 마포구 가상동 100"
    assert reg.building_usage == "다세대"
    assert reg.viewed_at == "2026년12월01일 10시00분00초"
    assert reg.owner == "김가상"
    assert reg.unread_lines == []


def test_joins_mortgage_across_page_headers_and_ignores_summary(registry_lines):
    lines = registry_lines("S2")
    reg = parse_registry(lines)
    mortgage, = [row for row in reg.rows if row.section == "을구"]
    assert (mortgage.rank, mortgage.purpose) == ("1", "근저당권설정")
    assert mortgage.receipt_date == date(2021, 5, 10)
    assert mortgage.receipt_no == "20001"
    assert mortgage.amount == 60_000_000
    assert mortgage.holder == "가상은행"
    assert mortgage.line_start == next(line for line, raw in lines if raw.startswith("1 근저당"))
    assert "채권최고액 금60,000,000원" in mortgage.raw
    assert "[집합건물]" not in mortgage.raw
    assert reg.sections["을구"] == SectionState.COMPLETE
    assert reg.unread_lines == []


def test_reads_provisional_attachment(registry_lines):
    reg = parse_registry(registry_lines("S3"))
    attachment, = [row for row in reg.rows if row.purpose == "가압류"]
    assert (attachment.section, attachment.rank) == ("갑구", "2")
    assert attachment.receipt_date == date(2025, 8, 1)
    assert attachment.amount == 30_000_000
    assert attachment.holder == "박가상"


@pytest.mark.parametrize("name", ["S4", "S11"])
def test_reads_trustee_as_owner(registry_lines, name):
    reg = parse_registry(registry_lines(name))
    assert reg.owner == "가상신탁 주식회사"
    trust, = [row for row in reg.rows if row.holder == reg.owner]
    assert trust.section == "갑구"
    assert "신탁" in trust.raw
    assert "신탁원부 제2022-1호" in trust.raw


def test_marks_cancelled_right_in_its_own_section(registry_lines):
    reg = parse_registry(registry_lines("S5"))
    mortgage, cancellation = [row for row in reg.rows if row.section == "을구"]
    assert mortgage.cancelled_by == "2"
    assert cancellation.purpose == "1번근저당권설정등기말소"
    assert reg.rows[0].cancelled_by is None
    assert reg.sections["을구"] == SectionState.COMPLETE


def test_missing_section_is_not_explicitly_empty(registry_lines):
    reg = parse_registry(registry_lines("S9"))
    assert reg.sections["을구"] == SectionState.INCOMPLETE
    assert all(row.section != "을구" for row in reg.rows)


def test_preserves_unread_line_with_original_whitespace(registry_lines):
    lines = registry_lines("S2")
    title_index = next(index for index, (_, raw) in enumerate(lines) if "을 구" in raw)
    text = [raw for _, raw in lines]
    text.insert(title_index + 1, "  가상 미확인 문장  ")
    numbered = list(enumerate(text, start=lines[0][0]))
    reg = parse_registry(numbered)
    assert reg.unread_lines == [numbered[title_index + 1]]
    assert reg.sections["을구"] == SectionState.INCOMPLETE
    assert reg.sections["갑구"] == SectionState.COMPLETE
    assert any(row.amount == 60_000_000 for row in reg.rows)


def test_unmatched_cancellation_does_not_affect_other_section(registry_lines):
    lines = [(number, raw.replace("1번근저당", "9번근저당")) for number, raw in registry_lines("S5")]
    reg = parse_registry(lines)
    assert reg.unread_lines == [next(line for line in lines if line[1].startswith("2 9번"))]
    assert all(row.cancelled_by is None for row in reg.rows)
    assert reg.sections["을구"] == SectionState.INCOMPLETE


def test_rejects_current_only_and_summary_only(registry_lines):
    lines = [(n, raw.replace("말소사항 포함", "현재 유효사항")) for n, raw in registry_lines("S1")]
    summary_index = next(index for index, (_, raw) in enumerate(lines) if "주요 등기사항 요약" in raw)
    for unsupported in (lines, lines[summary_index:]):
        reg = parse_registry(unsupported)
        assert set(reg.sections.values()) == {SectionState.INCOMPLETE}
        assert reg.rows == []


def test_reads_subrank_split_fields_and_latest_active_owner():
    lines = list(enumerate([
        "【갑  구】",
        "1 소유권보존 2020년3월25일 제10001호 소유자 김가상",
        "1-1 소유권이전",
        "2021년 5월 10일",
        "쪽 1 / 2",
        "제20001호 소유자 박가상 000000-*******",
        "2 1-1번 소유권이전등기 말소 2023년2월1일 제30001호",
    ], start=1))
    reg = parse_registry(lines)
    transferred = reg.rows[1]
    assert (transferred.rank, transferred.holder) == ("1-1", "박가상")
    assert transferred.receipt_date == date(2021, 5, 10)
    assert transferred.receipt_no == "20001"
    assert transferred.cancelled_by == "2"
    assert reg.owner == "김가상"
    assert reg.sections["갑구"] == SectionState.COMPLETE


@pytest.mark.parametrize("body", [[], ["기록사항 없음", "가상 미확인 문장"]])
def test_empty_heading_or_conflicting_empty_notice_is_incomplete(body):
    reg = parse_registry(list(enumerate(["【을구】", *body], start=1)))
    assert reg.sections["을구"] == SectionState.INCOMPLETE
    if body:
        assert reg.unread_lines == [(3, body[1])]


def test_fills_only_missing_fields_from_registry(load_input, registry_lines):
    parts = split_input(load_input("S1"))
    assert isinstance(parts, tuple)
    original = parse_contract(parts[0])
    assert isinstance(original, ContractTerms)
    reg = parse_registry(registry_lines("S1"))
    assert fill_from_registry(original, reg) == original

    terms = ContractTerms(deposit=original.deposit, field_lines={"보증금": 2})
    filled = fill_from_registry(terms, reg)
    assert isinstance(filled, ContractTerms)
    assert (filled.house_type, filled.region) == ("다세대", "서울특별시 마포구")
    assert filled.field_lines == terms.field_lines
    assert (terms.house_type, terms.region) == (None, None)


def test_reports_missing_fallback_fields_at_contract_heading():
    terms = ContractTerms(deposit=100_000_000, field_lines={"보증금": 5})
    missing = fill_from_registry(terms, parse_registry([]))
    assert isinstance(missing, list)
    assert all(isinstance(error, FormatError) and error.line == 4 for error in missing)
    assert len(missing) == 2
    assert any("주택 유형" in error.message for error in missing)
    assert any("지역" in error.message for error in missing)


@pytest.mark.parametrize(
    "second",
    [
        # 순위번호가 혼자 한 줄에 있으면 다음 등기가 앞 행에 흡수된다.
        ["2", "근저당권설정 2022년5월10일 제30001호 채권최고액 금900,000,000원 근저당권자 가상은행"],
        # 순위번호가 빠진 채 다음 등기가 이어지는 경우
        ["근저당권설정 2022년5월10일 제30001호 채권최고액 금900,000,000원 근저당권자 가상은행"],
    ],
)
def test_row_absorbing_another_registration_is_unread(second):
    lines = list(enumerate([
        "【을구】",
        "1 근저당권설정 2021년5월10일 제20001호 채권최고액 금60,000,000원 근저당권자 가상은행",
        *second,
    ], start=1))
    reg = parse_registry(lines)
    assert reg.sections["을구"] == SectionState.INCOMPLETE
    assert [number for number, _ in reg.unread_lines] == list(range(2, len(lines) + 1))
