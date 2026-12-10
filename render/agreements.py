from collections.abc import Mapping, Sequence

from core.agreements import (
    AGREEMENT_TEMPLATES,
    H1_WITHOUT_MORTGAGE,
    OFFICIAL_CLAUSES,
)
from core.models import Agreement, ContractTerms, Finding, Registry
from ledger.builder import refs_for


def build_agreements(
    findings: Sequence[Finding], terms: ContractTerms, reg: Registry, key_to_ref: Mapping[str, str],
) -> list[Agreement]:
    """판정과 잔금일을 기준으로 협의할 조건과 필수 원장 참조를 만든다."""
    by_rule = {finding.rule: finding for finding in findings}
    agreements = []
    for template in AGREEMENT_TEMPLATES:
        finding = by_rule.get(template.rule)
        if template.official_clause_id is not None:
            if terms.balance_date is None:
                continue
        elif finding is None or finding.result != template.result:
            continue

        condition = template.condition_md
        required_refs: tuple[str, ...] = ()
        if template.rule == "H1":
            mortgages = [
                row for row in reg.rows
                if row.section == "을구" and row.cancelled_by is None
                and row.purpose.startswith("근저당권") and not row.purpose.endswith("말소")
            ]
            if not mortgages:
                condition = H1_WITHOUT_MORTGAGE
            else:
                ranks = "·".join(f"{row.rank}번" for row in mortgages)
                target = f"을구 {ranks} 근저당"
                if any(row.amount is not None for row in mortgages):
                    required_refs = refs_for(template.required_keys, key_to_ref)
                    (ref,) = required_refs
                    target += f"(선순위채권 합계 {{{ref}}})"
                condition = condition.format(mortgages=target)
        elif template.rule in ("T1", "H4"):
            assert finding is not None
            keys = set(finding.ledger_refs)
            rows = [
                row
                for row in reg.rows
                if row.section == "갑구" and f"{template.rule}.row.갑구.{row.rank}" in keys
            ]
            required_refs = refs_for(finding.ledger_refs[:1], key_to_ref)
            (ref,) = required_refs
            if template.rule == "T1":
                ranks = "·".join(f"{row.rank}번" for row in rows)
                condition = condition.format(trusts=f"갑구 {ranks} 신탁({{{ref}}})")
            else:
                targets = " 및 ".join(f"갑구 {row.rank}번 {row.purpose}" for row in rows)
                condition = condition.format(restrictions=f"{targets}({{{ref}}})")

        clause = OFFICIAL_CLAUSES.get(template.official_clause_id) if template.official_clause_id else None
        needs_official_check = clause is not None and clause.text is None
        if needs_official_check:
            condition += " (공식 원문 확인 필요)"
        agreements.append(Agreement(
            id=f"A{len(agreements) + 1}",
            finding_ids=(finding.id,) if finding is not None else (),
            condition_md=f"제안: {condition}",
            required_refs=required_refs,
            official_clause_id=template.official_clause_id,
            official_clause_text=clause.text if clause is not None else None,
            needs_official_check=needs_official_check,
        ))
    return agreements
