import json

import pytest

from pipeline import Analysis, analyze, lease_response, section_response


def section_text(raw, lease, section):
    page = 1
    parts = []
    while page is not None:
        result = section_response(raw, section, lease["analysis_id"], page)
        parts.append(result["md"])
        page = result["next_page"]
    return "\n".join(parts)


@pytest.mark.parametrize(
    ("scenario", "changes", "house_rules", "agreement_rules"),
    [
        ("S1", {}, [], ["D1"]),
        ("S2", {"H1": "위험"}, ["H1"], ["H1", "D1"]),
        ("S3", {"H4": "위험"}, ["H4"], ["H4", "D1"]),
        ("S4", {"T1": "확인 필요", "O1": "확인 필요"}, ["T1", "O1"], ["T1", "D1"]),
        ("S5", {}, [], ["D1"]),
        ("S7", {"O1": "위험"}, ["O1"], ["O1", "D1"]),
        ("S9", {"H1": "판정 불가", "H2": "판정 불가"}, ["H1", "H2"], ["D1"]),
        ("S10", {}, [], ["D1"]),
        ("S11", {"H1": "위험", "T1": "확인 필요", "O1": "위험"},
         ["H1", "T1", "O1"], ["H1", "T1", "O1", "D1"]),
    ],
)
def test_lease_scenarios(load_input, scenario, changes, house_rules, agreement_rules):
    raw = load_input(scenario)
    first = lease_response(raw)
    analysis = analyze(raw)
    assert isinstance(analysis, Analysis)
    assert first["status"] == ("incomplete" if scenario == "S9" else "ok")
    assert first["errors"] == []

    expected = dict.fromkeys(("H1", "H2", "H3", "H4", "T1", "O1"), "통과")
    expected.update(dict.fromkeys(("D1", "P1", "C1", "C2", "C3", "C4"), "확인 필요"))
    expected.update(changes)
    assert {finding.id: finding.result.value for finding in analysis.findings} == expected
    assert {finding["id"]: finding["result"] for finding in first["findings"]} == {
        rule: result for rule, result in expected.items()
        if result != "통과" and not rule.startswith(("C", "D1", "P1"))
    }

    requests = [row.model_dump(mode="json") for row in analysis.requests]
    agreements = [row.model_dump(mode="json") for row in analysis.agreements]
    assert first["requests"] == [{key: row[key] for key in ("id", "to", "what")} for row in requests]
    assert [row["id"] for row in first["agreements"]] == [row["id"] for row in agreements]
    assert first["refs"] == analysis.refs
    house = [row for row in requests if row["group"] == "이 집의 등기부 때문에"]
    expected = [list(house_rules)] if scenario == "S9" else [[rule] for rule in house_rules]
    assert [row["finding_ids"] for row in house] == expected
    assert all(row["to"] == ("본인" if scenario == "S9" else "임대인") for row in house)
    assert [row["id"] for row in requests] == [f"R{i}" for i in range(1, len(requests) + 1)]
    common = [row for row in requests if row["group"] == "모든 집 공통"]
    assert [row["finding_ids"] for row in common] == [
        ["C1", "C3"], ["C1", "C3"], ["C1", "C2", "C3"], ["C2"], ["C4"], ["P1"], ["D1"],
    ]
    assert [row["finding_ids"] for row in agreements] == [[rule] for rule in agreement_rules]
    assert [row["id"] for row in agreements] == [f"A{i}" for i in range(1, len(agreements) + 1)]
    assert agreements[-1]["needs_official_check"]

    by_ref = {row.ref: row.model_dump(mode="json") for row in analysis.ledger}
    for refs in [row.ledger_refs for row in analysis.findings] + [row["ledger_refs"] for row in requests]:
        assert set(refs) <= by_ref.keys()
    for row in agreements:
        assert set(row["required_refs"]) <= by_ref.keys()

    amounts = {row["item"]: row["value"] for row in by_ref.values()}
    sections = {section: section_text(raw, first, section) for section in ("requests", "read")}
    if scenario in ("S2", "S11"):
        assert amounts["HUG 산정 주택가격"] == 210_000_000
        assert amounts["H1 기준액"] == 189_000_000
        assert amounts["H2 기준액"] == 126_000_000
        assert amounts["선순위채권 합계"] == 60_000_000
        assert amounts["보증금 + 선순위채권"] == 210_000_000
        assert amounts["H1 산식상 한도"] == 129_000_000
        assert amounts["보증금 조정액(가정)"] == 21_000_000
        assert "상환·말소" in house[0]["what"]
    else:
        assert "보증금 조정액(가정)" not in amounts

    if scenario == "S1":
        assert amounts["HUG 산정 주택가격"] == 280_000_000
        assert amounts["H1 기준액"] == 252_000_000
        assert amounts["참고 구간 · 80% 이하"] == 715
        assert "권리 없음 명시" in sections["read"]
    if scenario == "S3":
        assert "가압류" in house[0]["what"]
        assert any("갑구 2" in row["source"] and "가압류" in row["source"] for row in by_ref.values())
    if scenario in ("S4", "S11"):
        assert any("신탁원부" in row["what"] and "수탁자" in row["what"] for row in house)
    if scenario == "S5":
        assert amounts["선순위채권 합계"] == 0
        assert "말소됨(을구 2번)" in sections["read"]
        assert any(row["formula"] == "제외됨" and "을구 2" in row["source"] for row in by_ref.values())
    if scenario in ("S7", "S11"):
        serialized = json.dumps(first, ensure_ascii=False)
        assert "김가상" not in serialized and "박가상" not in serialized
        assert "박OO" in sections["read"] and "김OO" in sections["read"]
        assert any("계약 권한" in row["check"] or "계약 권한" in row["what"] for row in house)
    if scenario == "S9":
        assert "점검 미완료" in sections["requests"]
        assert amounts["선순위채권 합계"] is None
    if scenario == "S10":
        assert amounts["환산 보증금"] == 292_307_692
    if scenario == "S11":
        assert "가상신탁 주식회사" in sections["read"] and "가상은행" in sections["read"]


def test_missing_price_uses_fixed_message(load_input):
    raw = load_input("S1").replace("주택가격: 공동주택가격 2억\n", "")
    result = lease_response(raw)
    analysis = analyze(raw)
    assert isinstance(analysis, Analysis)
    findings = {row.id: row.result.value for row in analysis.findings}
    assert result["status"] == "ok"
    assert findings["H1"] == findings["H2"] == "판정 불가"
    assert findings["H3"] == findings["H4"] == "통과"
    assert {row["id"] for row in result["findings"]} >= {"H1", "H2"}
    assert "공공 API에서 주택가격을 받지 못함" in section_text(raw, result, "ledger")


@pytest.mark.parametrize("failure", ("제목 누락", "금액 오류", "지역 누락"))
def test_format_errors_return_no_sections(load_input, failure):
    raw = load_input("S1")
    if failure == "제목 누락":
        raw = raw.replace("[등기부]", "")
    elif failure == "금액 오류":
        raw = raw.replace("보증금: 2억", "보증금: 김가상")
    else:
        raw = raw.replace("지역: 서울 마포구\n", "").replace("서울특별시 마포구 ", "")
    result = lease_response(raw)
    assert result["status"] == "error"
    assert result["errors"] and all(row["line"] > 0 for row in result["errors"])
    assert "report_md" not in result
    assert "김가상" not in json.dumps(result, ensure_ascii=False)


def test_unread_registry_lines_are_also_masked(load_input):
    raw = load_input("S1").replace("말소사항 포함", "현재 유효사항")
    raw = raw.replace("임대인: 김가상\n", "").replace("000000-*******", "000000-1234567")
    result = lease_response(raw)
    assert result["status"] == "incomplete"
    read = section_text(raw, result, "read")
    assert "김OO" in read
    serialized = json.dumps(result, ensure_ascii=False) + read
    assert "김가상" not in serialized
    assert "1234567" not in serialized
    assert "제10001호" not in serialized


def test_passed_h3_does_not_show_unverified_region_source(load_input):
    raw = load_input("S11")
    verdict = section_text(raw, lease_response(raw), "verdict")
    h3_row = next(line for line in verdict.splitlines() if line.startswith("| H3 |"))
    assert "통과" in h3_row
    assert "공식 출처 미확인" not in h3_row
