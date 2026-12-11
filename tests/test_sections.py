import pytest

from core.models import ContractTerms
from intake.contract import parse_contract, split_input
from intake.registry import fill_from_registry, parse_registry
from ledger.builder import build_ledger, refs_for
from render.requests import build_requests
from pipeline import Analysis, analyze
from render.sections import _summary, render_sections, summary_entries
from rules.hug import (
    deposit_adjustment, house_price, ref_band, rule_h1, rule_h2, rule_h3, rule_h4, senior_sum,
)
from rules.other import rule_c, rule_d1, rule_o1, rule_p1, rule_t1


@pytest.mark.parametrize(
    ("scenario", "has_u1", "risk_count", "status"),
    [
        ("S1", False, 0, "확인한 HUG 항목 통과 · 추가 확인 필요(건물·대지 소유, 위반건축물 등)"),
        ("S1", True, 0, "확인한 HUG 항목 통과 · 추가 확인 필요(건물·대지 소유, 위반건축물 등)"
         " · 규칙이 다루지 않는 등기 기재 있음"),
        ("S2", False, 1, "확인한 HUG 항목 중 미충족 있음"),
        ("S2", True, 1, "확인한 HUG 항목 중 미충족 있음 · 규칙이 다루지 않는 등기 기재 있음"),
    ],
)
def test_summary_with_and_without_unruled_entries(load_input, scenario, has_u1, risk_count, status):
    raw = load_input(scenario)
    if has_u1:
        raw = raw.replace("【 을 구 】", "2 환매특약 2021년1월5일 제10002호 권리자 이가상\n【 을 구 】", 1)
    analysis = analyze(raw)
    assert isinstance(analysis, Analysis)
    assert _summary(analysis.reg, analysis.findings, analysis.ledger).startswith(
        f"위험 {risk_count}개 · 확인 필요 {7 if has_u1 else 6}개 · {status} · 읽지 못한 줄 0개"
    )


def _render(text):
    parts = split_input(text)
    assert isinstance(parts, tuple)
    contract, registry = parts
    reg = parse_registry(registry)
    terms = parse_contract(contract)
    assert isinstance(terms, ContractTerms)
    terms = fill_from_registry(terms, reg)
    assert isinstance(terms, ContractTerms)

    price, senior = house_price(terms), senior_sum(reg)
    h1 = rule_h1(terms, reg, price, senior)
    adjustment = deposit_adjustment(h1, reg, terms)
    band = ref_band(terms, price, senior)
    outputs = (
        price, senior, h1, rule_h2(terms, reg, price, senior), rule_h3(terms), rule_h4(reg),
        rule_t1(reg), rule_o1(terms, reg), rule_d1(terms, reg), rule_p1(terms), *rule_c(terms),
        adjustment, band,
    )
    entries = [entry for output in outputs for entry in output.entries]
    findings = [output.finding for output in outputs if output.finding is not None]
    ledger, refs = build_ledger([*entries, *summary_entries(findings, reg)])
    requests = build_requests(findings, refs, reg)
    resolved = [
        finding.model_copy(update={"ledger_refs": refs_for(finding.ledger_refs, refs)})
        for finding in findings
    ]
    by_ref = {line.ref: line for line in ledger}
    return render_sections(
        terms, reg, resolved, ledger, requests,
        by_ref[refs["H1.adjustment"]] if "H1.adjustment" in refs else None,
        by_ref[refs["ref.band"]] if "ref.band" in refs else None,
    ), refs


@pytest.mark.parametrize(
    ("scenario", "summary", "risk_count", "check_count", "undetermined_count", "hug_pass_count"),
    [
        ("S1", "확인한 HUG 항목 통과 · 추가 확인 필요", 0, 6, 0, 4),
        ("S2", "확인한 HUG 항목 중 미충족 있음", 1, 6, 0, 3),
        ("S9", "점검 미완료", 0, 6, 2, 2),
        ("S11", "확인한 HUG 항목 중 미충족 있음", 2, 7, 0, 3),
    ],
)
def test_sections_for_scenarios(
    load_input, scenario, summary, risk_count, check_count, undetermined_count, hug_pass_count,
):
    text = load_input(scenario)
    runs = [_render(text) for _ in range(3)]
    assert runs[0] == runs[1] == runs[2]
    sections, refs = runs[0]
    headings = {
        "requests": "## 받아야 할 것",
        "verdict": "## 판정 결과",
        "ledger": "## 근거 원장",
        "read": "## 읽은 입력",
        "notice": "## 안내",
    }
    assert list(sections) == list(headings)
    for key, heading in headings.items():
        assert sections[key].startswith(heading + "\n")
        assert "<br>" not in sections[key]
    requests, verdict, ledger, read, notice = sections.values()
    assert f"위험 {risk_count}개 · 확인 필요 {check_count}개 · {summary}" in requests
    assert "읽지 못한 줄 0개" in requests
    assert "절)" not in requests
    for key, label, count in (
        ("summary.risk", "위험 건수", risk_count),
        ("summary.check", "확인 필요 건수", check_count),
        ("summary.unread", "읽지 못한 줄 수", 0),
    ):
        assert refs[key] in requests.splitlines()[2]
        assert f"| {refs[key]} | {label} |" in ledger
        assert f"| {count}개 |" in next(line for line in ledger.splitlines() if f"| {refs[key]} |" in line)
    assert ledger.splitlines()[-2:] == [
        f"| {refs[key]} | {label} | 건수 집계 | {count}개 | — | — | 판정 결과 |"
        for key, label, count in (
            ("summary.undetermined", "판정 불가 건수", undetermined_count),
            ("summary.hug_pass", "HUG 통과 건수", hug_pass_count),
        )
    ]

    assert "모든 집 공통" in requests
    assert "HUG 전세보증금반환보증 상품개요" in verdict
    assert "2026-12-09" in verdict
    assert "법률 자문이 아님" in notice and "안전하다고 판정하지 않음" in notice
    assert "검증된 기준" in notice and "미확인 기준" in notice
    assert "P1_PRIORITY_REPAYMENT" in notice
    assert "2027-01-15" in read and "열람일시" in read and "소유권보존" in read
    assert "판정하지 않음" not in verdict
    assert "HUG 보증 요건 충족" not in "\n".join(sections.values())

    if scenario == "S1":
        assert "### 이 집의 등기부 때문에\n\n해당 없음" in requests
        assert "권리 없음 명시" in read
        assert "80% 이하 (71.5%)" in verdict and "71.5%" in ledger
    if scenario in ("S2", "S11"):
        assert "1억 2,900만 원" in verdict and "129,000,000원" in ledger
        assert "2,100만 원" in verdict and "21,000,000원" in ledger
        assert " / H1만 본 가정이며 다른 항목의 결과는 바뀌지 않음" in verdict
        assert "6,000만 원" in requests and "60,000,000원" not in requests
        assert refs["senior.row.을구.1"] in requests
        assert verdict.index("보증금 조정액") < verdict.index("| H2 |")
    else:
        assert "보증금 조정액" not in verdict
    if scenario == "S9":
        assert "| 을구 | 누락·해석 불가 |" in read
        assert "| H1 | 판정 불가 |" in verdict
    if scenario == "S11":
        joined = "\n".join(sections.values())
        assert "김가상" not in joined and "박가상" not in joined
        assert "김OO" in joined and "박OO" in joined
        assert "가상신탁 주식회사" in read


def test_unread_line_and_existing_risk_are_both_shown(load_input):
    unread = "미확인 | 가상 기재 김가상 000000-1234567"
    text = load_input("S2").replace(
        "순위번호 등기목적 접수 등기원인 권리자 및 기타사항\n1 소유권보존",
        f"순위번호 등기목적 접수 등기원인 권리자 및 기타사항\n{unread}\n1 소유권보존",
    )
    sections, refs = _render(text)
    line = text.splitlines().index(unread) + 1
    assert "확인한 HUG 항목 중 미충족 있음" in sections["requests"]
    assert "점검 미완료" in sections["requests"]
    assert "읽지 못한 줄 1개" in sections["requests"]
    assert refs["summary.unread"] in sections["requests"]
    assert f"| {line} | 미확인 \\| 가상 기재 김OO 000000-******* |" in sections["read"]


def test_cancelled_right_and_nonpositive_limit(load_input):
    cancelled, _ = _render(load_input("S5"))
    assert "말소됨(을구 2번)" in cancelled["read"]
    assert "제외됨" in cancelled["ledger"]

    high_debt = load_input("S2").replace("60,000,000원", "189,000,000원")
    sections, refs = _render(high_debt)
    assert "보증금 조정만으로는 H1을 맞출 수 없음" in sections["verdict"]
    assert refs["H1.adjustment"] in sections["verdict"]
    assert "보증금 조정액" not in sections["verdict"]


def test_price_missing_summary_follows_hug_undetermined(load_input):
    text = load_input("S1").replace("주택가격: 공동주택가격 2억\n", "")
    sections, _ = _render(text)
    assert "확인한 HUG 항목 중 판정 불가 있음" in sections["requests"]
    assert "계약 조건에 주택가격 없음" in sections["ledger"]
