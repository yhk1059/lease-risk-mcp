import pytest

from core.agreements import OFFICIAL_CLAUSES
from core.models import ContractTerms
from intake.contract import parse_contract, split_input
from intake.registry import parse_registry
from ledger.builder import build_ledger, refs_for
from render.agreements import build_agreements
from render.requests import build_requests
from rules.hug import house_price, rule_h1, rule_h2, rule_h3, rule_h4, senior_sum
from rules.other import rule_c, rule_d1, rule_o1, rule_p1, rule_t1


def _build(text):
    parts = split_input(text)
    assert isinstance(parts, tuple)
    contract, registry = parts
    terms = parse_contract(contract)
    assert isinstance(terms, ContractTerms)
    reg = parse_registry(registry)
    price, senior = house_price(terms), senior_sum(reg)
    outputs = (
        price, senior, rule_h1(terms, reg, price, senior),
        rule_h2(terms, reg, price, senior), rule_h3(terms), rule_h4(reg),
        rule_t1(reg), rule_o1(terms, reg), rule_d1(terms, reg), rule_p1(terms),
        *rule_c(terms),
    )
    _, refs = build_ledger([entry for output in outputs for entry in output.entries])
    findings = [output.finding for output in outputs if output.finding is not None]
    return (
        build_requests(findings, refs, reg),
        build_agreements(findings, terms, reg, refs),
        reg,
        refs,
        {finding.id: finding for finding in findings},
    )


@pytest.mark.parametrize(
    ("scenario", "house_rules", "agreement_rules"),
    [
        ("S1", [], ["D1"]),
        ("S2", ["H1"], ["H1", "D1"]),
        ("S3", ["H4"], ["H4", "D1"]),
        ("S4", ["T1", "O1"], ["T1", "D1"]),
        ("S5", [], ["D1"]),
        ("S7", ["O1"], ["O1", "D1"]),
        ("S9", ["H1", "H2"], ["D1"]),
        ("S10", [], ["D1"]),
        ("S11", ["H1", "T1", "O1"], ["H1", "T1", "O1", "D1"]),
    ],
)
def test_scenario_rows_and_agreements_are_deterministic(load_input, scenario, house_rules, agreement_rules):
    raw = load_input(scenario)
    runs = [_build(raw) for _ in range(3)]
    assert runs[0][:2] == runs[1][:2] == runs[2][:2]
    requests, agreements, _, refs, findings = runs[0]
    house = [row for row in requests if row.group == "이 집의 등기부 때문에"]
    assert [row.finding_ids for row in house] == [(rule,) for rule in house_rules]
    assert [row.id for row in requests] == [f"R{i}" for i in range(1, len(requests) + 1)]
    assert [condition.id for condition in agreements] == [
        f"A{i}" for i in range(1, len(agreements) + 1)
    ]
    assert [condition.finding_ids for condition in agreements] == [
        (rule,) for rule in agreement_rules
    ]
    for row in requests:
        keys = dict.fromkeys(key for fid in row.finding_ids for key in findings[fid].ledger_refs)
        assert row.ledger_refs == refs_for(keys, refs)
    official = agreements[-1]
    assert official.official_clause_id == "MOJ_2022_SECURITY_BAN"
    assert official.official_clause_text is None and official.needs_official_check
    assert official.condition_md.endswith("(공식 원문 확인 필요)")


def test_request_basis_and_common_order(load_input):
    requests, _, _, _, _ = _build(load_input("S1"))
    consent, duty, broker, occupants, building, priority, reread = requests
    assert [row.to for row in requests] == ["임대인", "임대인", "중개사", "임대인", "중개사", "본인", "본인"]
    assert consent.finding_ids == ("C1", "C3")
    assert consent.basis_kind == "법이 정한 동의 경로"
    assert consent.basis_ref == "주택임대차보호법 제3조의6 제4항·제3조의7 단서"
    assert (duty.when, duty.to, duty.finding_ids) == ("계약 시", "임대인", ("C1", "C3"))
    assert duty.basis_kind == "법정 의무"
    assert duty.basis_ref == "주택임대차보호법 제3조의7"
    assert "납세증명서" in duty.what
    assert broker.basis_kind == "법정 의무"
    assert broker.basis_ref == "공인중개사법 제25조"
    assert "중개가 완성되기 전" in broker.check
    assert all(row.when != "계약 전" for row in requests if row.basis_kind == "법정 의무")
    assert [row.finding_ids for row in (occupants, building, priority, reread)] == [
        ("C2",), ("C4",), ("P1",), ("D1",)
    ]
    assert priority.basis_kind == "근거 확인 필요"
    assert reread.when == "잔금 전"


def test_requests_include_only_related_original_rows(load_input):
    requests, agreements, reg, refs, _ = _build(load_input("S11"))
    owner = next(row for row in reg.rows if row.holder == reg.owner)
    mortgage = next(row for row in reg.rows if row.section == "을구")
    assert [row.source_lines for row in requests[:3]] == [(mortgage.raw,), (owner.raw,), (owner.raw,)]
    assert "을구 1번 근저당" in agreements[0].condition_md
    assert agreements[0].required_refs == (refs["senior.row.을구.1"],)
    assert f"{{{agreements[0].required_refs[0]}}}" in agreements[0].condition_md
    assert "계약을 해제" in agreements[0].condition_md and "보증금 전액" in agreements[0].condition_md
    assert "수탁자의 임대 동의서" in agreements[1].condition_md
    assert "계약 권한" in agreements[2].condition_md


def test_missing_registry_section_requests_input_from_tenant(load_input):
    requests, _, _, _, _ = _build(load_input("S9"))
    for row in requests[:2]:
        assert row.to == "본인"
        assert "을구" in row.what
        assert row.basis_kind == "근거 확인 필요"
        assert not row.source_lines


def test_h4_targets_only_the_restriction(load_input):
    requests, agreements, reg, _, _ = _build(load_input("S3"))
    restriction = next(row for row in reg.rows if row.purpose == "가압류")
    assert requests[0].source_lines == (restriction.raw,)
    assert "갑구 2번 가압류" in agreements[0].condition_md


def test_no_balance_date_means_no_security_ban(load_input):
    raw = load_input("S2").replace("잔금일: 2027-01-15\n", "")
    _, agreements, _, _, _ = _build(raw)
    assert [condition.finding_ids for condition in agreements] == [("H1",)]
    assert OFFICIAL_CLAUSES["MOJ_2022_SECURITY_BAN"].text is None


def test_h1_risk_without_mortgage_uses_actual_contract_issue(load_input):
    raw = load_input("S1").replace("보증금: 2억", "보증금: 3억")
    requests, agreements, _, _, _ = _build(raw)
    assert requests[0].finding_ids == ("H1",)
    assert "근저당" not in requests[0].what + agreements[0].condition_md
    assert "보증금 조정" in agreements[0].condition_md


def test_cancelled_mortgage_is_not_a_request_or_agreement_target(load_input):
    raw = load_input("S5").replace("보증금: 2억", "보증금: 3억")
    requests, agreements, _, _, _ = _build(raw)
    assert not requests[0].source_lines
    assert "근저당" not in requests[0].what + agreements[0].condition_md


def test_h1_agreement_includes_all_active_mortgages(load_input):
    raw = load_input("S2").replace(
        "채권최고액 금60,000,000원 근저당권자 가상은행\n--",
        "채권최고액 금60,000,000원 근저당권자 가상은행\n"
        "2 근저당권설정 2022년1월5일 제40001호 채권최고액 금80,000,000원 근저당권자 가상은행\n--",
        1,
    )
    requests, agreements, _, refs, _ = _build(raw)
    assert [row.finding_ids for row in requests[:2]] == [("H1",), ("H2",)]
    assert len(requests[1].source_lines) == 2
    assert agreements[0].required_refs == (refs["senior.row.을구.1"], refs["senior.row.을구.2"])
    for ref in agreements[0].required_refs:
        assert f"{{{ref}}}" in agreements[0].condition_md


@pytest.mark.parametrize(("deposit", "basis_kind"), [("6억", "근거 확인 필요"), ("8억", "공식 권고")])
def test_h3_request_follows_h2_and_precedes_h4(load_input, deposit, basis_kind):
    raw = load_input("S3").replace("보증금: 2억", f"보증금: {deposit}").replace(
        "기록사항 없음",
        "1 근저당권설정 2021년5월10일 제20001호 채권최고액 금200,000,000원 근저당권자 가상은행",
        1,
    )
    requests, agreements, _, _, _ = _build(raw)
    assert [row.finding_ids for row in requests[:4]] == [("H1",), ("H2",), ("H3",), ("H4",)]
    assert requests[2].basis_kind == basis_kind
    assert [condition.finding_ids for condition in agreements] == [("H1",), ("H4",), ("D1",)]


@pytest.mark.parametrize("scenario", ["S4", "S11"])
def test_trust_agreement_requires_trust_row_ref(load_input, scenario):
    _, agreements, _, refs, _ = _build(load_input(scenario))
    (trust,) = [agreement for agreement in agreements if agreement.finding_ids == ("T1",)]
    ref = refs["T1.row.갑구.2"]
    assert trust.required_refs == (ref,)
    assert f"{{{ref}}}" in trust.condition_md
