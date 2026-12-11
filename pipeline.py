import json
from dataclasses import dataclass
from typing import Literal, cast

from core.masking import mask
from core.models import (
    Agreement, ContractTerms, Finding, FormatError, LedgerLine, Registry, RequestRow, Result, SectionState,
)
from core.normalize import analysis_id, normalize
from intake.contract import parse_contract, split_input
from intake.registry import fill_from_registry, parse_registry, registry_holder_names
from ledger.builder import build_ledger, refs_for
from render.agreements import build_agreements
from render.pages import BUDGET, get_page
from render.report import render_report
from render.requests import build_requests
from render.sections import summary_entries
from review.check import check_draft
from rules.hug import (
    deposit_adjustment, house_price, ref_band, rule_h1, rule_h2, rule_h3, rule_h4, senior_sum,
)
from rules.other import rule_c, rule_d1, rule_l1, rule_o1, rule_o2, rule_p1, rule_t1, rule_u1

# 모든 집 공통 확인 항목(C1~C4·D1·P1)은 요청표 행으로 이미 넘기므로 모델용 findings에서 뺀다.
_COMMON_RULE_PREFIXES = ("C", "D1", "P1")


_OVERFLOW_NOTICE = "결과가 길어 일부만 보여요 — 첫 줄에 `자세히`를 붙여 다시 보내 주세요"
_MODEL_REF_KEYS = (
    "deposit", "price.hug", "H1.threshold", "senior.total", "H1.total", "H1.adjustment",
)


@dataclass(frozen=True)
class Analysis:
    """공통 분석 결과. 개인 정보는 도구 응답을 만들 때 가린다."""

    analysis_id: str
    detail_mode: bool
    status: Literal["ok", "incomplete"]
    terms: ContractTerms
    reg: Registry
    findings: list[Finding]
    ledger: list[LedgerLine]
    key_to_ref: dict[str, str]
    requests: list[RequestRow]
    agreements: list[Agreement]
    adjustment: LedgerLine | None
    band: LedgerLine | None
    names: set[str]
    refs: list[dict[str, str]]
    entry_purposes: list[str]


def analyze(text: str) -> Analysis | list[FormatError]:
    """사용자가 보낸 원문으로 판정·원장·요청표·합의 조건을 만든다."""
    _, detail_mode = normalize(text)
    parts = split_input(text)
    if isinstance(parts, list):
        return parts
    contract_lines, registry_lines = parts
    terms = parse_contract(contract_lines)
    if isinstance(terms, list):
        return terms
    reg = parse_registry(registry_lines)
    terms = fill_from_registry(terms, reg)
    if isinstance(terms, list):
        return terms

    price, senior = house_price(terms), senior_sum(reg)
    h1 = rule_h1(terms, reg, price, senior)
    adjustment = deposit_adjustment(h1, reg, terms)
    band = ref_band(terms, price, senior)
    outputs = (
        price, senior, h1, rule_h2(terms, reg, price, senior), rule_h3(terms), rule_h4(reg),
        rule_t1(reg), rule_o1(terms, reg), rule_o2(reg), rule_l1(reg), rule_u1(reg),
        rule_d1(terms, reg), rule_p1(terms), *rule_c(terms),
        adjustment, band,
    )
    findings = [output.finding for output in outputs if output.finding is not None]
    entries = [entry for output in outputs for entry in output.entries]
    ledger, key_to_ref = build_ledger([*entries, *summary_entries(findings, reg)])
    requests = build_requests(findings, key_to_ref, reg)
    agreements = build_agreements(findings, terms, reg, key_to_ref)
    findings = [
        finding.model_copy(update={"ledger_refs": refs_for(finding.ledger_refs, key_to_ref)})
        for finding in findings
    ]
    by_ref = {line.ref: line for line in ledger}
    model_refs = {key_to_ref[key] for key in _MODEL_REF_KEYS if key in key_to_ref}
    refs = [{"ref": line.ref, "item": line.item} for line in ledger if line.ref in model_refs]
    entry_purposes = list(dict.fromkeys(
        row.purpose for row in sorted(reg.rows, key=lambda row: row.line_start) if row.cancelled_by is None
    ))
    incomplete = any(
        reg.sections.get(section, SectionState.INCOMPLETE) == SectionState.INCOMPLETE
        for section in ("갑구", "을구")
    )
    names = registry_holder_names(reg)
    names.update(name for name in (terms.landlord, reg.owner, *(row.holder for row in reg.rows)) if name)
    return Analysis(
        analysis_id=analysis_id(text), detail_mode=detail_mode, status="incomplete" if incomplete else "ok",
        terms=terms, reg=reg, findings=findings, ledger=ledger, key_to_ref=key_to_ref,
        requests=requests, agreements=agreements, adjustment=by_ref.get(key_to_ref.get("H1.adjustment", "")),
        band=by_ref.get(key_to_ref.get("ref.band", "")), names=names, refs=refs, entry_purposes=entry_purposes,
    )


def _format_errors(errors: list[FormatError]) -> dict:
    return {
        "status": "error", "errors": mask(errors[:20], ()), "errors_more": max(0, len(errors) - 20),
    }


def _fits(result: dict) -> bool:
    return len(json.dumps(result, ensure_ascii=False, separators=(",", ":"))) <= BUDGET


def lease_response(text: str) -> dict:
    """에이전트가 검사 초안을 쓰는 데 필요한 기본 판정과 참조를 반환한다."""
    analysis = analyze(text)
    if isinstance(analysis, list):
        return _format_errors(analysis)

    purposes = cast(list[str], mask(analysis.entry_purposes[:10], analysis.names))
    result = cast(dict, mask({
        "status": analysis.status,
        "analysis_id": analysis.analysis_id,
        "overflow": False,
        "errors": [],
        "errors_more": 0,
        "refs": analysis.refs,
        "requests": [row.model_dump(include={"id", "to", "what"}) for row in analysis.requests],
        "findings": [
            row.model_dump(include={"id", "result", "title"})
            for row in analysis.findings
            if row.result != Result.PASS and not row.rule.startswith(_COMMON_RULE_PREFIXES)
        ],
        "agreements": [
            {
                "id": row.id,
                "condition_md": row.condition_md.removeprefix("제안: ").removesuffix(" (공식 원문 확인 필요)"),
                "required_refs": list(row.required_refs),
                "needs_official_check": row.needs_official_check,
                "official_clause_text": row.official_clause_text,
            }
            for row in analysis.agreements
        ],
    }, analysis.names))
    report = render_report(analysis)
    result.update(
        report_md=report, entry_purposes=[purpose[:20] for purpose in purposes],
        entry_purposes_more=len(analysis.entry_purposes) - len(purposes),
    )
    if not _fits(result):
        result.update(refs=[], requests=[], agreements=[], overflow=True)
        report["headline"] += " " + _OVERFLOW_NOTICE
        if not _fits(result):
            result.update(entry_purposes=[], entry_purposes_more=len(analysis.entry_purposes))
        if not _fits(result):
            # 긴 카드부터 제목만 남겨 모든 판정과 예산 안에 드는 계산식을 보여 준다.
            cards = report["cards"].removeprefix("### ").split("\n\n### ")
            for index in sorted(range(len(cards)), key=lambda item: len(cards[item]), reverse=True):
                cards[index] = cards[index].split("\n", 1)[0]
                report["cards"] = "### " + "\n\n### ".join(cards)
                if _fits(result):
                    break
    return result


def section_response(text: str, section: str, analysis_id: str, page: int) -> dict:
    """같은 입력으로 다시 계산한 자세히 보기의 한 쪽을 반환한다."""
    analysis = analyze(text)
    if isinstance(analysis, list):
        return _format_errors(analysis)
    if analysis_id != analysis.analysis_id:
        return {"error": "input_mismatch"}
    return get_page(analysis, section, page)


def suggestion_response(suggestion: str, text: str, analysis_id: str) -> dict:
    """같은 입력의 원장·판정·합의 조건을 기준으로 초안을 검사한다."""
    analysis = analyze(text)
    if isinstance(analysis, list):
        kind = "input_error"
    elif analysis_id != analysis.analysis_id:
        kind = "input_mismatch"
    else:
        return check_draft(suggestion, analysis)
    return {
        "ok": False, "suggestion_md": "", "fallback_md": "",
        "violations": [{"kind": kind}], "violations_more": 0,
    }
