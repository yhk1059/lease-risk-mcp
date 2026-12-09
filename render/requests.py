from collections.abc import Mapping, Sequence

from core.models import Finding, Registry, RequestRow, Result
from core.requests import H1_WITHOUT_MORTGAGE, REQUEST_TEMPLATES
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
    if rule in ("H4", "T1"):
        return tuple(
            row.raw for row in reg.rows
            if row.section == "갑구" and f"{rule}.row.갑구.{row.rank}" in finding.ledger_refs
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


def build_requests(
    findings: Sequence[Finding], key_to_ref: Mapping[str, str], reg: Registry,
) -> list[RequestRow]:
    """판정의 원장 키를 참조로 바꾸고 관련 등기부 원문을 연결한다."""
    by_rule = {finding.rule: finding for finding in findings}
    requests = []
    for template in REQUEST_TEMPLATES:
        finding = by_rule.get(template.rule)
        if finding is None or finding.result not in template.results:
            continue
        if finding.rule == "H1" and finding.result == Result.RISK and not any(
            row.section == "을구" and row.cancelled_by is None
            and row.purpose.startswith("근저당권") and not row.purpose.endswith("말소")
            for row in reg.rows
        ):
            template = H1_WITHOUT_MORTGAGE

        linked = [finding, *(by_rule[rule] for rule in template.related_rules if rule in by_rule)]
        keys = dict.fromkeys(key for item in linked for key in item.ledger_refs)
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
