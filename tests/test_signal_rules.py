import pytest

from core import purposes
from core.models import ContractTerms, Result
from intake.contract import parse_contract, split_input
from intake.registry import parse_registry
from ledger.builder import build_ledger
from rules.hug import house_price, rule_h1, rule_h2, senior_sum
from rules import other


_TENANCY = (
    "1 주택임차권 2025년3월2일 제30001호 2025년2월20일 "
    "서울가상지방법원의 임차권등기명령(2025카임100) 임차보증금 금50,000,000원 임차권자 박가상"
)
_SHARED = (
    "1 소유권보존 2020년3월25일 제10001호 공유자 지분 2분의 1 김가상 000000-******* "
    "지분 2분의 1 이가상 000000-*******"
)


def _read(text):
    contract, registry = split_input(text)
    terms = parse_contract(contract)
    assert isinstance(terms, ContractTerms)
    return terms, parse_registry(registry)


@pytest.mark.parametrize(("amount", "results"), [
    (50_000_000, (Result.UNDETERMINED, Result.UNDETERMINED)),
    (100_000_000, (Result.RISK, Result.UNDETERMINED)),
    (180_000_000, (Result.RISK, Result.RISK)),
    (None, (Result.UNDETERMINED, Result.UNDETERMINED)),
])
def test_tenancy_blocks_total_but_keeps_confirmed_amount(load_input, amount, results):
    amount_text = "" if amount is None else f"임차보증금 금{amount:,}원 "
    row = _TENANCY.replace("임차보증금 금50,000,000원 ", amount_text)
    terms, reg = _read(load_input("S1").replace("기록사항 없음", row, 1))
    senior = senior_sum(reg)
    lines = {line.key: line for line in senior.entries}
    assert lines["senior.total"].value is None
    assert lines["senior.row.을구.1"].value == amount
    assert ("senior.gap.eulgu" in lines) == (amount is None)
    if amount is None:
        assert "senior.known" not in lines
    else:
        assert lines["senior.known"].value == amount
    gap = lines["senior.gap.tenancy"]
    assert (gap.value, gap.item, gap.source) == (None, "을구에 임차권등기 있음", "을구 1 주택임차권")
    price = house_price(terms)
    for rule, expected in zip((rule_h1, rule_h2), results, strict=True):
        finding = rule(terms, reg, price, senior).finding
        assert finding.result == expected
        assert gap.key in finding.ledger_refs

    result = other.rule_l1(reg)
    assert result.finding.result == Result.NEEDS_CHECK
    assert result.finding.title == "을구에 임차권등기 있음"
    assert "소액임차인 최우선변제를 받지 못해요." in result.finding.ask_hints[0]
    assert result.finding.criteria_refs == ()
    entry, = result.entries
    assert result.finding.ledger_refs == (entry.key,) == ("L1.row.을구.1",)
    ledger, _ = build_ledger([entry])
    assert ledger[0].value is None
    assert ledger[0].source == f"을구 1 · {row}"


def test_cancelled_tenancy_does_not_block_total(load_input):
    row = f"{_TENANCY}\n2 1번주택임차권등기말소 2025년3월3일 제30002호"
    _, reg = _read(load_input("S1").replace("기록사항 없음", row, 1))
    assert reg.sections["을구"].value == "확인 완료"
    assert other.rule_l1(reg).finding is None
    lines = {line.key: line for line in senior_sum(reg).entries}
    assert "senior.gap.tenancy" not in lines
    assert lines["senior.total"].value == 0


def test_shared_ownership_requires_authority_check_even_without_parsed_owner(load_input):
    text = load_input("S1").replace(
        "1 소유권보존 2020년3월25일 제10001호 소유자 김가상 000000-*******", _SHARED, 1,
    )
    terms, reg = _read(text)
    assert reg.owner is None
    assert other.is_co_owned(reg)
    result = other.rule_o2(reg)
    assert result.finding.result == Result.NEEDS_CHECK
    assert result.finding.title == "갑구 소유권이 공유"
    entry, = result.entries
    assert result.finding.ledger_refs == (entry.key,) == ("O2.row.갑구.1",)
    assert entry.source == "갑구 1 소유권보존"
    for owner in (None, "김가상"):
        finding = other.rule_o1(terms, reg.model_copy(update={"owner": owner})).finding
        assert finding.result == Result.NEEDS_CHECK
        assert finding.title == "공유 주택이라 임대인 권한 확인 필요"
    assert other.rule_o1(terms, reg.model_copy(update={"owner": "이가상"})).finding.result == Result.RISK


def test_share_transfer_is_known_and_cancelled_share_is_excluded(load_input):
    row = "2 갑지분전부이전 2026년10월1일 제10005호 공유자 이가상"
    text = load_input("S1").replace("【 을 구 】", f"{row}\n【 을 구 】", 1)
    _, reg = _read(text)
    assert other.is_co_owned(reg)
    assert other.rule_u1(reg).finding is None
    _, reg = _read(text.replace(
        "【 을 구 】", "3 2번갑지분전부이전등기말소 2026년10월2일 제10006호\n【 을 구 】", 1,
    ))
    assert not other.is_co_owned(reg)
    assert other.rule_o2(reg).finding is None


def test_single_owner_keeps_original_o1_verdict(load_input):
    terms, reg = _read(load_input("S1"))
    assert not other.is_co_owned(reg)
    assert other.rule_o2(reg).finding is None
    result = other.rule_o1(terms, reg)
    assert result.finding.result == Result.PASS
    assert result.entries[0].formula == "—"


def test_ownership_transfer_uses_receipt_date_in_existing_ledger_entry(load_input):
    row = "2 소유권이전 2026년10월1일 제10005호 2026년9월1일 매매 소유자 김가상 000000-*******"
    terms, reg = _read(load_input("S1").replace("【 을 구 】", f"{row}\n【 을 구 】", 1))
    result = other.rule_o1(terms, reg)
    assert result.finding.result == Result.PASS
    entry, = result.entries
    assert entry.key == "O1.owner"
    assert entry.formula == "마지막 소유권 이전 접수 2026-10-01"


@pytest.mark.parametrize("purpose", ["등기명의인표시변경", "등기명의인표시경정"])
def test_name_change_does_not_trigger_u1_or_block_total(load_input, purpose):
    assert purposes.is_name_change(purpose)
    assert purposes.is_name_change(f"1번{purpose}")
    row = f"1-1 {purpose} 2023년5월1일 제10003호 2023년4월1일 전거"
    _, reg = _read(load_input("S1").replace("【 을 구 】", f"{row}\n【 을 구 】", 1))
    assert other.rule_u1(reg).finding is None
    _, reg = _read(load_input("S2").replace("-- 이 하 여 백 --", f"{row}\n-- 이 하 여 백 --", 1))
    assert other.rule_u1(reg).finding is None
    lines = {line.key: line for line in senior_sum(reg).entries}
    assert "senior.gap.amendment" not in lines
    assert lines["senior.total"].value == 60_000_000


@pytest.mark.parametrize(("purpose", "expected"), [
    ("임차권등기", True), ("주택임차권", True), ("전세권설정", False),
    ("임차권이전", False), ("주택임차권말소", False),
])
def test_tenancy_classification_matches_only_base_registrations(purpose, expected):
    assert purposes.is_tenancy_registration(purpose) is expected


def test_l1_ledger_line_has_no_value_and_keeps_source(load_input):
    from pipeline import analyze
    text = load_input("S1").replace(
        "기록사항 없음",
        "1 주택임차권 2025년3월2일 제30001호 2025년2월20일 서울가상지방법원의 임차권등기명령(2025카임100) "
        "임차보증금 금50,000,000원 임차권자 박가상", 1,
    )
    analysis = analyze(text)
    line = {item.ref: item for item in analysis.ledger}[analysis.key_to_ref["L1.row.을구.1"]]
    assert line.value is None
    assert "주택임차권" in line.source
