import json

import pytest

from core import purposes
from pipeline import Analysis, analyze, lease_response, section_response


_AMENDMENT = "1-1 근저당권변경 2023년1월5일 제30001호 채권최고액 금10,000,000원"
_SECOND_MORTGAGE = (
    "2 근저당권설정 2023년1월5일 제30002호 "
    "채권최고액 금10,000,000원 근저당권자 가상은행"
)


def _append_rows(text, *rows):
    return text.replace("-- 이 하 여 백 --", "\n".join((*rows, "-- 이 하 여 백 --")), 1)


def _analyze(text):
    analysis = analyze(text)
    assert isinstance(analysis, Analysis)
    ledger = {line.ref: line for line in analysis.ledger}
    return analysis, {key: ledger[ref] for key, ref in analysis.key_to_ref.items()}


def _results(analysis):
    return tuple(finding.result.value for finding in analysis.findings if finding.rule in ("H1", "H2"))


@pytest.mark.parametrize(
    ("purpose", "cancel", "base", "amendment", "known"),
    [
        ("근저당권설정", False, True, False, True),
        ("전세권설정", False, True, False, True),
        ("임차권등기", False, True, False, True),
        ("주택임차권", False, True, False, True),
        ("근저당권변경", False, False, True, True),
        ("1번근저당권이전", False, False, True, True),
        ("전세권경정", False, False, True, True),
        ("1번근저당권변경등기말소", True, False, False, True),
        ("저당권설정", False, False, False, False),
        ("지상권변경", False, False, False, False),
    ],
)
def test_purpose_classification(purpose, cancel, base, amendment, known):
    assert purposes.is_cancellation(purpose) is cancel
    assert purposes.is_senior_base(purpose) is base
    assert purposes.is_senior_amendment(purpose) is amendment
    assert purposes.is_known_eulgu(purpose) is known


@pytest.mark.parametrize(("row", "rank"), [
    (_AMENDMENT, "1-1"),
    ("2 1번근저당권이전 2023년1월5일 제30001호", "2"),
])
def test_amended_right_and_amendment_amount_are_excluded(load_input, row, rank):
    raw = _append_rows(load_input("S2"), row)
    analysis, ledger = _analyze(raw)
    assert ledger["senior.total"].value is None
    assert "senior.known" not in ledger
    assert _results(analysis) == ("판정 불가", "판정 불가")
    entry = ledger[f"senior.row.을구.{rank}"]
    assert entry.value is None
    assert entry.item == "변경 기재가 있는 선순위 권리"
    assert entry.formula == "변경 후 금액 확인 필요"
    assert "을구 1 근저당권설정" in entry.source
    assert f"을구 {rank} {row.split()[1]}" in entry.source
    gap = ledger["senior.gap.amendment"]
    assert gap.value is None
    assert all(gap.ref in finding.ledger_refs for finding in analysis.findings if finding.rule in ("H1", "H2"))

    response = lease_response(raw)
    assert "7,000만" not in json.dumps(response, ensure_ascii=False)
    assert "을구 권리에 변경 기재가 있어요" in response["report_md"]["cards"]
    requests = section_response(raw, "requests", response["analysis_id"], 1)["md"]
    assert "변경 후 권리 금액 확인" in requests
    assert "변경 등기를 반영한 을구 권리 금액을 임대인·중개사에게 확인" in requests


@pytest.mark.parametrize("with_subentry", [False, True])
def test_unruled_right_prevents_pass(load_input, with_subentry):
    raw = load_input("S2").replace("근저당권설정", "저당권설정")
    if with_subentry:
        raw = _append_rows(raw, "1-1 저당권변경 2023년1월5일 제30001호")
    analysis, ledger = _analyze(raw)
    assert _results(analysis) == ("판정 불가", "판정 불가")
    assert ledger["senior.total"].value is None
    source = ledger["senior.gap.unruled"].source
    assert "을구 1 저당권설정" in source
    if with_subentry:
        assert "을구 1-1 저당권변경" in source
    assert "을구에 규칙이 다루지 않는 권리가 있어요" in lease_response(raw)["report_md"]["cards"]


def test_two_independent_mortgages_are_added(load_input):
    raw = _append_rows(load_input("S2"), _SECOND_MORTGAGE)
    analysis, ledger = _analyze(raw)
    assert ledger["senior.total"].value == 70_000_000
    assert _results(analysis) == ("위험", "통과")


def test_cancelled_amendment_does_not_exclude_base_right(load_input):
    raw = _append_rows(
        load_input("S2"), _AMENDMENT,
        "2 1-1번근저당권변경등기말소 2023년1월6일 제30002호",
    )
    analysis, ledger = _analyze(raw)
    assert ledger["senior.total"].value == 60_000_000
    assert "senior.gap.amendment" not in ledger
    assert _results(analysis) == ("위험", "통과")


def test_known_subtotal_can_still_establish_risk(load_input):
    raw = _append_rows(
        load_input("S2"), _AMENDMENT,
        _SECOND_MORTGAGE.replace("금10,000,000원", "금190,000,000원"),
    )
    analysis, ledger = _analyze(raw)
    assert ledger["senior.known"].value == 190_000_000
    assert ledger["senior.total"].value is None
    assert _results(analysis) == ("위험", "위험")
    assert analysis.adjustment is None
    assert analysis.band is None


def test_amended_base_with_unread_amount_reports_both_gaps(load_input):
    raw = load_input("S2").replace("금60,000,000원", "")
    analysis, ledger = _analyze(_append_rows(raw, _AMENDMENT))
    assert _results(analysis) == ("판정 불가", "판정 불가")
    assert "senior.gap.eulgu" in ledger
    assert "senior.gap.amendment" in ledger


def test_all_senior_gaps_and_missing_price_are_shown(load_input):
    raw = load_input("S2").replace("주택가격: 공동주택가격 1억5천\n", "")
    raw = _append_rows(
        raw, _AMENDMENT, _SECOND_MORTGAGE.replace(" 금10,000,000원", ""),
        "3 지상권설정 2023년1월5일 제30003호 지상권자 가상전력",
    )
    analysis, ledger = _analyze(raw)
    gap_refs = {ledger[f"senior.gap.{cause}"].ref for cause in ("eulgu", "amendment", "unruled")}
    assert all(gap_refs <= set(finding.ledger_refs) for finding in analysis.findings if finding.rule in ("H1", "H2"))
    gap_request, = [row for row in analysis.requests if row.finding_ids == ("H1", "H2")]
    assert gap_request.to == "본인"
    assert gap_request.what == "주택가격과 을구 전체를 넣어 다시 점검 · 변경 후 권리 금액 · 을구 권리 내용 확인"
    assert gap_request.check.endswith("규칙이 다루지 않는 을구 권리의 내용과 금액을 임대인·중개사에게 확인")
    cards = lease_response(raw)["report_md"]["cards"]
    assert ("계약 조건에 주택가격이 없어요 · 을구를 다 읽지 못했어요 · "
            "을구 권리에 변경 기재가 있어요 · 을구에 규칙이 다루지 않는 권리가 있어요") in cards
