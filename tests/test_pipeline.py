import pytest

from core.models import FormatError
from core.normalize import analysis_id
from pipeline import Analysis, analyze


@pytest.mark.parametrize("scenario", ["S1", "S2", "S3", "S4", "S5", "S7", "S9", "S10", "S11"])
def test_analyze_repeats_the_same_results(load_input, scenario):
    text = load_input(scenario)
    first, second, third = [analyze(text) for _ in range(3)]
    assert isinstance(first, Analysis)
    assert first == second == third
    assert first.analysis_id == analysis_id(text)
    assert first.status == ("incomplete" if scenario == "S9" else "ok")
    ledger_refs = {line.ref for line in first.ledger}
    assert all(set(finding.ledger_refs) <= ledger_refs for finding in first.findings)
    assert all(row["ref"] in ledger_refs for row in first.refs)


@pytest.mark.parametrize("scenario", ["S1", "S11"])
def test_analyze_selects_model_refs_in_ledger_order(load_input, scenario):
    result = analyze(load_input(scenario))
    assert isinstance(result, Analysis)
    items = {
        "보증금", "HUG 산정 주택가격", "H1 기준액", "선순위채권 합계", "보증금 + 선순위채권",
    }
    if scenario == "S11":
        items.add("보증금 조정액(가정)")
    assert {row["item"] for row in result.refs} == items
    assert result.refs == [
        {"ref": line.ref, "item": line.item} for line in result.ledger if line.item in items
    ]


def test_analyze_detail_mode_preserves_results_and_original_line_numbers(load_input):
    text = load_input("S11")
    basic = analyze(text)
    detailed = analyze("\ufeff" + ("자세히\n" + text).replace("\n", "\r\n"))
    assert isinstance(basic, Analysis)
    assert isinstance(detailed, Analysis)
    assert not basic.detail_mode
    assert detailed.detail_mode
    for field in (
        "analysis_id", "status", "findings", "ledger", "key_to_ref", "requests", "agreements",
        "adjustment", "band", "names", "refs", "entry_purposes",
    ):
        assert getattr(basic, field) == getattr(detailed, field)
    assert detailed.terms.field_lines == {field: line + 1 for field, line in basic.terms.field_lines.items()}
    assert [row.line_start for row in detailed.reg.rows] == [row.line_start + 1 for row in basic.reg.rows]
    assert {"박가상", "김가상"} <= basic.names


def test_analyze_skips_cancelled_entries_and_keeps_first_purpose_order(load_input):
    text, _ = load_input("S5").split("-- 이 하 여 백 --", maxsplit=1)
    text += "3 전세권설정 채권최고액 금10,000원\n4 전세권설정 채권최고액 금20,000원\n"
    result = analyze(text)
    assert isinstance(result, Analysis)
    assert result.entry_purposes == ["소유권보존", "1번근저당권설정등기말소", "전세권설정"]


def test_analyze_returns_format_errors_with_original_line_numbers():
    text = "자세히\n\n[계약 조건]\n월세: 0\n[등기부]\n가상 등기부"
    assert analyze(text) == [FormatError(line=3, message="보증금은 필수 칸입니다.")]
