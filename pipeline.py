from typing import cast

from core.masking import mask
from core.models import FormatError, SectionState
from intake.contract import parse_contract, split_input
from intake.registry import fill_from_registry, parse_registry, registry_holder_names
from ledger.builder import build_ledger, refs_for
from ledger.review_input import make_review_input
from render.agreements import build_agreements
from render.requests import build_requests
from render.sections import render_sections, summary_entries
from rules.hug import (
    deposit_adjustment, house_price, ref_band, rule_h1, rule_h2, rule_h3, rule_h4, senior_sum,
)
from rules.other import rule_c, rule_d1, rule_o1, rule_p1, rule_t1


def _format_error(errors: list[FormatError]) -> dict:
    return {"status": "error", "errors": mask(errors, ())}


def run_check_lease(text: str) -> dict:
    """입력부터 판정·원장·검사 입력까지 한 요청에서 만든다."""
    parts = split_input(text)
    if isinstance(parts, list):
        return _format_error(parts)
    contract_lines, registry_lines = parts
    terms = parse_contract(contract_lines)
    if isinstance(terms, list):
        return _format_error(terms)
    reg = parse_registry(registry_lines)
    terms = fill_from_registry(terms, reg)
    if isinstance(terms, list):
        return _format_error(terms)

    price, senior = house_price(terms), senior_sum(reg)
    h1 = rule_h1(terms, reg, price, senior)
    adjustment = deposit_adjustment(h1, reg, terms)
    band = ref_band(terms, price, senior)
    outputs = (
        price, senior, h1, rule_h2(terms, reg, price, senior), rule_h3(terms), rule_h4(reg),
        rule_t1(reg), rule_o1(terms, reg), rule_d1(terms, reg), rule_p1(terms), *rule_c(terms),
        adjustment, band,
    )
    findings = [output.finding for output in outputs if output.finding is not None]
    entries = [entry for output in outputs for entry in output.entries]
    ledger, refs = build_ledger([*entries, *summary_entries(findings, reg)])
    requests = build_requests(findings, refs, reg)
    agreements = build_agreements(findings, terms, reg, refs)
    findings = [
        finding.model_copy(update={"ledger_refs": refs_for(finding.ledger_refs, refs)})
        for finding in findings
    ]
    by_ref = {line.ref: line for line in ledger}
    sections = render_sections(
        terms, reg, findings, ledger, requests,
        by_ref.get(refs.get("H1.adjustment", "")), by_ref.get(refs.get("ref.band", "")),
    )
    incomplete = any(
        reg.sections.get(section, SectionState.INCOMPLETE) == SectionState.INCOMPLETE
        for section in ("갑구", "을구")
    )
    names = registry_holder_names(reg)
    names.update(name for name in (terms.landlord, reg.owner, *(row.holder for row in reg.rows)) if name)
    result = cast(dict, mask({
        "status": "incomplete" if incomplete else "ok",
        "errors": [],
        "sections_md": sections,
        "agreements": [row.model_dump(mode="json") for row in agreements],
        "findings": [row.model_dump(mode="json") for row in findings],
        "requests": [row.model_dump(mode="json") for row in requests],
        "ledger": [row.model_dump(mode="json") for row in ledger],
    }, names))
    # 가린 구조화 데이터의 내용으로 digest를 만들고 직렬화한 문자열은 그대로 둔다.
    result["review_input"] = make_review_input(
        result["ledger"], result["findings"], result["requests"], result["agreements"],
    )
    return result
