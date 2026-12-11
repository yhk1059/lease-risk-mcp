from collections.abc import Mapping, Sequence

from core.models import Finding, Registry, RequestRow, Result
from core.requests import H1_WITHOUT_MORTGAGE, O1_CHECK_WITH_TRUST, REQUEST_TEMPLATES, SENIOR_GAPS, senior_gap_request
from ledger.builder import refs_for


def _source_lines(
    finding: Finding, key_to_ref: Mapping[str, str], reg: Registry,
) -> tuple[str, ...]:
    rule = finding.rule
    if rule in ("H1", "H2"):
        return tuple(
            row.raw for row in reg.rows
            if row.section == "을구" and row.cancelled_by is None
            and f"senior.row.을구.{row.rank}" in key_to_ref
        )
    if rule in ("H4", "T1", "O2", "L1", "U1"):
        keys = set(finding.ledger_refs)
        return tuple(
            row.raw for row in reg.rows
            if f"{rule}.row.{row.section}.{row.rank}" in keys
        )
    if rule == "O1":
        owner_row = next((
            row for row in reversed(reg.rows)
            if reg.owner and row.holder == reg.owner and row.section == "갑구"
            and row.cancelled_by is None and row.purpose.startswith(("소유권보존", "소유권이전"))
            and not row.purpose.endswith("말소")
        ), None)
        return (owner_row.raw,) if owner_row is not None else ()
    return ()


def senior_gap_causes(findings: Sequence[Finding]) -> tuple[str, ...]:
    """판정 불가인 H1·H2의 원장 키에서 보완할 항목을 고른다."""
    causes = set()
    for finding in findings:
        if finding.rule in ("H1", "H2") and finding.result == Result.UNDETERMINED:
            gaps = {key.removeprefix("senior.gap.") for key in finding.ledger_refs if key.startswith("senior.gap.")}
            if gaps:
                causes.update(gaps)
                if any(key.startswith("price.") for key in finding.ledger_refs):
                    causes.add("price")
            else:
                senior = any(key.startswith("senior.") for key in finding.ledger_refs)
                causes.add("eulgu" if senior else "price")
    return tuple(cause for cause in SENIOR_GAPS if cause in causes)


def build_requests(
    findings: Sequence[Finding], key_to_ref: Mapping[str, str], reg: Registry,
) -> list[RequestRow]:
    """판정의 원장 키를 참조로 바꾸고 관련 등기부 원문을 연결한다."""
    by_rule = {finding.rule: finding for finding in findings}
    trust = by_rule.get("T1") is not None and by_rule["T1"].result == Result.NEEDS_CHECK
    gap_causes = senior_gap_causes(findings)
    templates = list(REQUEST_TEMPLATES)
    gap_template = None
    if gap_causes:
        gap_rule = next(
            rule for rule in ("H1", "H2")
            if rule in by_rule and by_rule[rule].result == Result.UNDETERMINED
        )
        gap_template = senior_gap_request(gap_rule, gap_causes)
        templates.insert(1, gap_template)
    requests = []
    for template in templates:
        finding = by_rule.get(template.rule)
        if finding is None or finding.result not in template.results:
            continue
        if finding.rule == "H1" and finding.result == Result.RISK and not any(
            row.section == "을구" and row.cancelled_by is None
            and row.purpose.startswith("근저당권") and not row.purpose.endswith("말소")
            for row in reg.rows
        ):
            template = H1_WITHOUT_MORTGAGE
        if finding.rule == "O1" and finding.result == Result.NEEDS_CHECK:
            # 공유 주택의 계약 권한은 O2 요청에서 확인한다.
            if "O2" in by_rule:
                continue
            if trust:
                template = O1_CHECK_WITH_TRUST

        linked = [finding, *(by_rule[rule] for rule in template.related_rules if rule in by_rule)]
        if template is gap_template:
            # 판정 불가인 H1·H2는 원인이 같으므로 보완 요청 한 행에 함께 묶는다.
            linked = [item for item in findings if item.rule in ("H1", "H2") and item.result == Result.UNDETERMINED]
            finding = linked[0]
        keys = tuple(dict.fromkeys(key for item in linked for key in item.ledger_refs))
        if finding.rule in ("H1", "H2"):
            # 을구를 다 읽지 못한 경우 판정이 사용한 소계로 원본 금액을 연결한다.
            senior_keys = tuple(key for key in keys if key in ("senior.total", "senior.known"))
            gap_keys = tuple(key for key in keys if key.startswith("senior.gap."))
            keys = (senior_keys or keys[:1]) + gap_keys
        elif finding.rule in ("H4", "T1"):
            keys = keys[:1]
        requests.append(RequestRow(
            id=f"R{len(requests) + 1}",
            group=template.group, when=template.when, to=template.to,
            what=template.what, basis_kind=template.basis_kind,
            basis_ref=template.basis_ref, check=template.check,
            finding_ids=tuple(item.id for item in linked),
            ledger_refs=refs_for(keys, key_to_ref),
            source_lines=_source_lines(finding, key_to_ref, reg),
        ))
    return requests
