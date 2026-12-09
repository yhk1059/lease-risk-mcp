import pytest

from core.criteria import get
from core.models import ContractTerms, Registry, Result, SectionState
from intake.contract import parse_contract, split_input
from intake.registry import parse_registry
from ledger.builder import build_ledger, refs_for
from rules.other import rule_c, rule_d1, rule_o1, rule_p1, rule_t1


def _read_input(text):
    parts = split_input(text)
    assert isinstance(parts, tuple)
    contract, registry = parts
    terms = parse_contract(contract)
    assert isinstance(terms, ContractTerms)
    return terms, parse_registry(registry)


def test_molit_checklist_source():
    criterion = get("MOLIT_CHECKLIST")
    assert criterion.verified
    assert criterion.source_url == "https://www.molit.go.kr/USR/NEWS/m_71/dtl.jsp?id=95091157"
    assert criterion.viewed_on == "2026-12-09"
    assert "1-1" in criterion.research_ref
    assert (criterion.amount, criterion.numerator, criterion.denominator) == (None, None, None)


@pytest.mark.parametrize("scenario", ["S4", "S11"])
def test_t1_trust_in_raw_row_has_ledger_evidence(load_input, scenario):
    _, reg = _read_input(load_input(scenario))
    row = next(row for row in reg.rows if "신탁" in row.raw)
    result = rule_t1(reg)
    assert result.finding.result == Result.NEEDS_CHECK
    ledger, mapping = build_ledger(list(result.entries))
    assert refs_for(result.finding.ledger_refs, mapping) == (ledger[0].ref,)
    assert ledger[0].source == f"갑구 {row.rank} · {row.raw}"
    assert ledger[0].value is None


def test_t1_excludes_cancelled_trust_and_cancellation_row(load_input):
    text = load_input("S4").replace(
        "【 을 구 】", "3 2번소유권이전등기말소 2023년1월5일 제50001호\n【 을 구 】", 1
    )
    _, reg = _read_input(text)
    assert reg.rows[1].cancelled_by == "3"
    assert rule_t1(reg).finding.result == Result.PASS
    assert all("가상신탁" not in entry.source for entry in rule_t1(reg).entries)


@pytest.mark.parametrize(
    ("scenario", "expected", "owner"),
    [
        ("S1", Result.PASS, "김가상"),
        ("S4", Result.NEEDS_CHECK, "가상신탁 주식회사"),
        ("S7", Result.RISK, "김가상"),
        ("S11", Result.RISK, "가상신탁 주식회사"),
    ],
)
def test_o1_compares_original_names_using_current_owner_row(load_input, scenario, expected, owner):
    terms, reg = _read_input(load_input(scenario))
    assert reg.owner == owner
    result = rule_o1(terms, reg)
    assert result.finding.result == expected
    owner_row = next(row for row in reg.rows if row.holder == owner)
    assert result.entries[0].source == f"갑구 {owner_row.rank} · {owner_row.raw}"
    assert result.finding.ledger_refs == (result.entries[0].key,)


@pytest.mark.parametrize("name", ["김OO", "김○○", "김**", "   "])
def test_o1_unusable_landlord_name(load_input, name):
    _, reg = _read_input(load_input("S1"))
    terms = ContractTerms(deposit=0, landlord=name, field_lines={})
    assert rule_o1(terms, reg).finding.result == Result.NEEDS_CHECK


def test_o1_trims_only_outer_whitespace_for_corporate_comparison(load_input):
    _, reg = _read_input(load_input("S11"))
    matching = ContractTerms(deposit=0, landlord=" 가상신탁 주식회사 ", field_lines={})
    different = ContractTerms(deposit=0, landlord="가상신탁주식회사", field_lines={})
    assert rule_o1(matching, reg).finding.result == Result.PASS
    assert rule_o1(different, reg).finding.result == Result.RISK


def test_missing_ownership_evidence_prevents_verdict(load_input):
    terms, reg = _read_input(load_input("S1"))
    incomplete = reg.model_copy(update={"sections": {"갑구": SectionState.INCOMPLETE}})
    assert rule_t1(incomplete).finding.result == Result.UNDETERMINED
    assert rule_o1(terms, incomplete).finding.result == Result.UNDETERMINED
    assert rule_o1(terms, reg.model_copy(update={"owner": None})).finding.result == Result.UNDETERMINED


def test_unverified_checklist_cannot_produce_pass(load_input, monkeypatch):
    criterion = get("MOLIT_CHECKLIST").model_copy(update={"verified": False})
    monkeypatch.setattr("rules.other.get", lambda _: criterion)
    terms, reg = _read_input(load_input("S1"))
    assert rule_t1(reg).finding.result != Result.PASS
    assert rule_o1(terms, reg).finding.result != Result.PASS


@pytest.mark.parametrize("scenario", [f"S{number}" for number in range(1, 12)])
def test_common_rules_always_require_checks(load_input, scenario):
    terms, reg = _read_input(load_input(scenario))
    d1 = rule_d1(terms, reg)
    p1 = rule_p1(terms)
    common = rule_c(terms)
    findings = [result.finding for result in (d1, p1, *common)]
    assert [finding.id for finding in findings] == ["D1", "P1", "C1", "C2", "C3", "C4"]
    assert all(finding.result == Result.NEEDS_CHECK and finding.ask_hints for finding in findings)
    assert len(d1.entries) == 1
    assert d1.finding.ledger_refs == (d1.entries[0].key,)
    assert d1.entries[0].value is None
    assert reg.viewed_at in d1.entries[0].source
    assert terms.balance_date.isoformat() in d1.entries[0].source
    assert p1.finding.criteria_refs == ("P1_PRIORITY_REPAYMENT",)
    assert all(not result.entries and not result.finding.ledger_refs for result in (p1, *common))


def test_d1_without_dates():
    terms = ContractTerms(deposit=0, field_lines={})
    reg = Registry(sections={}, rows=[], unread_lines=[])
    result = rule_d1(terms, reg)
    assert result.finding.result == Result.NEEDS_CHECK
    assert result.entries[0].source == "등기부 열람일시 미확인 · 계약 조건 잔금일 미확인"
