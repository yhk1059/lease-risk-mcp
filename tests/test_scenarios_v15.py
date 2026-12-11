import pytest

from pipeline import Analysis, analyze, lease_response, section_response
from test_server import compact
from test_signal_rules import _SHARED, _TENANCY


def _report(text):
    lease = lease_response(text)
    assert not lease["overflow"]
    assert len(compact(lease)) <= 3000
    return lease


def test_tenancy_reaches_report_requests_and_ledger(load_input):
    text = "자세히\n" + load_input("S1").replace("기록사항 없음", _TENANCY, 1)
    lease = _report(text)
    report = lease["report_md"]
    assert report["headline"].startswith("판정하지 못한 항목이 있어요.")
    assert "HUG 통과 2개(H3·H4)" in report["headline"]
    assert "### 판정 불가 · 보증금과 빚을 보증 기준에 대조하지 못했어요 (H1·H2)\n을구에 임차권등기가 있어요" in report["cards"]
    assert "### 확인 필요 · 을구에 임차권등기가 있어요 (L1)\n을구 1 주택임차권" in report["cards"]
    assert "→ 중개사에게 반환·말소 여부 확인" in report["cards"]
    assert "2억 5,000만" not in report["cards"]
    assert "- 임차권등기 보증금 확인" in report["todo"]

    analysis = analyze(text)
    assert isinstance(analysis, Analysis)
    row, = (row for row in analysis.requests if row.finding_ids == ("L1",))
    assert row.source_lines == (_TENANCY,)
    assert row.ledger_refs == (analysis.key_to_ref["L1.row.을구.1"],)
    assert not any("L1" in agreement.finding_ids for agreement in analysis.agreements)
    details = section_response(text, "requests", lease["analysis_id"], 1)["md"]
    assert " · 임차권등기 있음 · 읽지 못한 줄" in details
    assert "| 중개사 | 임차권등기의 보증금 반환·말소 여부와 겹치는 임차 부분 설명 |" in details
    assert "법정 의무 · 공인중개사법 제25조" in details
    assert "소액임차인 최우선변제를 받지 못함(주택임대차보호법 제3조의3) 확인" in details


def test_shared_ownership_requests_authority_and_masks_source_names(load_input):
    text = "자세히\n" + load_input("S1").replace(
        "1 소유권보존 2020년3월25일 제10001호 소유자 김가상 000000-*******", _SHARED, 1,
    )
    lease = _report(text)
    report = lease["report_md"]
    assert report["headline"].startswith("송금 전에 확인할 등기 기재가 있어요.")
    assert "### 확인 필요 · 집주인이 여러 명이에요(공유) (O2)\n갑구 1 소유권보존" in report["cards"]
    assert "→ 임대인에게 공유자 과반 동의서 받기" in report["cards"]
    assert "(O1)" not in report["cards"]

    analysis = analyze(text)
    assert isinstance(analysis, Analysis)
    assert [item.result.value for item in analysis.findings if item.rule == "O1"] == ["확인 필요"]
    assert not any(row.finding_ids == ("O1",) for row in analysis.requests)
    row, = (row for row in analysis.requests if row.finding_ids == ("O2",))
    assert row.source_lines == (_SHARED,)
    assert row.ledger_refs == (analysis.key_to_ref["O2.row.갑구.1"],)
    assert not any("O2" in agreement.finding_ids for agreement in analysis.agreements)
    details = section_response(text, "requests", lease["analysis_id"], 1)["md"]
    assert " · 공유 주택 · 읽지 못한 줄" in details
    assert "| 임대인 | 공유자 지분 과반의 임대 동의서와 계약 상대의 위임장 |" in details
    assert "법령 요건 · 민법 제265조" in details
    assert "공유자별 지분과 동의한 지분의 합이 절반을 넘는지, 대리 서명이면 위임 범위 확인" in details
    assert "지분 2분의 1 이OO" in details
    assert "이가상" not in details and "김가상" not in details


@pytest.mark.parametrize("kind", ["강제", "임의"])
def test_spaced_auction_reaches_risk_card(load_input, kind):
    text = load_input("S1").replace(
        "【 을 구 】",
        f"2 {kind} 경매개시결정 2025년8월1일 제30001호 채권자 박가상\n【 을 구 】",
        1,
    )
    report = _report(text)["report_md"]
    assert report["headline"].startswith("계약금 보내기 전에 멈추세요.")
    assert "### 위험 · 갑구에 권리침해 기재가 있어요 (H4)" in report["cards"]
    assert "갑구에 남아 있는 권리침해 기재 (경매개시결정)" in report["cards"]


def test_name_change_preserves_original_headline(load_input):
    original = load_input("S1")
    text = original.replace(
        "【 을 구 】", "1-1 등기명의인표시변경 2023년5월1일 제10003호 전거\n【 을 구 】", 1,
    )
    lease = _report(text)
    assert lease["report_md"]["headline"] == lease_response(original)["report_md"]["headline"]
    assert all(item["id"] != "U1" for item in lease["findings"])
