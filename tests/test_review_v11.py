import json
from dataclasses import replace

import pytest

from pipeline import Analysis, analyze
from review.check import check_draft


_OFFICIAL_CHECK = "(공식 원문 확인 필요)"


@pytest.fixture(params=("S2", "S11"))
def draft_case(request, load_input):
    analysis = analyze(load_input(request.param))
    assert isinstance(analysis, Analysis)
    return analysis, make_draft(analysis)


def make_draft(analysis):
    lines = []
    for recipient in ("임대인", "중개사"):
        lines.append(f"### {recipient}에게")
        lines.extend(
            f"{row.what}을 확인해 주실 수 있을까요? [{row.id}]"
            for row in analysis.requests if row.to == recipient
        )
    lines.append("### 특약에 넣을 문장")
    lines.extend(
        f"[{row.id}] {row.condition_md.removesuffix(' ' + _OFFICIAL_CHECK)}"
        for row in analysis.agreements
    )
    return "\n".join(lines)


def kinds(result):
    return [violation["kind"] for violation in result["violations"]]


def assert_clean(text):
    assert all(token not in text for token in ("[R", "[A", "{L", "<br>"))


def assert_within_budget(result):
    assert len(json.dumps(result, ensure_ascii=False, separators=(",", ":"))) <= 3000


def test_valid_draft_is_clean_and_deterministic(draft_case):
    analysis, draft = draft_case
    first, second, third = [check_draft(draft, analysis) for _ in range(3)]
    assert first == second == third
    assert first["ok"] and not first["fallback_md"] and not first["violations"]
    assert first["violations_more"] == 0
    cleaned = first["suggestion_md"]
    assert_clean(cleaned)
    assert "6,000만 원" in cleaned
    assert _OFFICIAL_CHECK in cleaned
    for agreement in analysis.agreements:
        for ref in agreement.required_refs:
            line = next(line for line in analysis.ledger if line.ref == ref)
            if line.value is None:
                assert f"({{{ref}}})" not in cleaned and f"({line.item})" not in cleaned
    assert_within_budget(first)


def test_grouped_question_covers_both_rows(draft_case):
    analysis, draft = draft_case
    first, second, *_ = [row for row in analysis.requests if row.to == "임대인"]
    lines = draft.splitlines()
    index = next(i for i, line in enumerate(lines) if line.endswith(f"[{first.id}]"))
    lines[index] = f"{first.what}과 {second.what}을 확인해 주실 수 있을까요? [{first.id}][{second.id}]"
    lines = [line for line in lines if not line.endswith(f"? [{second.id}]")]
    assert check_draft("\n".join(lines), analysis)["ok"]


@pytest.mark.parametrize("tag", ("[R999]", "[A999]"))
def test_unknown_tag(draft_case, tag):
    analysis, draft = draft_case
    result = check_draft(draft + f"\n별도 표시 {tag}", analysis)
    assert kinds(result) == ["unknown_tag"]


def test_existing_ref_outside_allowlist(draft_case):
    analysis, draft = draft_case
    ref = analysis.key_to_ref["ref.band"]
    result = check_draft(f"참고 수치 {{{ref}}}\n" + draft, analysis)
    assert kinds(result) == ["unknown_ref"]


def test_official_check_note_is_added_once(load_input):
    analysis = analyze(load_input("S11"))
    assert isinstance(analysis, Analysis)
    assert analysis.agreements[-1].id == "A4" and analysis.agreements[-1].needs_official_check
    draft = make_draft(analysis)
    for text in (draft, draft + " " + _OFFICIAL_CHECK):
        result = check_draft(text, analysis)
        assert result["ok"]
        assert result["suggestion_md"].endswith(" " + _OFFICIAL_CHECK)
        assert result["suggestion_md"].count(_OFFICIAL_CHECK) == 1


def test_known_name_is_masked(load_input):
    analysis = analyze(load_input("S11"))
    assert isinstance(analysis, Analysis)
    draft = make_draft(analysis).replace("### 임대인에게", "### 임대인에게\n박가상 님께 문의드립니다.")
    result = check_draft(draft, analysis)
    assert result["ok"]
    assert "박OO 님께 문의드립니다." in result["suggestion_md"]
    assert "박가상" not in result["suggestion_md"]

    request, *others = analysis.requests
    analysis = replace(analysis, requests=[request.model_copy(update={"what": "박가상 확인"}), *others])
    result = check_draft("", analysis)
    assert "박OO 확인" in result["fallback_md"]
    assert "박가상" not in result["fallback_md"]


def test_too_long_is_only_violation(draft_case):
    analysis, _ = draft_case
    draft = "가" * 2495 + "{L999}"
    assert len(draft) == 2501
    result = check_draft(draft, analysis)
    assert kinds(result) == ["too_long"]
    assert not result["suggestion_md"] and result["violations_more"] == 0


def test_failed_draft_caps_violations_and_uses_clean_fallback(draft_case):
    analysis, draft = draft_case
    unknown = " ".join(f"{{L{index}}}" for index in range(100, 200))
    result = check_draft(unknown + "\n" + draft, analysis)
    assert not result["ok"] and not result["suggestion_md"]
    assert kinds(result) == ["unknown_ref"] * 10
    assert result["violations_more"] == 90
    fallback = result["fallback_md"]
    assert_clean(fallback)
    assert "6,000만 원" in fallback and _OFFICIAL_CHECK in fallback
    for label in (
        "### 임대인에게", "### 중개사에게", "### 특약에 넣을 문장",
        "AI 제안 검사 미통과", "AI 초안 검사 미통과",
    ):
        assert label in fallback
    assert_within_budget(result)


def test_legacy_headings_do_not_count(draft_case):
    analysis, draft = draft_case
    legacy = "## 4. AI 제안\n" + draft.replace("### 특약에 넣을 문장", "## 5. 특약 초안")
    result = check_draft(legacy, analysis)
    expected = (
        ["request_without_question"] * sum(row.to != "본인" for row in analysis.requests)
        + ["agreement_missing"] * len(analysis.agreements)
    )
    assert kinds(result) == expected[:10]
    assert result["violations_more"] == max(0, len(expected) - 10)


@pytest.mark.parametrize(("addition", "kind"), [
    ("60,000,000", "raw_number"), ("6천만", "raw_number"), ("6.5 %", "raw_number"),
    ("1억", "raw_number"), ("100원", "raw_number"), ("2 만", "raw_number"),
    ("{L999}", "unknown_ref"), ("문제없습니다", "contradicts_verdict"),
    ("문제 없습니다", "contradicts_verdict"), ("괜찮습니다", "contradicts_verdict"),
    ("안심해도 됩니다", "contradicts_verdict"), ("보장됩니다", "effect_guarantee"),
    ("안전합니다", "effect_guarantee"), ("안전하다", "effect_guarantee"),
    ("효력이 확실합니다", "effect_guarantee"), ("반드시 돌려받습니다", "effect_guarantee"),
])
def test_numbers_refs_and_phrases(draft_case, addition, kind):
    analysis, suggestion = draft_case
    result = check_draft(suggestion + "\n" + addition, analysis)
    assert kinds(result) == [kind]
    assert not result["ok"] and not result["suggestion_md"]


def test_question_needs_question_mark_and_suffix_tag(draft_case):
    analysis, draft = draft_case
    first = next(row for row in analysis.requests if row.to == "임대인")
    line = next(line for line in draft.splitlines() if line.endswith(f"[{first.id}]"))
    for invalid in (line.replace("?", ""), line + " 부탁드립니다."):
        assert kinds(check_draft(draft.replace(line, invalid), analysis)) == ["request_without_question"]


def test_clauses_need_own_ref_and_exact_official_text(draft_case):
    analysis, draft = draft_case
    (ref,) = analysis.agreements[0].required_refs
    assert kinds(check_draft(draft.replace(f"{{{ref}}}", ""), analysis)) == ["agreement_ref_missing"]

    official = "임대인은 담보권을 설정하지 않는다.\n임차인은 등기부를 확인한다."
    last = analysis.agreements[-1].model_copy(update={
        "official_clause_text": official, "needs_official_check": False,
    })
    analysis = replace(analysis, agreements=[*analysis.agreements[:-1], last])
    result = check_draft(draft, analysis)
    assert kinds(result) == ["official_clause_altered"] and official in result["fallback_md"]
    updated = draft.rsplit("\n", 1)[0] + f"\n[{last.id}] {official}"
    assert official in check_draft(updated, analysis)["suggestion_md"]


def test_budget_also_applies_after_json_escaping(draft_case):
    analysis, draft = draft_case
    padded = '"' * (2500 - len(draft) - 1) + "\n" + draft
    result = check_draft(padded, analysis)
    assert not result["ok"] and kinds(result) == ["too_long"]
    assert_within_budget(result)


def test_oversized_fallback_directs_user_to_full_request_table(load_input):
    analysis = analyze(load_input("S11"))
    assert isinstance(analysis, Analysis)
    first, *other_requests = analysis.requests
    first = first.model_copy(update={"what": "가상 요청" * 700})
    analysis = replace(analysis, requests=[first, *other_requests])
    result = check_draft("", analysis)
    assert not result["ok"]
    assert "자세히" in result["fallback_md"]
    assert "AI 제안 검사 미통과" in result["fallback_md"]
    assert "AI 초안 검사 미통과" in result["fallback_md"]
    assert_within_budget(result)


@pytest.mark.parametrize("addition", ["안전합니다", "보장됩니다"])
def test_effect_guarantee_is_checked_outside_sections(draft_case, addition):
    analysis, suggestion = draft_case
    result = check_draft(addition + "\n" + suggestion, analysis)
    assert kinds(result) == ["effect_guarantee"]
    assert not result["ok"] and not result["suggestion_md"]


@pytest.mark.parametrize("addition", ["보증금 150000000", "선순위 60000"])
def test_bare_long_number_is_raw_number(draft_case, addition):
    analysis, suggestion = draft_case
    assert kinds(check_draft(suggestion + "\n" + addition, analysis)) == ["raw_number"]


@pytest.mark.parametrize("addition", ["접수 제10001호 근저당을 확인합니다.", "2027-01-15까지 확인합니다."])
def test_receipt_number_and_date_are_not_raw_number(draft_case, addition):
    analysis, suggestion = draft_case
    assert check_draft(suggestion + "\n" + addition, analysis)["ok"] is True



def test_resident_number_is_masked_in_both_outputs(draft_case):
    analysis, suggestion = draft_case
    number = "000000-1234567"
    request, *others = analysis.requests
    request = request.model_copy(update={"what": f"{request.what} {number}"})
    analysis = replace(analysis, requests=[request, *others])
    passed = check_draft(suggestion + f"\n가상 식별자 {number}", analysis)
    failed = check_draft("", analysis)
    assert passed["ok"] and not failed["ok"]
    for text in (passed["suggestion_md"], failed["fallback_md"]):
        assert "000000-*******" in text and number not in text
