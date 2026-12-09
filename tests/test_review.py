import json

import pytest

from core.masking import mask
from core.models import ContractTerms
from intake.contract import parse_contract, split_input
from intake.registry import fill_from_registry, parse_registry
from ledger.builder import build_ledger, refs_for
from ledger.review_input import make_review_input, read_review_input
from render.agreements import build_agreements
from render.requests import build_requests
from review.check import check
from rules.hug import house_price, ref_band, rule_h1, rule_h2, rule_h3, rule_h4, senior_sum
from rules.other import rule_c, rule_d1, rule_o1, rule_p1, rule_t1


@pytest.fixture(params=("S2", "S11"))
def review_case(request, load_input):
    contract, registry = split_input(load_input(request.param))
    reg = parse_registry(registry)
    terms = fill_from_registry(parse_contract(contract), reg)
    assert isinstance(terms, ContractTerms)
    price, senior = house_price(terms), senior_sum(reg)
    outputs = (
        price, senior, rule_h1(terms, reg, price, senior), rule_h2(terms, reg, price, senior),
        rule_h3(terms), rule_h4(reg), rule_t1(reg), rule_o1(terms, reg), rule_d1(terms, reg),
        rule_p1(terms), *rule_c(terms), ref_band(terms, price, senior),
    )
    ledger, refs = build_ledger([entry for output in outputs for entry in output.entries])
    findings = [output.finding for output in outputs if output.finding is not None]
    requests = build_requests(findings, refs, reg)
    agreements = build_agreements(findings, terms, reg, refs)
    findings = [
        finding.model_copy(update={"ledger_refs": refs_for(finding.ledger_refs, refs)})
        for finding in findings
    ]
    review_input = make_review_input(*mask(
        (ledger, findings, requests, agreements), (terms.landlord, reg.owner),
    ))

    lines = [
        "## 4. AI 제안 (확인 필요)",
        f"2027-01-15에 을구 1번과 1-1번을 확인합니다. 참고 비율은 {{{refs['ref.band']}}}입니다.",
    ]
    for recipient in ("임대인", "중개사"):
        lines.append(f"### {recipient}에게")
        lines.extend(
            f"{row.what}을 받을 수 있을까요? [{row.id}]" for row in requests if row.to == recipient
        )
    lines.append("## 5. 특약 초안")
    lines.extend(f"[{row.id}] {row.condition_md}" for row in agreements)
    return "\n".join(lines), review_input, requests, agreements


def kinds(result):
    return [item["kind"] for item in result["violations"]]


def test_valid_suggestion_is_deterministic(review_case):
    suggestion, review_input, requests, agreements = review_case
    first, second, third = [check(suggestion, review_input) for _ in range(3)]
    assert first == second == third
    assert first["ok"] and not first["violations"]
    assert "6,000만 원" in first["suggestion_md"]
    assert "100%" in first["suggestion_md"]
    assert "2027-01-15" in first["suggestion_md"] and "1-1번" in first["suggestion_md"]
    assert all(f"[{row.id}]" in first["suggestion_md"] for row in requests if row.to != "본인")
    assert all(f"[{row.id}]" in first["suggestion_md"] for row in agreements)
    fallback = first["fallback_md"]
    assert "## 4. AI 제안 (확인 필요)" in fallback and "AI 제안 검사 미통과" in fallback
    assert "## 5. 특약 초안" in fallback and "AI 초안 검사 미통과" in fallback
    assert "6,000만 원" in fallback and "원문 확인 필요" in fallback and "{L" not in fallback
    for row in requests:
        if row.to != "본인":
            assert f"? [{row.id}]" in fallback
        else:
            assert f"[{row.id}]" not in fallback
    assert all(f"| {row.id} |" in fallback for row in agreements)


@pytest.mark.parametrize(("addition", "kind"), [
    ("60,000,000", "raw_number"), ("6천만", "raw_number"), ("6.5 %", "raw_number"),
    ("1억", "raw_number"), ("100원", "raw_number"), ("2 만", "raw_number"),
    ("{L999}", "unknown_ref"), ("문제없습니다", "contradicts_verdict"),
    ("문제 없습니다", "contradicts_verdict"), ("괜찮습니다", "contradicts_verdict"),
    ("안심해도 됩니다", "contradicts_verdict"), ("보장됩니다", "effect_guarantee"),
    ("안전합니다", "effect_guarantee"), ("안전하다", "effect_guarantee"),
    ("효력이 확실합니다", "effect_guarantee"), ("반드시 돌려받습니다", "effect_guarantee"),
])
def test_numbers_refs_and_phrases(review_case, addition, kind):
    suggestion, review_input, *_ = review_case
    result = check(suggestion + "\n" + addition, review_input)
    assert kinds(result) == [kind]
    assert not result["ok"] and not result["suggestion_md"]


@pytest.mark.parametrize("change", ("상대 바꿈", "물음표 삭제", "다른 묶음", "꼬리표 뒤 문장"))
def test_question_must_match_recipient_and_line(review_case, change):
    suggestion, review_input, requests, _ = review_case
    row = next(row for row in requests if row.to == "임대인")
    line = next(line for line in suggestion.splitlines() if line.endswith(f"[{row.id}]"))
    replacement = {
        "상대 바꿈": "",
        "물음표 삭제": line.replace("?", ""),
        "다른 묶음": f"### 다른 문안\n{line}\n### 임대인에게",
        "꼬리표 뒤 문장": line + " 확인 부탁드립니다.",
    }[change]
    suggestion = suggestion.replace(line, replacement)
    if change == "상대 바꿈":
        suggestion = suggestion.replace("### 중개사에게", f"### 중개사에게\n{line}")
    assert kinds(check(suggestion, review_input)) == ["request_without_question"]


def test_absent_sections_do_not_credit_tags(review_case):
    suggestion, review_input, requests, agreements = review_case
    result = check(suggestion.replace("## 4.", "## 3.").replace("## 5.", "## 6."), review_input)
    assert kinds(result).count("request_without_question") == sum(row.to != "본인" for row in requests)
    assert kinds(result).count("agreement_missing") == len(agreements)


def test_agreement_ref_must_be_in_own_clause(review_case):
    suggestion, review_input, _, agreements = review_case
    first, second, *_ = agreements
    (ref,) = first.required_refs
    suggestion = suggestion.replace(f"{{{ref}}}", "").replace(
        f"[{second.id}] ", f"[{second.id}] {{{ref}}} ",
    )
    assert kinds(check(suggestion, review_input)) == ["agreement_ref_missing"]
    original = next(line for line in suggestion.splitlines() if line.startswith(f"[{first.id}]"))
    assert kinds(check(suggestion.replace(original, f"[{first.id}]"), review_input)) == ["agreement_missing"]


def test_official_clause_requires_exact_multiline_text(review_case):
    suggestion, review_input, _, agreements = review_case
    data = read_review_input(review_input)
    clause = "임대인은 담보권을 설정하지 않는다.\n임차인은 등기부를 확인한다."
    data["agreements"][-1]["official_clause_text"] = clause
    review_input = make_review_input(*(data[key] for key in ("ledger", "findings", "requests", "agreements")))
    assert kinds(check(suggestion, review_input)) == ["official_clause_altered"]
    tag = f"[{agreements[-1].id}]"
    suggestion = suggestion[:suggestion.index(tag)] + f"{tag} {clause}"
    result = check(suggestion, review_input)
    assert result["ok"] and clause in result["suggestion_md"]
    assert clause.replace("\n", "<br>") in result["fallback_md"]


def test_broken_review_input_returns_only_one_violation(review_case):
    _, review_input, *_ = review_case
    data = json.loads(review_input)
    data["digest"] = "틀린 값"
    for invalid in ("{", json.dumps(data), make_review_input([None], [], [], [])):
        result = check("안전하다. {L999} 1억", invalid)
        assert kinds(result) == ["bad_review_input"]
        assert not result["ok"] and not result["suggestion_md"]
        assert "AI 제안 검사 미통과" in result["fallback_md"]


def test_resident_number_is_masked_in_both_outputs(review_case):
    suggestion, review_input, *_ = review_case
    data = read_review_input(review_input)
    number = "000000-1234567"
    data["requests"][0]["what"] += f" {number}"
    review_input = make_review_input(*(data[key] for key in ("ledger", "findings", "requests", "agreements")))
    result = check(suggestion + f"\n가상 식별자 {number}", review_input)
    assert result["ok"]
    for key in ("suggestion_md", "fallback_md"):
        assert "000000-*******" in result[key] and number not in result[key]


def test_trust_clause_needs_trust_row_ref_and_substitutes_label(load_input, review_case):
    suggestion, review_input, _, agreements = review_case
    trust = [agreement for agreement in agreements if agreement.finding_ids == ("T1",)]
    if not trust:
        pytest.skip("신탁이 없는 사례")
    (ref,) = trust[0].required_refs
    result = check(suggestion, review_input)
    assert result["ok"] is True
    assert f"원장 {ref}" in result["suggestion_md"]
    broken = suggestion.replace(f"{{{ref}}}", "")
    assert kinds(check(broken, review_input)) == ["agreement_ref_missing"]


@pytest.mark.parametrize("addition", ["## 8. 추가\n안전합니다", "## 8. 추가\n보장됩니다"])
def test_effect_guarantee_is_checked_outside_sections(review_case, addition):
    suggestion, review_input, *_ = review_case
    result = check(suggestion + "\n" + addition, review_input)
    assert kinds(result) == ["effect_guarantee"]
    assert not result["ok"] and not result["suggestion_md"]


@pytest.mark.parametrize("addition", ["보증금 150000000", "선순위 60000"])
def test_bare_long_number_is_raw_number(review_case, addition):
    suggestion, review_input, *_ = review_case
    assert kinds(check(suggestion + "\n" + addition, review_input)) == ["raw_number"]


@pytest.mark.parametrize("addition", ["접수 제10001호 근저당을 확인합니다.", "2027-01-15까지 확인합니다."])
def test_receipt_number_and_date_are_not_raw_number(review_case, addition):
    suggestion, review_input, *_ = review_case
    assert check(suggestion + "\n" + addition, review_input)["ok"] is True
