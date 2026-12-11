import pytest

from core import purposes
from core.models import Result
from pipeline import Analysis, analyze, lease_response, suggestion_response
from test_server import compact


_REPURCHASE = "환매특약 2021년1월5일 제10002호 권리자 이가상"
_SURFACE_RIGHT = "1 지상권설정 2021년2월1일 제10003호 지상권자 가상전력"


@pytest.mark.parametrize(("purpose", "raw", "expected"), [
    ("소유권보존", "", True),
    ("소유권이전", "등기원인 신탁", True),
    ("신탁", "", True),
    ("등기명의인표시변경", "등기원인 신탁", True),
    ("가압류", "", True),
    ("소유권이전청구권가등기", "", True),
    ("2번가압류등기말소", "", True),
    ("환매특약", "", False),
    ("등기명의인표시변경", "", False),
])
def test_gapgu_purpose_classification(purpose, raw, expected):
    assert purposes.is_known_gapgu(purpose, raw) is expected


@pytest.fixture
def unruled_s1(load_input):
    return load_input("S1").replace(
        "【 을 구 】", f"2 {_REPURCHASE}\n【 을 구 】", 1,
    ).replace("기록사항 없음", _SURFACE_RIGHT, 1)


def test_unruled_entries_link_cards_requests_and_ledger(unruled_s1):
    analysis = analyze(unruled_s1)
    assert isinstance(analysis, Analysis)
    findings = {finding.rule: finding for finding in analysis.findings}
    u1 = findings["U1"]
    assert u1.result == Result.NEEDS_CHECK
    assert u1.criteria_refs == ("MOLIT_CHECKLIST",)
    assert all(findings[rule].result == Result.UNDETERMINED for rule in ("H1", "H2"))

    request, = [row for row in analysis.requests if row.finding_ids == ("U1",)]
    assert (request.when, request.to, request.basis_kind, request.basis_ref) == (
        "계약 전", "중개사", "법정 의무", "공인중개사법 제25조",
    )
    expected = [
        ("갑구", "2", "환매특약", f"2 {_REPURCHASE}"),
        ("을구", "1", "지상권설정", _SURFACE_RIGHT),
    ]
    ledger = {line.ref: line for line in analysis.ledger}
    assert request.ledger_refs == u1.ledger_refs == tuple(
        analysis.key_to_ref[f"U1.row.{section}.{rank}"] for section, rank, _, _ in expected
    )
    assert request.source_lines == tuple(raw for _, _, _, raw in expected)
    for ref, (section, rank, purpose, raw) in zip(u1.ledger_refs, expected, strict=True):
        line = ledger[ref]
        assert (line.item, line.value, line.source) == (purpose, None, f"{section} {rank} · {raw}")

    lease = lease_response(unruled_s1)
    cards = lease["report_md"]["cards"]
    assert "규칙이 다루지 않는 등기 기재가 있어요" in cards
    assert "갑구 2 환매특약 · 을구 1 지상권설정" in cards
    assert "이가상" not in cards and "가상전력" not in cards
    assert not lease["overflow"] and len(compact(lease)) <= 3000


def test_unruled_card_appears_with_risk_cards(load_input):
    raw = load_input("S11").replace("【 을 구 】", f"3 {_REPURCHASE}\n【 을 구 】", 1)
    lease = lease_response(raw)
    cards = lease["report_md"]["cards"]
    assert all(card in cards for card in ("(H1)", "(O1·T1)", "(U1)", "갑구 3 환매특약"))
    assert not lease["overflow"] and len(compact(lease)) <= 3000
    analysis = analyze(raw)
    assert isinstance(analysis, Analysis)
    assert [row.finding_ids for row in analysis.requests[:4]] == [
        ("H1",), ("T1",), ("O1",), ("U1",),
    ]


@pytest.mark.parametrize("scenario", [f"S{number}" for number in range(1, 12)])
def test_original_scenarios_have_no_u1(load_input, scenario):
    analysis = analyze(load_input(scenario))
    assert isinstance(analysis, Analysis)
    assert all(finding.rule != "U1" for finding in analysis.findings)


def test_u1_keeps_read_entries_from_incomplete_sections(unruled_s1):
    raw = unruled_s1.replace("1 소유권보존", "가상 미인식 줄\n1 소유권보존", 1)
    lease = lease_response(raw)
    assert lease["status"] == "incomplete"
    assert "갑구 2 환매특약 · 을구 1 지상권설정" in lease["report_md"]["cards"]


def test_u1_excludes_cancelled_entries_and_senior_subentries(load_input):
    raw = load_input("S2").replace(
        "【 을 구 】",
        f"2 {_REPURCHASE}\n3 2번환매특약등기말소 2023년1월5일 제30002호\n【 을 구 】", 1,
    ).replace(
        "-- 이 하 여 백 --",
        "1-1 채권최고액변경 2023년1월5일 제30001호 채권최고액 금10,000,000원\n-- 이 하 여 백 --",
        1,
    )
    analysis = analyze(raw)
    assert isinstance(analysis, Analysis)
    assert "senior.gap.amendment" in analysis.key_to_ref
    assert all(finding.rule != "U1" for finding in analysis.findings)


def test_suggestion_requires_broker_question_for_u1(unruled_s1):
    lease = lease_response(unruled_s1)
    u1_request = next(row for row in lease["requests"] if "규칙이 다루지 않는" in row["what"])

    def check(include_u1):
        draft = []
        for recipient in ("임대인", "중개사"):
            draft.append(f"### {recipient}에게")
            draft.extend(
                f"{row['what']}을 확인해 주실 수 있을까요? [{row['id']}]"
                for row in lease["requests"]
                if row["to"] == recipient and (include_u1 or row != u1_request)
            )
        draft.append("### 특약에 넣을 문장")
        draft.extend(f"[{row['id']}] {row['condition_md']}" for row in lease["agreements"])
        return suggestion_response("\n".join(draft), unruled_s1, lease["analysis_id"])

    rejected = check(False)
    assert not rejected["ok"]
    violation, = rejected["violations"]
    assert violation["kind"] == "request_without_question"
    assert u1_request["id"] in violation["detail"]
    assert check(True)["ok"]
