import json

from pipeline import analyze, lease_response, suggestion_response


def _size(value: object) -> int:
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")))


def _s11_draft(result: dict) -> str:
    lines = [
        "### 임대인에게",
        "신탁원부와 수탁자의 임대 동의서, 계약 권한 서류를 주실 수 있을까요? [R2][R3]",
        "근저당을 잔금일까지 상환하고 말소해 주실 수 있을까요? [R1]",
        "확정일자 부여현황 정보 제공과 미납 국세·지방세 열람에 동의해 주실 수 있을까요? [R4]",
        "계약할 때 확정일자 부여 정보와 납세증명서를 보여 주실 수 있을까요? [R5]",
        "전입세대확인서를 받아 볼 수 있을까요? [R7]",
        "",
        "### 중개사에게",
        "권리관계 확인·설명서와 근거자료를 받을 수 있을까요? [R6]",
        "위반건축물 여부를 확인해 주실 수 있을까요? [R8]",
        "",
        "### 특약에 넣을 문장",
    ]
    lines += [f"[{row['id']}] {row['condition_md']}" for row in result["agreements"]]
    return "\n".join(lines)


def test_lease_findings_leave_out_passes_and_keep_headroom(load_input):
    for name in ("S1", "S2", "S3", "S4", "S5", "S7", "S9", "S10", "S11"):
        result = lease_response(load_input(name))
        assert all(row["result"] != "통과" for row in result["findings"]), name
        assert not result["overflow"], name
    assert _size(lease_response(load_input("S11"))) <= 2600


def test_lease_findings_match_analysis_without_passes(load_input):
    raw = load_input("S11")
    analysis = analyze(raw)
    expected = [
        row.id for row in analysis.findings
        if row.result.value != "통과" and not row.rule.startswith(("C", "D1", "P1"))
    ]
    assert [row["id"] for row in lease_response(raw)["findings"]] == expected


def test_cleaned_draft_has_no_stray_spaces_or_valueless_refs(load_input):
    raw = load_input("S11")
    result = lease_response(raw)
    checked = suggestion_response(_s11_draft(result), raw, result["analysis_id"])
    assert checked["ok"], checked["violations"]
    text = checked["suggestion_md"]
    for line in text.splitlines():
        assert line == line.strip(), repr(line)
    assert "갑구 2번 신탁에 대한" in text
    assert "6,000만 원" in text
    assert "[R" not in text and "[A" not in text and "{L" not in text


def test_cleaned_draft_lines_render_as_separate_items(load_input):
    raw = load_input("S11")
    result = lease_response(raw)
    draft = _s11_draft(result).replace("### 특약에 넣을 문장", "### 특약에 넣을 문장\n넣기 전에 중개사·전문가 확인")
    checked = suggestion_response(draft, raw, result["analysis_id"])
    assert checked["ok"], checked["violations"]
    lines = checked["suggestion_md"].splitlines()
    tagged = [line for line in lines if "?" in line or "한다." in line or "않는다." in line]
    assert len(tagged) == 11  # 질문 7개 + 특약 4개
    for line in tagged:
        assert line.startswith("- ") and not line.startswith("- - "), repr(line)
    assert "넣기 전에 중개사·전문가 확인" in lines
