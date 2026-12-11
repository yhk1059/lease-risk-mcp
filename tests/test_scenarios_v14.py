import pytest

from pipeline import Analysis, analyze, lease_response, section_response


_UNDETERMINED_OPENING = "판정하지 못한 항목이 있어요."
_RISK_OPENING = "계약금 보내기 전에 멈추세요."
_U1_OPENING = "송금 전에 확인할 등기 기재가 있어요."
_PASS_OPENING = "확인한 HUG 항목은 통과했어요."
_UNDETERMINED_CARD = "### 판정 불가 · 보증금과 빚을 보증 기준에 대조하지 못했어요 (H1·H2)"
_U1_CARD = "### 확인 필요 · 규칙이 다루지 않는 등기 기재가 있어요 (U1)"
_UNDETERMINED = {"H1": "판정 불가", "H2": "판정 불가"}


@pytest.mark.parametrize(
    ("scenario", "variant", "opening", "changes", "cards"),
    [
        ("S2", "근저당권변경", _UNDETERMINED_OPENING, _UNDETERMINED, [_UNDETERMINED_CARD]),
        ("S2", "저당권", _UNDETERMINED_OPENING,
         {**_UNDETERMINED, "U1": "확인 필요"}, [_UNDETERMINED_CARD, _U1_CARD]),
        ("S1", "환매특약과 지상권", _UNDETERMINED_OPENING,
         {**_UNDETERMINED, "U1": "확인 필요"}, [_UNDETERMINED_CARD, _U1_CARD]),
        (
            "S11", "환매특약", _RISK_OPENING,
            {"H1": "위험", "T1": "확인 필요", "O1": "위험", "U1": "확인 필요"},
            [
                "### 위험 · 보증금과 빚이 보증 기준을 넘어요 (H1)",
                "### 위험 · 계약 상대가 등기부상 주인이 아니에요 (O1·T1)",
                _U1_CARD,
            ],
        ),
        ("S1", "환매특약", _U1_OPENING, {"U1": "확인 필요"}, [_U1_CARD]),
    ],
)
def test_v14_lease_variants(load_input, scenario, variant, opening, changes, cards):
    raw = load_input(scenario)
    if variant == "근저당권변경":
        raw = raw.replace(
            "-- 이 하 여 백 --",
            "1-1 근저당권변경 2023년1월5일 제30001호 채권최고액 금10,000,000원\n-- 이 하 여 백 --",
            1,
        )
    elif variant == "저당권":
        raw = raw.replace("1 근저당권설정", "1 저당권설정", 1)
    else:
        rank = 3 if scenario == "S11" else 2
        raw = raw.replace(
            "【 을 구 】", f"{rank} 환매특약 2021년1월5일 제10002호 권리자 이가상\n【 을 구 】", 1,
        )
        if variant == "환매특약과 지상권":
            raw = raw.replace("기록사항 없음", "1 지상권설정 2021년2월1일 제10003호 지상권자 가상전력", 1)

    analysis = analyze(raw)
    assert isinstance(analysis, Analysis)
    expected = dict.fromkeys(("H1", "H2", "H3", "H4", "T1", "O1"), "통과")
    expected.update(changes)
    assert {
        row.rule: row.result.value for row in analysis.findings
        if row.rule in {*expected, "U1"}
    } == expected

    raw = "자세히\n" + raw
    lease = lease_response(raw)
    report = lease["report_md"]
    assert report["headline"].partition(".")[0] + "." == opening
    assert "통과했어요" not in report["headline"]
    assert [line for line in report["cards"].splitlines() if line.startswith("### ")] == cards
    details = section_response(raw, "requests", lease["analysis_id"], 1)
    summary = details["md"].splitlines()[2]
    assert (" · 규칙이 다루지 않는 등기 기재 있음 · 읽지 못한 줄" in summary) == ("U1" in expected)


@pytest.mark.parametrize(
    ("scenario", "opening"),
    [
        ("S1", _PASS_OPENING),
        ("S2", _RISK_OPENING),
        ("S3", _RISK_OPENING),
        ("S4", _PASS_OPENING),
        ("S5", _PASS_OPENING),
        ("S6", _UNDETERMINED_OPENING),
        ("S7", _RISK_OPENING),
        ("S8", _UNDETERMINED_OPENING),
        ("S9", "점검을 끝내지 못했어요."),
        ("S10", _PASS_OPENING),
        ("S11", _RISK_OPENING),
    ],
)
def test_original_scenario_opening_is_unchanged(load_input, scenario, opening):
    lease = lease_response(load_input(scenario))
    assert lease["report_md"]["headline"].partition(".")[0] + "." == opening
