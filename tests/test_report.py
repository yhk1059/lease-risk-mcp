import re

import pytest

from core.criteria import get
from core.money import format_korean
from pipeline import Analysis, analyze
from render.report import _headline, render_report


def _analysis(text: str) -> Analysis:
    result = analyze(text)
    assert isinstance(result, Analysis)
    return result


@pytest.mark.parametrize(
    ("scenario", "has_u1", "opening", "details"),
    [
        ("S1", False, "확인한 HUG 항목은 통과했어요. 남은 확인이 있어요.",
         "위험 0개 · 확인 필요 6개 · HUG 통과 4개(H1·H2·H3·H4)"),
        ("S1", True, "송금 전에 확인할 등기 기재가 있어요.",
         "위험 0개 · 확인 필요 7개 · HUG 통과 4개(H1·H2·H3·H4)"),
        ("S2", False, "계약금 보내기 전에 멈추세요.",
         "위험 1개 · 확인 필요 6개 · HUG 통과 3개(H2·H3·H4)"),
        ("S2", True, "계약금 보내기 전에 멈추세요.",
         "위험 1개 · 확인 필요 7개 · HUG 통과 3개(H2·H3·H4)"),
    ],
)
def test_headline_with_and_without_unruled_entries(load_input, scenario, has_u1, opening, details):
    raw = load_input(scenario)
    if has_u1:
        raw = raw.replace("【 을 구 】", "2 환매특약 2021년1월5일 제10002호 권리자 이가상\n【 을 구 】", 1)
    analysis = _analysis(raw)
    by_ref = {line.ref: line for line in analysis.ledger}
    ledger = {key: by_ref[ref] for key, ref in analysis.key_to_ref.items()}
    assert _headline(analysis, ledger) == f"{opening} {details}. 안전 여부는 판정하지 않습니다."


def test_incomplete_headline_takes_precedence_over_unruled_entries(load_input):
    raw = load_input("S9").replace(
        "-- 이 하 여 백 --", "2 환매특약 2021년1월5일 제10002호 권리자 이가상\n-- 이 하 여 백 --", 1,
    )
    analysis = _analysis(raw)
    assert any(finding.rule == "U1" for finding in analysis.findings)
    assert render_report(analysis)["headline"].startswith("점검을 끝내지 못했어요.")


def test_s11_report(load_input):
    analysis = _analysis(load_input("S11"))
    report = render_report(analysis)
    assert set(report) == {"headline", "cards", "todo", "footer"}
    assert report["headline"].startswith("계약금 보내기 전에 멈추세요.")
    assert "위험 2개 · 확인 필요 7개 · HUG 통과 3개(H2·H3·H4)" in report["headline"]
    assert report["cards"].count("### ") == 2
    assert "(H1)" in report["cards"]
    assert "계약 상대가 등기부상 주인이 아니에요 (O1·T1)" in report["cards"]
    assert "수탁자의 임대 동의서" in report["cards"]
    assert "보증금 1억 5,000만 원 + 선순위채권 6,000만 원 = 2억 1,000만 원 > 기준 1억 8,900만 원" in report["cards"]
    assert "보증금을 2,100만 원 낮추는 협의 (H1만 본 가정)" in report["cards"]
    assert "박OO" in report["cards"]
    assert "가상신탁 주식회사" in report["cards"]
    assert "박가상" not in "\n".join(report.values())
    assert sum(map(len, report.values())) <= 1_500

    assert report["todo"].splitlines() == [
        "### 직접 할 일", *(f"- {row.what}" for row in analysis.requests if row.to == "본인"),
    ]
    for criterion_id, title in (
        ("HUG_JEONSE_RATIO", "HUG 반환보증 상품개요"),
        ("MOLIT_CHECKLIST", "국토부 전세계약 체크리스트"),
    ):
        criterion = get(criterion_id)
        assert report["footer"].count(f"{title} (열람 {criterion.viewed_on})") == 1
    assert "종전 기준 참고" not in report["footer"]
    for notice in (
        "법률 자문 아님", "안전 판정 안 함", "등기부 밖 위험 있음", "읽지 못한 줄 0개",
        "전체 표를 보려면 첫 줄에 `자세히`를 붙이세요",
    ):
        assert notice in report["footer"]


def test_risk_and_incomplete_are_displayed_together(load_input):
    text = load_input("S11").replace("【 을 구 】 (소유권 이외의 권리에 관한 사항)\n",
                                       "【 을 구 】 (소유권 이외의 권리에 관한 사항)\n읽지 못할 가상 줄\n")
    analysis = _analysis(text)
    assert analysis.status == "incomplete"
    report = render_report(analysis)
    assert "멈추세요." in report["headline"]
    assert "점검 미완료 · 판정 불가 1개" in report["headline"]
    assert "확인된 선순위채권 소계 6,000만 원" in report["cards"]
    assert "낮추는 협의" not in report["cards"]
    assert "읽지 못한 줄 1개" in report["footer"]


def test_s1_report_has_no_cards(load_input):
    report = render_report(_analysis(load_input("S1")))
    assert report["headline"].startswith("확인한 HUG 항목은 통과했어요.")
    assert "위험 0개" in report["headline"]
    assert "판정 불가" not in report["headline"]
    assert report["cards"] == ""


def test_s9_report_has_undetermined_cards_without_adjustment(load_input):
    report = render_report(_analysis(load_input("S9")))
    assert report["headline"].startswith("점검을 끝내지 못했어요.")
    assert "점검 미완료" not in report["headline"]
    assert "판정 불가 2개" in report["headline"]
    assert report["cards"].count("### ") == 1 and "(H1·H2)" in report["cards"]
    assert "을구를 다 읽지 못했어요" in report["cards"]
    assert "보증금 조정" not in report["cards"]


def test_s3_report_has_restriction_card(load_input):
    report = render_report(_analysis(load_input("S3")))
    assert report["cards"].count("### ") == 1
    assert "(H4)" in report["cards"]
    assert "가압류" in report["cards"]
    assert "박가상" not in report["cards"]


def test_no_positive_h1_limit_and_h2_risk(load_input):
    text = load_input("S2").replace("60,000,000원", "189,000,000원")
    report = render_report(_analysis(text))
    assert "보증금 조정만으로는 H1을 맞출 수 없음" in report["cards"]
    assert "선순위채권 1억 8,900만 원 > 기준 1억 2,600만 원" in report["cards"]


def test_h3_risk_and_h1_without_mortgage(load_input):
    text = load_input("S1").replace("보증금: 2억", "보증금: 8억")
    report = render_report(_analysis(text))
    assert "환산 보증금 8억 원 > 수도권 상한 7억 원" in report["cards"]
    assert "근저당" not in report["cards"]


def test_undetermined_opening_when_registry_is_complete(load_input):
    text = load_input("S1").replace("보증금: 2억", "보증금: 6억").replace("공동주택가격 2억", "공동주택가격 6억")
    report = render_report(_analysis(text))
    assert report["headline"].startswith("판정하지 못한 항목이 있어요.")
    assert "판정 불가 1개 · 위험 0개" in report["headline"]
    assert "(H3)" in report["cards"]


@pytest.mark.parametrize("scenario", ["S1", "S2", "S3", "S4", "S5", "S7", "S9", "S10", "S11"])
def test_report_is_repeatable_and_uses_ledger_numbers(load_input, scenario):
    text = load_input(scenario)
    analysis = _analysis(text)
    report = render_report(analysis)
    assert report == render_report(_analysis(text)) == render_report(_analysis(text))

    formatted_amounts = {format_korean(line.value) for line in analysis.ledger
                         if line.unit == "원" and line.value is not None}
    formatted_counts = {f"{line.value}개" for line in analysis.ledger if line.unit == "개"}
    amounts = re.findall(r"-?(?:[\d,]+억 )?(?:[\d,]+만 )?(?:[\d,]+)?원", report["cards"])
    assert {amount for amount in amounts if amount != "원"} <= formatted_amounts
    assert set(re.findall(r"\d+개", report["headline"] + report["footer"])) <= formatted_counts
    rendered = "\n".join(report.values())
    for forbidden in ("안전합니다", "보장", "문제없", "괜찮", "안심", "HUG 보증 요건 충족", "<br>"):
        assert forbidden not in rendered
