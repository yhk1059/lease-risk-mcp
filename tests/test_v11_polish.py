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


def test_detail_mode_drops_detail_hint_from_footer(load_input):
    hint = "전체 표를 보려면 첫 줄에 `자세히`를 붙이세요"
    text = load_input("S11")
    assert hint in lease_response(text)["report_md"]["footer"]
    detailed = lease_response("자세히\n" + text)["report_md"]["footer"]
    assert hint not in detailed
    assert detailed.endswith("읽지 못한 줄 0개")


def _self_rows(result: dict) -> list[str]:
    return [row["what"] for row in result["requests"] if row["to"] == "본인"]


def test_undetermined_h1_h2_share_one_card_and_one_request_by_cause(load_input):
    for name, cause, action in (
        ("S6", "계약 조건에 주택가격이 없어요", "주택가격"),
        ("S9", "을구를 다 읽지 못했어요", "을구"),
    ):
        result = lease_response(load_input(name))
        cards = result["report_md"]["cards"]
        assert cards.count("### 판정 불가") == 1 and "(H1·H2)" in cards
        assert cause in cards
        supplements = [what for what in _self_rows(result) if action in what]
        assert len(supplements) == 1
        todo = result["report_md"]["todo"]
        assert todo.count(supplements[0]) == 1


def test_trust_and_missing_landlord_get_check_cards_without_owner_id_question(load_input):
    result = lease_response(load_input("S4"))
    cards = result["report_md"]["cards"]
    assert "### 확인 필요" in cards and "(T1)" in cards and "(O1)" in cards
    assert "신탁" in cards
    whats = [row["what"] for row in result["requests"]]
    assert not any("신분증" in what for what in whats)


def test_trust_card_is_not_repeated_when_owner_mismatch_card_covers_it(load_input):
    cards = lease_response(load_input("S11"))["report_md"]["cards"]
    assert cards.count("### ") == 2 and "(O1·T1)" in cards and "(T1)" not in cards


def test_fallback_reads_as_plain_questions_and_clauses(load_input):
    for name in ("S1", "S6", "S11"):
        text = load_input(name)
        analysis = analyze(text)
        fallback = suggestion_response("아무 내용", text, analysis.analysis_id)["fallback_md"]
        assert "- - " not in fallback and "-  " not in fallback and "제안:" not in fallback
        assert "’을 " not in fallback and "’를 " not in fallback
        assert fallback.count("검사") == 1
        clauses = fallback.split("### 특약에 넣을 문장\n\n", 1)[1].splitlines()
        assert clauses[0] == "넣기 전에 중개사·전문가 확인"
        questions = [line for line in fallback.split("### 특약에 넣을 문장")[0].splitlines() if line.startswith("- ")]
        assert questions and all(line.endswith("?") for line in questions)
        for line in questions:
            stem = line.removeprefix("- ").split(" 확인해 주실")[0]
            particle, word = stem[-1], stem[-2]
            has_batchim = (ord(word) - 0xAC00) % 28 != 0
            assert particle == ("을" if has_batchim else "를"), line


def test_detail_summary_and_band_line_read_plainly(load_input):
    text = "자세히\n" + load_input("S11")
    analysis = analyze(text)
    from pipeline import section_response
    requests = section_response(text, "requests", analysis.analysis_id, 1)["md"]
    assert "(읽은 입력)" not in requests
    verdict = section_response(text, "verdict", analysis.analysis_id, 1)["md"]
    assert "참고 구간 · 80% 초과 (100%) · 원장" in verdict
    assert "| 참고 구간 · 80% 초과 |" in "".join(
        section_response(text, "ledger", analysis.analysis_id, page)["md"] for page in (1, 2)
        if "md" in section_response(text, "ledger", analysis.analysis_id, page)
    )
