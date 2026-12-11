import pytest

from core.models import Result, SectionState
from core.purposes import is_cancellation
from intake.contract import split_input
from intake.registry import parse_registry
from pipeline import Analysis, analyze, section_response


_CANCELLATION = "2 1번근저당권설정등기말소 2022년3월2일 제20002호 2022년3월2일 해지"
_RESTORATION = "3 1번근저당권설정등기말소회복 2022년4월1일 제20003호 2022년3월30일 판결"


def _insert(text, before, *rows):
    assert before in text
    return text.replace(before, "\n".join((*rows, before)), 1)


def _analyze(text):
    analysis = analyze(text)
    assert isinstance(analysis, Analysis)
    return analysis


def _results(analysis):
    return {finding.rule: finding.result for finding in analysis.findings}


@pytest.mark.parametrize("kind", ["강제", "임의"])
def test_spaced_auction_purpose_reaches_h4(load_input, kind):
    row = (
        f"2 {kind} 경매개시결정 2025년8월1일 제30001호 "
        f"2025년7월30일 서울가상지방법원의 {kind}경매개시결정(2025타경1000) 채권자 박가상"
    )
    analysis = _analyze(_insert(load_input("S1"), "【 을 구 】", row))
    auction, = [row for row in analysis.reg.rows if row.rank == "2"]
    assert auction.purpose == f"{kind}경매개시결정"
    assert _results(analysis)["H4"] == Result.RISK
    assert "U1" not in _results(analysis)


def test_restoration_keeps_full_purpose_and_is_not_cancellation(load_input):
    analysis = _analyze(_insert(load_input("S2"), "-- 이 하 여 백 --", _CANCELLATION, _RESTORATION))
    restored, = [row for row in analysis.reg.rows if row.rank == "3"]
    assert restored.purpose == "1번근저당권설정등기말소회복"
    assert not is_cancellation(restored.purpose)


def test_restoration_reactivates_right_but_leaves_total_unconfirmed(load_input):
    analysis = _analyze(_insert(load_input("S2"), "-- 이 하 여 백 --", _CANCELLATION, _RESTORATION))
    mortgage, = [row for row in analysis.reg.rows if row.section == "을구" and row.rank == "1"]
    assert mortgage.cancelled_by is None
    assert mortgage.amount == 60_000_000
    # 회복된 6,000만 원이 확인된 소계에 들어가 보증금 1억5천과 합치면 H1 기준액을 넘는다.
    assert _results(analysis)["H1"] == Result.RISK
    assert _results(analysis)["H2"] == Result.UNDETERMINED
    assert _results(analysis)["U1"] == Result.NEEDS_CHECK
    assert "U1.row.을구.3" in analysis.key_to_ref
    assert "senior.gap.unruled" in analysis.key_to_ref
    ledger = {line.ref: line for line in analysis.ledger}
    assert ledger[analysis.key_to_ref["senior.total"]].value is None


def test_restoration_preserves_risk_from_an_independent_right(load_input):
    second_mortgage = "4 근저당권설정 2022년5월1일 제20004호 채권최고액 금150,000,000원"
    analysis = _analyze(_insert(
        load_input("S2"), "-- 이 하 여 백 --", _CANCELLATION, _RESTORATION, second_mortgage,
    ))
    assert _results(analysis)["H1"] == _results(analysis)["H2"] == Result.RISK
    ledger = {line.ref: line for line in analysis.ledger}
    # 회복된 권리는 유효하므로 확인된 소계에 들어간다 (ADR-042 A5).
    assert ledger[analysis.key_to_ref["senior.known"]].value == 210_000_000


def test_cancellation_without_restoration_still_excludes_right(load_input):
    analysis = _analyze(_insert(load_input("S2"), "-- 이 하 여 백 --", _CANCELLATION))
    mortgage, = [row for row in analysis.reg.rows if row.section == "을구" and row.rank == "1"]
    assert mortgage.cancelled_by == "2"
    assert _results(analysis)["H1"] == _results(analysis)["H2"] == Result.PASS


def test_cancellation_for_different_right_is_unread(load_input):
    cancellation = _CANCELLATION.replace("근저당권", "전세권")
    text = _insert(load_input("S2"), "-- 이 하 여 백 --", cancellation)
    analysis = _analyze(text)
    mortgage, = [row for row in analysis.reg.rows if row.section == "을구" and row.rank == "1"]
    assert mortgage.cancelled_by is None
    assert analysis.reg.unread_lines == [(text.splitlines().index(cancellation) + 1, cancellation)]
    assert analysis.reg.sections["을구"] == SectionState.INCOMPLETE
    assert analysis.status == "incomplete"
    assert all(_results(analysis)[rule] != Result.PASS for rule in ("H1", "H2"))


@pytest.mark.parametrize(("section", "rank", "purpose", "cancellation"), [
    ("을구", "1", "근저당권설정", "1번근저당권설정등기말소"),
    ("을구", "1", "근저당권설정", "1번근저당권변경등기말소"),
    ("갑구", "2", "가압류", "2번가압류등기말소"),
    ("갑구", "2", "소유권이전", "2번소유권이전등기말소"),
    ("갑구", "2", "환매특약", "2번환매특약등기말소"),
])
def test_existing_cancellation_purposes_still_link(load_input, section, rank, purpose, cancellation):
    text = load_input("S2")
    cancellation_row = f"3 {cancellation} 2023년1월5일 제30003호"
    if section == "갑구":
        text = _insert(
            text, "【 을 구 】", f"{rank} {purpose} 2022년1월3일 제10002호", cancellation_row,
        )
    else:
        text = _insert(text, "-- 이 하 여 백 --", cancellation_row)
    _, registry_lines = split_input(text)
    reg = parse_registry(registry_lines)
    target, = [row for row in reg.rows if row.section == section and row.rank == rank]
    assert target.purpose == purpose
    assert target.cancelled_by == "3"
    assert reg.sections[section] == SectionState.COMPLETE


def test_duplicate_rank_marks_all_source_lines_unread(load_input):
    duplicate = (
        "1 근저당권설정 2022년1월3일 제20009호 2022년1월3일 설정계약 "
        "채권최고액 금10,000,000원 근저당권자 가상은행"
    )
    text = _insert(load_input("S2"), "-- 이 하 여 백 --", duplicate)
    analysis = _analyze(text)
    expected = {
        line for line in text.split("주요 등기사항 요약", 1)[0].splitlines()
        if line.startswith(("1 근저당권설정", "2021년5월10일 설정계약", "채권최고액"))
    }
    assert {line for _, line in analysis.reg.unread_lines} == expected
    assert analysis.reg.sections["갑구"] == SectionState.COMPLETE
    assert analysis.reg.sections["을구"] == SectionState.INCOMPLETE
    assert analysis.status == "incomplete"
    assert all(_results(analysis)[rule] != Result.PASS for rule in ("H1", "H2"))


def test_duplicate_gapgu_rows_are_unread_and_split_holder_is_masked(load_input):
    text = _insert(
        load_input("S1"), "【 을 구 】",
        "2 환매특약 2022년1월3일 제10002호 권리자", "박가상",
        "2 예고등기 2022년1월4일 제10003호 권리자 이가상",
    )
    analysis = _analyze(text)
    assert analysis.status == "incomplete"
    assert _results(analysis)["H4"] == Result.UNDETERMINED
    md = section_response(text, "read", analysis.analysis_id, 1)["md"]
    assert "박OO" in md and "이OO" in md
    assert "박가상" not in md and "이가상" not in md


@pytest.mark.parametrize(("purpose", "label", "amount"), [
    ("근저당권설정", "원금", None),
    ("근저당권설정", "채권최고액", 60_000_000),
    ("전세권설정", "전세금", 60_000_000),
    ("주택임차권등기", "임차보증금", 60_000_000),
])
def test_eulgu_amount_requires_recognized_label(load_input, purpose, label, amount):
    text = load_input("S2").replace("근저당권설정", purpose, 1)
    text = text.replace("채권최고액 금60,000,000원", f"{label}   금60,000,000원", 1)
    analysis = _analyze(text)
    row, = [row for row in analysis.reg.rows if row.section == "을구"]
    assert row.amount == amount
    if amount is None:
        assert all(_results(analysis)[rule] == Result.UNDETERMINED for rule in ("H1", "H2"))
